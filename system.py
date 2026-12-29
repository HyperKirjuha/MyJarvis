"""Всё, что касается самой Windows: автозапуск, громкость, запущенные программы."""
import ctypes
import os
import subprocess
import sys
import winreg
from ctypes import wintypes
from pathlib import Path

import psutil
from pycaw.pycaw import AudioUtilities

import storage

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "MyJarvis"

user32 = ctypes.WinDLL("user32")
VOLUME_DOWN, VOLUME_UP = 0xAE, 0xAF  # клавиши громкости на клавиатуре


# --- Автозапуск: одна запись в списке автозагрузки текущего пользователя ---

def autostart_command():
    if storage.INSTALLED:
        return f'"{sys.executable}" --hidden'
    python = Path(sys.executable).with_name("pythonw.exe")
    return f'"{python}" "{Path(__file__).with_name("jarvis.py")}" --hidden'


def autostart_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, RUN_NAME)[0] == autostart_command()
    except OSError:
        return False


def set_autostart(enabled):
    """Добавляет или убирает только свою запись, чужие не трогает."""
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                winreg.DeleteValue(key, RUN_NAME)
            except FileNotFoundError:
                pass


# --- Громкость компьютера ---

def change_volume(louder, steps=5):
    """Нажимает клавишу громкости; одно нажатие меняет её на 2%."""
    key = VOLUME_UP if louder else VOLUME_DOWN
    for _ in range(steps):
        user32.keybd_event(key, 0, 0, 0)
        user32.keybd_event(key, 0, 2, 0)


def set_mute(muted):
    """Выключает или включает звук всего компьютера."""
    AudioUtilities.GetSpeakers().EndpointVolume.SetMute(muted, None)


# --- Выключение ---

def shut_down(restart=False):
    """Без принуждения: программы с несохранённой работой смогут остановить."""
    subprocess.Popen(["shutdown", "/r" if restart else "/s", "/t", "0"],
                     creationflags=subprocess.CREATE_NO_WINDOW)


def suspend():
    """Спящий режим. False, если Windows не разрешила."""
    token = wintypes.HANDLE()
    advapi, kernel = ctypes.WinDLL("advapi32"), ctypes.WinDLL("kernel32")
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                        ctypes.POINTER(wintypes.HANDLE)]
    if advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x28, ctypes.byref(token)):
        # Право «завершать работу» у программы есть, но его надо включить
        right = _Privilege(1, 0, 0, 2)
        advapi.LookupPrivilegeValueW(None, "SeShutdownPrivilege", ctypes.byref(right, 4))
        advapi.AdjustTokenPrivileges(token, False, ctypes.byref(right), 0, None, None)
        kernel.CloseHandle(token)
    return bool(ctypes.WinDLL("powrprof").SetSuspendState(False, False, False))


class _Privilege(ctypes.Structure):
    _fields_ = [("count", wintypes.DWORD), ("low", wintypes.DWORD), ("high", wintypes.LONG),
                ("on", wintypes.DWORD)]


# --- Мониторы ---

class _LastInput(ctypes.Structure):
    _fields_ = [("size", wintypes.UINT), ("time", wintypes.DWORD)]


def last_input():
    """Отметка времени, когда последний раз трогали мышь или клавиатуру."""
    info = _LastInput(ctypes.sizeof(_LastInput), 0)
    user32.GetLastInputInfo(ctypes.byref(info))
    return info.time


def screens_off():
    """Гасит все экраны. Компьютер, игры и запись работают дальше."""
    stay_awake(True)
    # WM_SYSCOMMAND, SC_MONITORPOWER, 2 = выключить
    user32.PostMessageW(wintypes.HWND(0xFFFF), 0x112, 0xF170, 2)


def screens_on():
    """Будит экраны еле заметным движением мышки туда и обратно."""
    stay_awake(False)
    user32.mouse_event(1, 1, 0, 0, 0)
    user32.mouse_event(1, -1 & 0xFFFFFFFF, 0, 0, 0)


def stay_awake(wanted):
    """Не даёт компьютеру уснуть, пока экраны погашены."""
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (1 if wanted else 0))


# --- Запущенные программы ---

def open_task_manager():
    os.startfile("taskmgr.exe")


def pids_of(exe_name):
    return {p.pid for p in psutil.process_iter(["name"])
            if (p.info["name"] or "").lower() == exe_name.lower()}


def windows_of(exe_name, visible_only=True):
    """Окна программы. Обычно нужны только видимые (или свёрнутые) и с названием."""
    pids = pids_of(exe_name)
    return windows_of_pids(pids, visible_only) if pids else []


def windows_of_pids(pids, visible_only=True):
    return [window for window, pid in _all_windows(visible_only) if pid in pids]


def window_titles():
    """Заголовки окон по программам: {номер процесса: [заголовки]}."""
    titles = {}
    for window, pid in _all_windows(True):
        text = ctypes.create_unicode_buffer(300)
        user32.GetWindowTextW(wintypes.HWND(window), text, 300)
        titles.setdefault(pid, []).append(text.value)
    return titles


def pids_with_windows():
    return {pid for _, pid in _all_windows(True)}


def _all_windows(visible_only):
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def check(window, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(window), ctypes.byref(pid))
        if user32.GetWindowTextLengthW(wintypes.HWND(window)) \
                and (not visible_only or user32.IsWindowVisible(wintypes.HWND(window))):
            found.append((window, pid.value))
        return True

    user32.EnumWindows(check, 0)
    return found


def has_window(exe_name):
    return bool(windows_of(exe_name))


def memory_mb():
    return round(psutil.Process().memory_info().rss / 1024 / 1024)
