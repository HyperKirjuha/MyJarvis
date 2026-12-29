"""Закрывает обычные программы. Системные процессы Windows и самого Джарвиса не трогает."""
import ctypes
import os
import re
import subprocess
from collections import namedtuple
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

import psutil

import programs
import storage
import system

WM_CLOSE = 0x10
MIN_SCORE = 0.7  # насколько похожим должно быть название

# Дополнительная защита: главное правило ниже, в is_protected
SYSTEM = set("explorer svchost winlogon csrss smss wininit services lsass dwm system registry "
             "fontdrvhost sihost taskhostw ctfmon conhost runtimebroker spoolsv audiodg "
             "searchhost startmenuexperiencehost shellexperiencehost textinputhost taskmgr "
             "applicationframehost systemsettings lockapp logonui userinit dllhost wudfhost "
             "securityhealthsystray securityhealthservice msmpeng nissrv memcompression".split())
SYSTEM_WORDS = {programs.sound_key(w) for w in (
    "проводник", "эксплорер", "винда", "виндовс", "windows", "диспетчер задач",
    "панель управления", "рабочий стол", "свхост", "винлогон", "параметры")}

Running = namedtuple("Running", "name pids")  # открытая программа и её процессы


@lru_cache
def own_pids():
    """Процессы самого Джарвиса: он и то, что его запустило.

    Программы, которые открыл он сам, сюда не входят: их закрывать можно.
    """
    me = psutil.Process()
    return {me.pid, *(p.pid for p in me.parents())}


def is_protected(pid, exe):
    """Можно закрывать только программы, которые лежат вне папки Windows."""
    windows = os.environ.get("SystemRoot", r"C:\Windows").lower() + "\\"
    return not exe or pid <= 4 or exe.lower().startswith(windows) \
        or Path(exe).stem.lower() in SYSTEM or pid in own_pids() or _is_service(pid) \
        or str(storage.PROGRAM).lower() in exe.lower()


def _is_service(pid):
    """Службы Windows работают в отдельном «нулевом» сеансе, а не на рабочем столе."""
    session = ctypes.c_ulong()
    return not ctypes.windll.kernel32.ProcessIdToSessionId(pid, ctypes.byref(session)) \
        or session.value == 0


def is_system_name(said):
    """Просят ли закрыть саму Windows: «закрой проводник», «закрой svchost»."""
    key = programs.sound_key(said)
    return any(SequenceMatcher(None, key, word, autojunk=False).ratio() >= 0.85
               for word in SYSTEM_WORDS | {programs.sound_key(w) for w in SYSTEM})


@lru_cache(maxsize=500)
def product_name(exe):
    """Описание программы, как в диспетчере задач: RobloxPlayerBeta.exe -> Roblox Game Client."""
    library = ctypes.windll.version
    size = library.GetFileVersionInfoSizeW(exe, None)
    info = ctypes.create_string_buffer(size or 1)
    if not size or not library.GetFileVersionInfoW(exe, 0, size, info):
        return ""  # у многих программ названия внутри нет

    def read(place):
        value, length = ctypes.c_void_p(), ctypes.c_uint()
        found = library.VerQueryValueW(info, place, ctypes.byref(value), ctypes.byref(length))
        return (value.value, length.value) if found and length.value else (None, 0)

    address, length = read(r"\VarFileInfo\Translation")
    if length < 4:
        return ""
    language, page = (ctypes.c_ushort * 2).from_address(address)
    address, _ = read(rf"\StringFileInfo\{language:04X}{page:04X}\FileDescription")
    return ctypes.wstring_at(address).strip() if address else ""


def running_programs(known, hidden=False):
    """Открытые программы, которые можно закрыть. known: список из programs.py.

    hidden: добавить и те, у которых нет ни окна, ни ярлыка.
    """
    shortcuts = {}
    for program in known:
        target = programs.known_target(program.target).lower()
        if target.endswith(".exe"):
            shortcuts.setdefault(target, program)
    with_window = system.pids_with_windows()
    nicknames = programs.load_nicknames()
    groups = {}
    helpers = {}  # программа: как зовут её помощников
    for process in psutil.process_iter(["pid", "exe"]):
        exe = process.info["exe"] or ""
        if not is_protected(process.info["pid"], exe):
            groups.setdefault(exe.lower(), (exe, []))[1].append(process.info["pid"])
    # Помощники из папки программы закрываются вместе с ней: окна Стима рисует
    # не steam.exe, а steamwebhelper.exe. Игры из той же папки не трогаем
    for main in [key for key in groups if key in shortcuts]:
        folder = os.path.dirname(main) + "\\"
        if folder.count("\\") < 3:
            continue
        for key in [k for k in groups if k != main and k not in shortcuts
                    and k.startswith(folder) and "\\steamapps\\" not in k]:
            helpers.setdefault(main, []).append(Path(key).stem)
            groups[main][1].extend(groups.pop(key)[1])

    result = []
    for key, (exe, pids) in groups.items():
        shortcut = shortcuts.get(key)
        if not hidden and not shortcut and not with_window & set(pids):
            continue  # невидимый помощник какой-то программы, а не она сама
        stem = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", Path(exe).stem)
        about = product_name(exe)
        name = shortcut.name if shortcut else about or stem
        sounds = set()
        for title in (name, about, stem, Path(exe).stem, *helpers.get(key, [])):
            sounds |= programs.spoken_forms(title, nicknames)
        if shortcut:
            sounds |= shortcut.sounds
        for title, forms in nicknames.items():  # «Roblox Game Client» тоже «роблокс»
            if name.lower().startswith(title) or stem.lower().startswith(title):
                sounds |= {programs.sound_key(form) for form in forms}
        result.append((Running(name, pids), sounds))
    return result


def find(said, known):
    """Открытая программа, больше всего похожая на сказанное, или None.

    Сравнивает с ярлыком, именем процесса и описанием, потом с заголовками окон,
    а в конце ищет и среди программ без окна, но там нужно точное совпадение.
    """
    key = programs.sound_key(re.sub(r"\b(точка )?(экзе|exe)$", "", said))
    if len(key) < 2:
        return None
    best, score = _closest(key, running_programs(known))
    if score < 0.9:
        titles = system.window_titles()
        by_title = [(running, _title_sounds([titles[p] for p in running.pids if p in titles]))
                    for running, _ in running_programs(known)]
        other, title_score = _closest(key, by_title)
        if title_score > max(score, 0.8):
            best, score = other, title_score
    if score < 0.8:
        other, hidden_score = _closest(key, running_programs(known, hidden=True))
        if hidden_score >= 0.85:
            best, score = other, hidden_score
    return best if score > MIN_SCORE else None


def _closest(key, candidates):
    best, best_score = None, 0.0
    for running, sounds in candidates:
        for sound in sounds:
            score = SequenceMatcher(None, key, sound, autojunk=False).ratio()
            if len(key) >= 4 and sound.startswith(key):
                score = max(score, 0.9)
            if score > best_score:
                best, best_score = running, score
    return best, best_score


def _title_sounds(titles):
    """Заголовок целиком и по частям: «Чат - Discord» это и «чат», и «дискорд»."""
    parts = {part for group in titles for title in group
             for part in [title, *re.split(r"\s[-–—|]\s", title)]}
    return {key for key in map(programs.sound_key, parts) if len(key) >= 4}


def ask_to_close(running):
    """Просит закрыться так же, как крестик окна: программа успеет сохраниться."""
    for window in system.windows_of_pids(set(running.pids)):
        system.user32.PostMessageW(ctypes.c_void_p(window), WM_CLOSE, 0, 0)


def alive(running):
    return [p for p in running.pids if psutil.pid_exists(p)]


def kill(running):
    """Завершает принудительно, как «Снять задачу». False, если Windows не разрешила."""
    processes = []
    for pid in alive(running):
        try:
            process = psutil.Process(pid)
            if not is_protected(pid, process.exe()):
                processes.append(process)
        except psutil.NoSuchProcess:
            continue
        except (psutil.AccessDenied, OSError):
            return False
    for process in processes:
        try:
            process.kill()
        except psutil.NoSuchProcess:
            pass
        except (psutil.AccessDenied, OSError):
            return False
    return bool(processes) and not psutil.wait_procs(processes, timeout=4)[1] \
        or not alive(running)


def has_windows(running):
    return bool(system.windows_of_pids(set(running.pids)))


def finish(running):
    """Окон уже нет, но программа осталась в трее: закрывает и её.

    Возвращает False, если Windows не разрешила.
    """
    processes = []
    for pid in alive(running):
        try:
            process = psutil.Process(pid)
            exe = process.exe()
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied:
            return False
        if Path(exe).name.lower() == "steam.exe":
            subprocess.Popen([exe, "-shutdown"])  # Стим умеет выходить сам
            return True
        if not is_protected(pid, exe):
            processes.append(process)
    for process in processes:
        try:
            process.terminate()
        except psutil.NoSuchProcess:
            pass
        except (psutil.AccessDenied, OSError):
            return False
    return not psutil.wait_procs(processes, timeout=3)[1]
