"""Свежие данные без ключа: курсы Центробанка и заголовки Новостей Google.

Нужны, когда нейросети не разрешён собственный поиск. Найденное добавляется
к вопросу как справка, решения по нему принимает сама нейросеть.
"""
import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

import requests

TIMEOUT = (4, 7)
RATES = "https://www.cbr.ru/scripts/XML_daily.asp"
NEWS = "https://news.google.com/rss"
MONEY = re.compile(r"\b(курс|доллар|евро|юан|тенге|гривн|рубл|валют|бакс|лир)\w*")
TODAY = re.compile(r"\b(новост|сегодня|сейчас|вчера|завтра|последн|свеж|недавн|цен[аы]|стоит|"
                   r"выиграл|победил|матч|вышл|вышел|выйдет|выходит|случил|произош|"
                   r"этом году|202\d)")
# Слова, которые поиску новостей только мешают
EXTRA = re.compile(r"\b(расскажи|скажи|какие|какая|какой|какое|что|мне|там|сейчас|сегодня|"
                   r"последние|последняя|свежие|новости|новость|нового|про|о|об|в мире|"
                   r"пожалуйста|случилось|произошло)\b")


def needed(question):
    """Похоже ли, что для ответа нужны свежие данные."""
    return bool(MONEY.search(question.lower()) or TODAY.search(question.lower()))


def notes(question):
    """Справка по вопросу, несколько строк. Пусто, если ничего не нашлось."""
    question = question.lower()
    for source in ([rates] if MONEY.search(question) else []) + [news]:
        try:
            found = source(question)
            if found:
                return found
        except (requests.RequestException, ET.ParseError, ValueError, AttributeError):
            pass
    return ""


def rates(question):
    reply = requests.get(RATES, timeout=TIMEOUT)
    reply.raise_for_status()
    root = ET.fromstring(reply.content)
    wanted = {"USD", "EUR", "CNY", "KZT", "BYN", "UAH", "TRY", "GBP"}
    lines = [f"{item.findtext('Nominal')} {item.findtext('Name')} = "
             f"{item.findtext('Value')} рубля" for item in root
             if item.findtext("CharCode") in wanted]
    return f"Курсы Центробанка России на {root.get('Date')}:\n" + "\n".join(lines)


def news(question):
    words = " ".join(EXTRA.sub(" ", question).split())
    values = {"hl": "ru", "gl": "RU", "ceid": "RU:ru"}
    if words:
        values["q"] = words
    reply = requests.get(NEWS + ("/search" if words else ""), params=values, timeout=TIMEOUT)
    reply.raise_for_status()
    lines = []
    for item in list(ET.fromstring(reply.content).iter("item"))[:8]:
        day = parsedate_to_datetime(item.findtext("pubDate"))
        lines.append(f"{day:%d.%m.%Y}: {item.findtext('title')}")
    return "Заголовки новостей:\n" + "\n".join(lines) if lines else ""
