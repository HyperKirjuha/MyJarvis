"""Страницы стримов. Здесь только названия каналов, ключи трансляции не нужны."""
import re


class ChannelError(ValueError):
    """Название канала не подходит. Текст можно показать человеку."""


def looks_like_key(text):
    """Похоже ли на секретный ключ трансляции Twitch или YouTube."""
    return bool(re.match(r"live_\d", text) or re.fullmatch(r"(\w{4}-){3,}\w{4}", text)
                or re.fullmatch(r"\w{31,}", text))


def clean(text, site):
    """Достаёт название канала из того, что ввели: имени, @имени или ссылки."""
    text = text.strip()
    text = re.sub(r"^(https?://)?(www\.|m\.)?(twitch\.tv|youtube\.com)/", "", text)
    text = re.split(r"[/?#]", text)[0].lstrip("@")
    if not text:
        return ""
    if looks_like_key(text):
        raise ChannelError("Это похоже на ключ трансляции. Никому его не показывай, "
                           "сюда нужно только название канала")
    allowed = r"\w{3,25}" if site == "Twitch" else r"[\w.·-]{3,30}"
    if not re.fullmatch(allowed, text, re.ASCII if site == "Twitch" else 0):
        raise ChannelError(f"{site}: нужно название из адреса канала, без пробелов")
    return text


def pages(settings):
    """Адреса страниц для заполненных каналов."""
    result = []
    if settings["twitch"]:
        result.append(f"https://www.twitch.tv/{settings['twitch']}")
    if settings["youtube"]:
        result.append(f"https://www.youtube.com/@{settings['youtube']}/live")
    return result


def link(text):
    """Ссылка на канал для «открой мой канал». Подходит и просто @имя."""
    text = text.strip()
    if not text:
        return ""
    if re.fullmatch(r"@?[\w.·-]{3,30}", text) and not re.search(r"\.(com|ru|tv|be)$", text):
        return f"https://www.youtube.com/@{clean(text, 'YouTube')}"
    if not text.lower().startswith(("http://", "https://")):
        text = "https://" + text
    if not re.fullmatch(r"https?://[\w-]+(\.[\w-]+)+(/\S*)?", text):
        raise ChannelError("Мой канал: вставь ссылку, например youtube.com/@имя")
    if any(re.match(r"live_\d", part) for part in text.split("/")):
        raise ChannelError("Это похоже на ключ трансляции. Нужна только ссылка на канал")
    return text
