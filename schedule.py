"""Таймеры и напоминания. Хранятся в файле, поэтому переживают перезапуск."""
import json
import os
from datetime import datetime

import storage

FILE = storage.FOLDER / "reminders.json"
LATE = 120  # после скольких секунд опоздания считать, что Джарвис был выключен


class Schedule:
    def __init__(self):
        self.items = []
        if not FILE.exists():
            return
        try:
            data = json.loads(FILE.read_text(encoding="utf-8-sig"))
            self.items = [{"kind": i["kind"], "text": str(i["text"]),
                           "when": datetime.fromisoformat(i["when"])} for i in data]
        except (OSError, ValueError, KeyError, TypeError):
            # Не затираем испорченный файл: вдруг из него можно что-то спасти
            os.replace(FILE, FILE.with_suffix(".broken.json"))

    def save(self):
        storage.write_json(FILE, [dict(i, when=i["when"].isoformat()) for i in self.items])

    def add(self, kind, when, text=""):
        self.items.append({"kind": kind, "when": when, "text": text})
        self.save()

    def cancel_last(self, kind):
        """Убирает последний добавленный таймер или напоминание."""
        for item in reversed(self.items):
            if item["kind"] == kind:
                self.items.remove(item)
                self.save()
                return item
        return None

    def take_due(self, now):
        """Забирает всё, чему пришло время, в порядке срока."""
        due = sorted((i for i in self.items if i["when"] <= now), key=lambda i: i["when"])
        if due:
            self.items = [i for i in self.items if i["when"] > now]
            self.save()
        return due


def is_late(item, now):
    return (now - item["when"]).total_seconds() > LATE
