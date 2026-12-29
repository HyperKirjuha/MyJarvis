"""Управление записью и трансляцией в OBS.

Джарвис нажимает в окне OBS те же кнопки, что и человек, поэтому настройки
OBS менять не нужно, а ключ трансляции остаётся только в самом OBS.
Идёт ли запись или трансляция, видно из журнала OBS.
"""
import ctypes
import os
import re
from datetime import datetime
from pathlib import Path

import comtypes.client
import psutil

import system

EXE = "obs64.exe"
LOGS = Path(os.environ.get("APPDATA", "")) / "obs-studio" / "logs"

AUTOMATION_ID, CONTROL_TYPE, BUTTON_TYPE = 30011, 30003, 50000
INVOKE, TOGGLE = 10000, 10015
DESCENDANTS = 4


def is_open():
    return bool(system.pids_of(EXE))


def start(exe, record=False, stream=False):
    """Открывает OBS; он может сам начать запись или трансляцию, когда загрузится."""
    options = "--startrecording" if record else "--startstreaming" if stream else ""
    os.startfile(exe, "open", options, os.path.dirname(exe))


def is_recording():
    return _is_active("Recording")


def is_streaming():
    return _is_active("Streaming")


def _is_active(what):
    """Последняя отметка в свежем журнале: началось или закончилось."""
    text = _log()
    return text.rfind(f"==== {what} Start") > text.rfind(f"==== {what} Stop")


def recording_seconds(now=None):
    """Сколько секунд идёт запись. None, если записи нет."""
    text = _log()
    begin = text.rfind("==== Recording Start")
    if begin < 0 or begin < text.rfind("==== Recording Stop"):
        return None
    stamp = re.search(r"(\d\d):(\d\d):(\d\d)[.\d]*: *$", text[:begin])
    if not stamp:
        return None
    now = now or datetime.now()
    started = now.replace(hour=int(stamp[1]), minute=int(stamp[2]), second=int(stamp[3]))
    # В журнале только время: если оно «в будущем», запись началась вчера
    return int((now - started).total_seconds()) % 86400


def _log():
    """Журнал OBS, который открыт сейчас. Пусто, если OBS закрыт."""
    try:
        opened = min(psutil.Process(pid).create_time() for pid in system.pids_of(EXE))
        newest = max(LOGS.glob("*.txt"), key=lambda p: p.stat().st_mtime)
        if newest.stat().st_mtime < opened:
            return ""  # журнал остался от прошлого запуска
        return newest.read_text(encoding="utf-8", errors="ignore")
    except (OSError, ValueError, psutil.Error):
        return ""


def press_record_button():
    return _press_button("recordButton")


def press_stream_button():
    return _press_button("streamButton")


def _press_button(name):
    """Нажимает кнопку в окне OBS. False, если её не удалось найти."""
    comtypes.client.GetModule("UIAutomationCore.dll")
    from comtypes.gen import UIAutomationClient as uia
    try:
        root = comtypes.client.CreateObject(uia.CUIAutomation, interface=uia.IUIAutomation)
        is_button = root.CreatePropertyCondition(CONTROL_TYPE, BUTTON_TYPE)
        for window in system.windows_of(EXE, visible_only=False):
            buttons = root.ElementFromHandle(window).FindAll(DESCENDANTS, is_button)
            for number in range(buttons.Length):
                button = buttons.GetElement(number)
                if button.CurrentAutomationId.split(".")[-1] == name:
                    return _press(button, uia)
    except (OSError, ValueError, ctypes.ArgumentError):
        pass
    return False


def _press(button, uia):
    for pattern_id, interface, action in (
            (INVOKE, uia.IUIAutomationInvokePattern, "Invoke"),
            (TOGGLE, uia.IUIAutomationTogglePattern, "Toggle")):
        pattern = button.GetCurrentPattern(pattern_id)
        if pattern:
            getattr(pattern.QueryInterface(interface), action)()
            return True
    return False
