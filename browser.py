"""Браузер, YouTube и любой плеер: вкладки, перемотка, поиск канала."""
import asyncio
import ctypes
import json
import os
import re
import time
from datetime import timedelta
from urllib.parse import parse_qs, quote, quote_plus, urlsplit

import comtypes
import comtypes.client
import requests

import keyboard
import system

BROWSERS = ["chrome.exe", "msedge.exe", "firefox.exe", "browser.exe", "opera.exe",
            "brave.exe", "vivaldi.exe"]
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept-Language": "ru"}
CHANNELS_ONLY = "EgIQAg%3D%3D"  # так YouTube обозначает «искать только каналы»

user32 = ctypes.WinDLL("user32")
user32.GetForegroundWindow.restype = ctypes.c_void_p


def _windows():
    return [window for name in BROWSERS for window in system.windows_of(name)]


def _title(window):
    text = ctypes.create_unicode_buffer(500)
    user32.GetWindowTextW(ctypes.c_void_p(window), text, 500)
    return text.value


def bring_forward(windows=None):
    """Выводит браузер вперёд. False, если он не открыт или Windows не дала."""
    windows = windows or _windows()
    if not windows:
        return False
    front = user32.GetForegroundWindow()
    if front in windows:
        return True
    window = ctypes.c_void_p(windows[0])
    if user32.IsIconic(window):
        user32.ShowWindow(window, 9)  # развернуть
    # Чужое окно Windows разрешает выводить вперёд только после нажатия клавиши
    user32.keybd_event(0x12, 0, 0, 0)
    user32.SetForegroundWindow(window)
    user32.keybd_event(0x12, 0, 2, 0)
    for _ in range(20):
        if user32.GetForegroundWindow() == windows[0]:
            time.sleep(0.15)
            return True
        time.sleep(0.05)
    return False


def press(keys):
    """Нажимает сочетание в браузере, и только в нём."""
    return bring_forward() and keyboard.press(keys)


def google(text):
    return "https://www.google.com/search?q=" + quote_plus(text)


def youtube(text):
    return "https://www.youtube.com/results?search_query=" + quote_plus(text)


def find_channel(name):
    """(название канала, адрес) самого подходящего канала или None."""
    reply = requests.get(f"{youtube(name)}&sp={CHANNELS_ONLY}", headers=HEADERS,
                         cookies={"SOCS": "CAI"}, timeout=(5, 12))
    reply.raise_for_status()
    found = re.search(r'"channelRenderer":\{"channelId":"([\w-]+)","title":'
                      r'\{"simpleText":("(?:[^"\\]|\\.)*")', reply.text)
    if not found:
        return None
    return json.loads(found[2]), f"https://www.youtube.com/channel/{quote(found[1])}"


# --- Плеер: YouTube, музыка, видео ---

def rewind(seconds):
    """Перематывает то, что сейчас играет, даже в свёрнутом окне."""
    try:
        return asyncio.run(_rewind(seconds))
    except (OSError, ImportError, RuntimeError):
        return False


async def _rewind(seconds):
    from winrt.windows.media.control import \
        GlobalSystemMediaTransportControlsSessionManager as Manager
    session = (await Manager.request_async()).get_current_session()
    if session is None:
        return False
    timeline = session.get_timeline_properties()
    if not timeline or timeline.end_time <= timedelta(0):
        return False
    position = timeline.position
    if session.get_playback_info().playback_status == 4:  # играет: место уже сдвинулось
        from datetime import datetime, timezone
        position += datetime.now(timezone.utc) - timeline.last_updated_time
    wanted = min(max(position + timedelta(seconds=seconds), timedelta(0)), timeline.end_time)
    return await session.try_change_playback_position_async(
        int(wanted.total_seconds() * 10_000_000))


def skip(forward):
    """Следующее или предыдущее видео либо трек. False, если переключать нечего."""
    try:
        app, title, session, enabled = asyncio.run(_playing(forward))
    except (OSError, ImportError, RuntimeError):
        app, title, session, enabled = "", "", False, True
    if not session or _is_browser(app):
        windows = [w for w in _windows() if re.search(r"YouTube(?! Music)", _title(w))]
        exact = [w for w in windows if title and title in _title(w)]
        if exact or windows and not enabled or windows and not session:
            # Сам YouTube слушается только своих клавиш, и только в открытой вкладке
            return bring_forward(exact or windows) and \
                keyboard.press("shift+n" if forward else "shift+p")
    if session and not enabled:
        return False
    return keyboard.press(["next track" if forward else "previous track"])


def _is_browser(app):
    """Firefox вместо имени сообщает Windows длинный номер."""
    return bool(re.search(r"chrome|edge|firefox|opera|brave|vivaldi|yandex|browser"
                          r"|^[0-9a-f]{16}$", app.lower()))


async def _playing(forward):
    """(программа, название, играет ли что-то, разрешено ли переключать)."""
    from winrt.windows.media.control import \
        GlobalSystemMediaTransportControlsSessionManager as Manager
    session = (await Manager.request_async()).get_current_session()
    if session is None:
        return "", "", False, True
    try:
        title = (await session.try_get_media_properties_async()).title or ""
    except OSError:
        title = ""
    controls = session.get_playback_info().controls
    enabled = controls.is_next_enabled if forward else controls.is_previous_enabled
    return session.source_app_user_model_id, title, True, enabled


# --- Видео на странице YouTube ---

DESCENDANTS, CONTROL_TYPE, DOCUMENT, LINK = 4, 30003, 50030, 50005
VALUE, PLACE, INVOKE = 30045, 30001, 10000
SAME_ROW = 60  # на столько точек по высоте могут отличаться видео в одном ряду


def open_video(number):
    """Открывает видео по порядку с нуля. Возвращает ok, no video или no page."""
    comtypes.CoInitialize()
    comtypes.client.GetModule("UIAutomationCore.dll")
    from comtypes.gen import UIAutomationClient as uia
    root = comtypes.client.CreateObject(uia.CUIAutomation, interface=uia.IUIAutomation)
    windows = [w for w in _windows() if "YouTube" in _title(w)]
    videos = None
    for attempt in range(8):  # браузер готовит список для программ не сразу
        for window in windows:
            found = _videos(root, window)
            if found is not None:
                videos = found
                break
        if videos and len(videos) > number:
            break
        time.sleep(0.4)
    if videos is None:
        return "no page"
    if number >= len(videos):
        return "no video"
    address, link = videos[number]
    try:
        pattern = link.GetCurrentPattern(INVOKE)
        pattern.QueryInterface(uia.IUIAutomationInvokePattern).Invoke()
    except (OSError, ValueError, AttributeError):
        os.startfile(address)  # не нажалось: откроем в новой вкладке
    return "ok"


def _videos(root, window):
    """Видео по порядку: [(адрес, ссылка)]. None, если это не главная и не поиск."""
    try:
        page = root.ElementFromHandle(ctypes.c_void_p(window)).FindAll(
            DESCENDANTS, root.CreatePropertyCondition(CONTROL_TYPE, DOCUMENT))
        pages = [page.GetElement(i) for i in range(page.Length)]
        page = next((p for p in pages if is_list_page(p.GetCurrentPropertyValue(VALUE))), None)
        if page is None:
            return None
        request = root.CreateCacheRequest()
        request.AddProperty(VALUE)
        request.AddProperty(PLACE)
        links = page.FindAllBuildCache(
            DESCENDANTS, root.CreatePropertyCondition(CONTROL_TYPE, LINK), request)
        links = [links.GetElement(i) for i in range(links.Length)]
        return pick_videos(in_reading_order(
            [(link.CachedBoundingRectangle, link.GetCachedPropertyValue(VALUE), link)
             for link in links]))
    except OSError:
        return None  # страница как раз меняется


def is_list_page(address):
    parts = urlsplit(address or "")
    return bool(re.fullmatch(r"(www\.)?youtube\.com", parts.netloc)) \
        and parts.path in ("", "/", "/results")


def in_reading_order(links):
    """Ссылки сверху вниз и слева направо: браузер отдаёт их в случайном порядке."""
    links = [item for item in links if item[0].right > item[0].left]  # невидимые не нужны
    links.sort(key=lambda item: item[0].top)
    rows, start = [], None
    for item in links:
        if start is None or item[0].top - start > SAME_ROW:
            rows.append([])
            start = item[0].top
        rows[-1].append(item)
    return [(address, link) for row in rows
            for _, address, link in sorted(row, key=lambda item: item[0].left)]


def pick_videos(links):
    """Только обычные видео, каждое один раз. Реклама, Shorts и миксы не считаются."""
    found = {}
    for address, link in links:
        parts = urlsplit(address or "")
        values = parse_qs(parts.query)
        if re.fullmatch(r"(www\.)?youtube\.com", parts.netloc) and parts.path == "/watch" \
                and values.get("v") and "list" not in values:
            found.setdefault(values["v"][0], (address, link))
    return list(found.values())
