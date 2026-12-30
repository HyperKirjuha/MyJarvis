"""Настройки и команды пользователя.

У установленной программы всё личное и скачанные модели лежат отдельно от неё,
в папке пользователя: C:\\Users\\Имя\\AppData\\Local\\MyJarvis. При запуске из исходников
всё хранится рядом с ними.
"""
import json
import os
import sys
from pathlib import Path

INSTALLED = getattr(sys, "frozen", False)  # собранная программа, а не исходники
CODE = Path(__file__).parent               # картинки и названия программ, только читаем
PROGRAM = Path(sys.executable).parent if INSTALLED else CODE  # папка, куда установлен Джарвис
FOLDER = CODE
if INSTALLED:
    FOLDER = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "MyJarvis"
    FOLDER.mkdir(parents=True, exist_ok=True)
SETTINGS_FILE = FOLDER / "settings.json"
COMMANDS_FILE = FOLDER / "commands.json"
STATE_FILE = FOLDER / "state.json"  # что помнить между запусками, это не настройки

DEFAULT_SETTINGS = {
    "microphone": "",        # пусто = микрофон, выбранный в Windows
    "voice": "",             # пусто = первый из списка
    "character": "butler",   # butler = дворецкий, friend = друг
    "volume": 70,            # громкость ответа, от 0 до 100
    "wake_word": "джарвис",
    "sensitivity": 50,       # насколько тихую речь слышать, от 0 до 100
    "model": "small",        # small = быстрая маленькая модель, big = точная, скачает 2 ГБ
    "twitch": "",            # названия каналов, без ключей
    "youtube": "",
    "my_channel": "",        # ссылка для команды «открой мой канал»
    "smart": False,          # умный режим: спрашивать нейросеть
    "service": "gemini",     # какую: gemini, deepseek, openai, grok
    "answer_mode": "fast",   # fast = быстрый ответ, smart = умный
    "chime": True,           # короткий звук после имени
    "polls": True,           # показывать голосования
    "city": "",              # для погоды; пусто = определить по интернету
    "clip_keys": "Alt+F10",  # мгновенный повтор NVIDIA
    "screenshots": "",       # папка для скриншотов; пусто = «Изображения\\Джарвис»
    "prank": False,          # монетка и кубик показывают то, что выбрано ниже
    "prank_coin": "heads",   # heads = орёл, tails = решка
    "prank_dice": 6,
    "night": "sleep",        # «я пошёл спать»: sleep = спящий режим, off = выключение
    "timer_place": "",       # куда перетащили окошко таймера: «x,y»
    "disk": "",              # где создавать папки; пусто = диск с Windows
}

# Готовые режимы
MODES = [
    {"phrase": "режим игры", "open": ["Steam", "Roblox Player"]},
    {"phrase": "режим записи", "open": ["OBS Studio", "Steam", "Roblox Player"]},
]


def read_json(path, kind):
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, kind) else kind()
    except (OSError, ValueError):
        return kind()


def write_json(path, data):
    """Сначала пишет рядом, потом подменяет: файл не испортится на полпути."""
    draft = path.with_suffix(".tmp")
    draft.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(draft, path)


def load_settings():
    settings = dict(DEFAULT_SETTINGS)
    for key, value in read_json(SETTINGS_FILE, dict).items():
        if key in settings and type(value) is type(settings[key]):
            settings[key] = value
    for key in ("volume", "sensitivity"):
        settings[key] = min(100, max(0, settings[key]))
    settings["wake_word"] = settings["wake_word"] or DEFAULT_SETTINGS["wake_word"]
    return settings


def save_settings(settings):
    write_json(SETTINGS_FILE, settings)


def load_state():
    return read_json(STATE_FILE, dict)


def save_state(**changes):
    """Запоминает мелочи вроде времени последней команды. Неудача ничему не мешает."""
    try:
        write_json(STATE_FILE, {**load_state(), **changes})
    except OSError:
        pass


def load_commands():
    """Команды, которые пользователь добавил сам."""
    return [c for c in read_json(COMMANDS_FILE, list)
            if isinstance(c, dict) and isinstance(c.get("phrase"), str)
            and isinstance(c.get("open"), list)
            and all(isinstance(target, str) for target in c["open"])]


def save_commands(commands):
    write_json(COMMANDS_FILE, commands)
