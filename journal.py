"""Журнал jarvis.log: когда и почему Джарвис перезапускал слух.

Сюда не попадают ни услышанные слова, ни ключи, ни тексты ошибок: только вид
ошибки и место в программе. Старое стирается само, файл не больше 200 КБ.
"""
import logging
import sys
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path

import storage

FILE = storage.FOLDER / "jarvis.log"
_log = logging.getLogger("jarvis")


def write(text):
    if not _log.handlers:
        try:
            handler = RotatingFileHandler(FILE, maxBytes=200_000, backupCount=1, encoding="utf-8")
        except OSError:
            handler = logging.NullHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%d.%m.%Y %H:%M:%S"))
        _log.addHandler(handler)
        _log.setLevel(logging.INFO)
        _log.propagate = False
    _log.info(text)


def places(frames):
    """Последние места в программе: «listener.py:310 listen»."""
    return " < ".join(f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in reversed(frames[-6:]))


def error(what, problem):
    """Текст ошибки не пишем: в нём может оказаться что-то личное."""
    write(f"{what}: {type(problem).__name__}, {places(traceback.extract_tb(problem.__traceback__))}")


def where(thread_id):
    """На чём сейчас стоит поток."""
    frame = sys._current_frames().get(thread_id)
    return places(traceback.extract_stack(frame)) if frame else "поток уже завершился"
