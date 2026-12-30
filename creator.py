"""Режим создателя: пара команд о скачиваниях и жалобах.

Включается, только если на компьютере есть папка D:\\MyJarvis_admin. Больше ничего не
проверяется, и из самой папки ничего не читается. Без неё этих команд нет совсем.
"""
import re
from pathlib import Path

import requests

import russian_time as rt

FOLDER = Path(r"D:\MyJarvis_admin")
API = "https://api.github.com/repos/HyperKirjuha/MyJarvis/"
INSTALLER = re.compile(r"MyJarvis_Setup_[\d.]+\.exe")


def skills(assistant):
    """Команды режима создателя или пустой список."""
    if not FOLDER.is_dir():
        return []

    def answer(find):
        def do(command):
            def work():
                try:
                    return find()
                except (requests.ConnectionError, requests.Timeout):
                    return "Нет интернета, не могу узнать"
                except (requests.RequestException, ValueError, KeyError, TypeError):
                    return "GitHub сейчас не отвечает, спроси позже"
            assistant.in_background(work, assistant.say)
        return do

    return [(r"\bсколько\b.*\b(с|за)кач\w+", answer(downloads)),
            (r"\b(есть|нов\w+|сколько)\b.*\bжалоб\w*|\bжалоб\w+ есть\b", answer(complaints))]


def get(what, **options):
    reply = requests.get(API + what, params={**options, "per_page": 100}, timeout=(5, 10))
    reply.raise_for_status()
    return reply.json()


def downloads():
    total = sum(file["download_count"] for release in get("releases") for file in release["assets"]
                if INSTALLER.fullmatch(file["name"]))
    return f"Джарвиса скачали {rt.plural(total, ('раз', 'раза', 'раз'))}"


def complaints():
    # Запросы на изменение кода GitHub отдаёт вместе с обсуждениями, их не считаем
    count = sum("pull_request" not in issue for issue in get("issues", state="open"))
    return f"Открытых обсуждений: {count}" if count else "Открытых обсуждений нет"
