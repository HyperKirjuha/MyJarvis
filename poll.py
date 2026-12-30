"""Голосования: вопрос лежит в poll.json на GitHub, голос уходит в Google-форму.

Отправляется только выбранный вариант, без имени и любых сведений о компьютере.
"""
import hashlib
import re
from collections import namedtuple

import requests

import journal
import storage
from about import REPOSITORY

ADDRESS = f"https://raw.githubusercontent.com/{REPOSITORY}/main/poll.json"
FORM = re.compile(r"(https://docs\.google\.com/forms/d/e/[\w-]+)/viewform(\?.*)?")
TIMEOUT = (7, 15)

Poll = namedtuple("Poll", "key question options action field")


def parse(data):
    """Активное голосование из poll.json или None, если его нет или файл испорчен."""
    try:
        if data["active"] is not True:
            return None
        form = FORM.fullmatch(data["form"])  # голос уходит только в Google-форму
        question, options, field = data["question"], data["options"], data["field"]
        if not (form and isinstance(question, str) and question.strip()
                and re.fullmatch(r"entry\.\d+", field) and isinstance(options, list)
                and 2 <= len(options) <= 8
                and all(isinstance(option, str) and option.strip() for option in options)):
            return None
        # Новый вопрос или новая форма это новое голосование: его покажем снова
        key = hashlib.sha256(f"{form[1]}|{field}|{question}".encode()).hexdigest()[:16]
        return Poll(key, question, options, form[1] + "/formResponse", field)
    except (KeyError, TypeError, ValueError):
        return None


def button_text(option):
    """«1. Чат с Джарвисом» -> «Чат с Джарвисом»."""
    return re.sub(r"^\s*\d+[.)]\s*", "", option)


def voted(poll):
    done = storage.load_state().get("polls")
    return isinstance(done, list) and poll.key in done


def remember(poll):
    done = storage.load_state().get("polls")
    storage.save_state(polls=(done if isinstance(done, list) else []) + [poll.key])


def look():
    """(что с голосованием, само голосование): open, voted, none или offline."""
    try:
        reply = requests.get(ADDRESS, timeout=TIMEOUT)
        if reply.status_code == 404:
            return "none", None
        reply.raise_for_status()
        poll = parse(reply.json())
    except (requests.ConnectionError, requests.Timeout):
        return "offline", None
    except (requests.RequestException, ValueError):
        return "none", None
    if poll is None:
        return "none", None
    return ("voted" if voted(poll) else "open"), poll


def send(poll, option):
    """Отправляет голос. True, только если форма его приняла."""
    try:
        reply = requests.post(poll.action, data={poll.field: option}, timeout=TIMEOUT)
    except requests.RequestException as error:
        journal.error("Голос не отправился", error)
        return False
    # Закрытая форма переадресует на другую страницу, неверный вариант даёт код 400
    accepted = reply.status_code == 200 and reply.url.split("?")[0].endswith("/formResponse")
    if not accepted:
        journal.write(f"Форма не приняла голос, код {reply.status_code}")
    return accepted
