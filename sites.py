"""Сайты, которые можно открыть по названию.

Чтобы добавить свой, допиши строчку: название, адрес, адрес поиска (или пусто)
и как это название звучит.
"""
from collections import namedtuple
from difflib import SequenceMatcher
from urllib.parse import quote_plus

from programs import sound_key

MIN_SCORE = 0.85

Site = namedtuple("Site", "name target search forms")
SITES = [Site(*line) for line in (
    ("YouTube", "https://www.youtube.com", "https://www.youtube.com/results?search_query=",
     ("ютуб", "ютьюб", "ютюб", "youtube", "ю туб")),
    ("Google", "https://www.google.com", "https://www.google.com/search?q=",
     ("гугл", "google", "браузер", "интернет")),
    ("Twitch", "https://www.twitch.tv", "https://www.twitch.tv/search?term=",
     ("твич", "twitch", "тич")),
    ("Яндекс", "https://ya.ru", "https://yandex.ru/search/?text=", ("яндекс", "yandex")),
    ("Википедию", "https://ru.wikipedia.org", "https://ru.wikipedia.org/w/index.php?search=",
     ("википедия", "википедию", "вики", "wikipedia")),
    ("ВКонтакте", "https://vk.com", "", ("вконтакте", "вк", "vk")),
    ("GitHub", "https://github.com", "https://github.com/search?q=",
     ("гитхаб", "гит хаб", "github")),
    ("Reddit", "https://www.reddit.com", "https://www.reddit.com/search/?q=",
     ("реддит", "редит", "reddit")),
    ("TikTok", "https://www.tiktok.com", "https://www.tiktok.com/search?q=",
     ("тикток", "тик ток", "tiktok")),
    ("Instagram", "https://www.instagram.com", "", ("инстаграм", "инстаграмм", "instagram")),
    ("Facebook", "https://www.facebook.com", "", ("фейсбук", "facebook")),
    ("Gmail", "https://mail.google.com", "", ("джимейл", "гмейл", "gmail")),
    ("Google Переводчик", "https://translate.google.com", "",
     ("переводчик", "гугл переводчик")),
    ("Google Карты", "https://maps.google.com", "https://www.google.com/maps/search/",
     ("гугл карты", "карты")),
    ("Netflix", "https://www.netflix.com", "", ("нетфликс", "netflix")),
    ("Spotify", "https://open.spotify.com", "https://open.spotify.com/search/",
     ("спотифай", "spotify")),
    ("ChatGPT", "https://chatgpt.com", "", ("чат джипити", "чат гпт", "chatgpt", "chat gpt")),
    ("Amazon", "https://www.amazon.com", "https://www.amazon.com/s?k=", ("амазон", "amazon")),
)]
# Эти открываются в браузере, даже если на компьютере есть похожий ярлык
ALWAYS = {"YouTube", "Google", "Twitch"}
CHROME = {"хром", "гугл хром", "chrome", "google chrome", "эдж", "опера", "файрфокс"}


def find(said, program_score=0.0):
    """Сайт с таким названием или None. Установленная программа важнее похожего сайта."""
    key = sound_key(said)
    best, best_score = None, 0.0
    for site in SITES:
        for form in map(sound_key, site.forms):
            score = 1.0 if key == form else 0.0 if min(len(key), len(form)) < 4 else \
                SequenceMatcher(None, key, form, autojunk=False).ratio()
            if score > best_score:
                best, best_score = site, score
    if best_score < MIN_SCORE or best.name not in ALWAYS and best_score <= program_score:
        return None
    return best


def find_page(site, text):
    return site.search + quote_plus(text)
