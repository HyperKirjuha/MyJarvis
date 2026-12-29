"""Снимки экрана. Номера экранов те же, что показывает Windows в настройках."""
import ctypes
import os
import re
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

import mss
import mss.tools

user32 = ctypes.WinDLL("user32")


class _Monitor(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("area", wintypes.RECT), ("work", wintypes.RECT),
                ("flags", wintypes.DWORD), ("name", wintypes.WCHAR * 32)]


def default_folder():
    """Папка «Изображения\\Джарвис» текущего пользователя, даже если она в OneDrive."""
    path = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, 0x27, None, 0, path)
    return str(Path(path.value or Path.home()) / "Джарвис")


def screens():
    """Области экранов по порядку номеров: [(слева, сверху, справа, снизу), ...]."""
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                        ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    def add(monitor, *_):
        info = _Monitor(size=ctypes.sizeof(_Monitor))
        user32.GetMonitorInfoW(wintypes.HMONITOR(monitor), ctypes.byref(info))
        number = int((re.findall(r"\d+", info.name) or ["99"])[-1])
        area = info.area
        found.append((number, (area.left, area.top, area.right, area.bottom)))
        return True

    user32.EnumDisplayMonitors(None, None, add, 0)
    return [area for _, area in sorted(found)]


def under_mouse():
    """Номер экрана, на котором сейчас мышка, считая с нуля."""
    point = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    for number, (left, top, right, bottom) in enumerate(screens()):
        if left <= point.x < right and top <= point.y < bottom:
            return number
    return 0


def take(which, folder=""):
    """Снимает экран с номером which, а если which == "all", то все вместе."""
    areas = screens()
    chosen = areas if which == "all" else [areas[which]]
    area = (min(a[0] for a in chosen), min(a[1] for a in chosen),
            max(a[2] for a in chosen), max(a[3] for a in chosen))
    folder = Path(folder or default_folder())
    folder.mkdir(parents=True, exist_ok=True)
    name = f"Скриншот {datetime.now():%Y-%m-%d %H-%M-%S}"
    path = folder / f"{name}.png"
    number = 2
    while path.exists():
        path = folder / f"{name} ({number}).png"
        number += 1
    with mss.MSS() as camera:
        picture = camera.grab(area)
        draft = path.with_suffix(".tmp")
        mss.tools.to_png(picture.rgb, picture.size, output=str(draft))
        os.replace(draft, path)
    return path
