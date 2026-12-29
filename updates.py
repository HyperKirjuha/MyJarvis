"""Обновления: смотрит последнюю версию на GitHub и скачивает её, только если разрешили.

На GitHub при этом ничего не отправляется, программа лишь читает открытую страницу
с выпусками.
"""
import hashlib
import re
import shutil
import threading

import requests
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QProgressBar, QPushButton

import journal
import storage
from about import REPOSITORY, VERSION
from windows import CYAN, GREY, RED, Frame, make_label

FOLDER = storage.FOLDER / "updates"
INSTALLER = re.compile(r"MyJarvis_Setup_[\d.]+\.exe")
TIMEOUT = (10, 30)


class UpdateError(Exception):
    """Обновиться не вышло. Текст можно показать человеку."""


def numbers(version):
    """«v1.2» -> (1, 2). Нули в конце не важны: 1.0 и 1.0.0 одно и то же."""
    found = [int(n) for n in re.findall(r"\d+", version)]
    while found and not found[-1]:
        found.pop()
    return tuple(found)


def find_newer():
    """Описание нового выпуска или None. Ошибка сети тоже значит «нового нет»."""
    if not REPOSITORY:
        return None
    try:
        reply = requests.get(f"https://api.github.com/repos/{REPOSITORY}/releases/latest",
                             timeout=TIMEOUT)
        if reply.status_code != 200:
            return None
        release = reply.json()
        if numbers(release["tag_name"]) <= numbers(VERSION):
            return None
        for file in release["assets"]:
            address = file["browser_download_url"]
            if INSTALLER.fullmatch(file["name"]) and address.lower().startswith(
                    f"https://github.com/{REPOSITORY}/releases/download/".lower()):
                return {"version": release["tag_name"].lstrip("vV"), "name": file["name"],
                        "address": address, "size": file["size"],
                        "digest": file.get("digest") or ""}
    except (requests.RequestException, ValueError, KeyError, TypeError) as error:
        journal.error("Не удалось узнать про обновления", error)
    return None


def download(release, progress, stopping):
    """Скачивает установщик и сверяет его с тем, что лежит на GitHub."""
    path = FOLDER / release["name"]
    draft = path.with_suffix(".part")
    try:
        FOLDER.mkdir(exist_ok=True)
        total, have, digest = release["size"], 0, hashlib.sha256()
        with requests.get(release["address"], stream=True, timeout=TIMEOUT) as reply, \
                open(draft, "wb") as file:
            reply.raise_for_status()
            for piece in reply.iter_content(1 << 18):
                if stopping():
                    return None
                file.write(piece)
                digest.update(piece)
                have += len(piece)
                progress(int(100 * have / total) if total else 0)
    except requests.RequestException as error:
        raise UpdateError("Не скачалось. Проверь интернет и попробуй ещё раз") from error
    except OSError as error:
        raise UpdateError("Не получилось сохранить файл. Проверь место на диске") from error
    if have != total or release["digest"] not in ("", f"sha256:{digest.hexdigest()}"):
        raise UpdateError("Файл скачался с ошибкой. Попробуй ещё раз")
    draft.replace(path)
    return path


class Updater(QObject):
    found = Signal(dict)
    ready = Signal(str)  # установщик скачан, пора закрываться

    def __init__(self):
        super().__init__()
        self.window = None
        self.found.connect(self.ask)

    def check(self):
        def work():
            shutil.rmtree(FOLDER, ignore_errors=True)  # установщик прошлого обновления
            release = find_newer()
            if release:
                self.found.emit(release)
        threading.Thread(target=work, daemon=True).start()

    def ask(self, release):
        self.window = UpdateWindow(release)
        self.window.ready.connect(self.ready)
        self.window.bring_up()


class UpdateWindow(Frame):
    ready = Signal(str)
    moved = Signal(int)
    failed = Signal(str)

    def __init__(self, release):
        super().__init__("Обновление")
        self.release = release
        self.stopped = False
        self.body.addWidget(make_label("Вышла новая версия, обновить?", size=20, bold=True))
        self.text = make_label(f"Сейчас {VERSION}, новая {release['version']}. Скачается "
                               f"{release['size'] / 1e6:.0f} МБ, настройки сохранятся.", GREY)
        self.text.setWordWrap(True)
        self.body.addWidget(self.text)
        self.bar_line = QProgressBar()
        self.bar_line.setTextVisible(False)
        self.bar_line.hide()
        self.body.addWidget(self.bar_line)
        self.body.addStretch()
        self.yes, self.no = QPushButton("Да, обновить"), QPushButton("Нет, потом")
        self.yes.setObjectName("main")
        self.yes.clicked.connect(self.start)
        self.no.clicked.connect(self.close)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(self.no)
        row.addWidget(self.yes)
        self.body.addLayout(row)
        self.moved.connect(self.show_progress, Qt.ConnectionType.QueuedConnection)
        self.failed.connect(self.show_problem)
        self.resize(480, 230)
        self.only_close()

    def closeEvent(self, event):
        self.stopped = True
        super().closeEvent(event)

    def start(self):
        self.stopped = False
        self.yes.setEnabled(False)
        self.bar_line.setValue(0)
        self.bar_line.show()
        self.tell("Скачиваю…", CYAN)

        def work():
            try:
                path = download(self.release, self.moved.emit, lambda: self.stopped)
            except UpdateError as error:
                self.failed.emit(str(error))
            else:
                if path:
                    self.ready.emit(str(path))
        threading.Thread(target=work, daemon=True).start()

    def show_progress(self, percent):
        self.bar_line.setValue(percent)
        self.tell(f"Скачано {percent}%" if percent < 100 else
                  "Сейчас Джарвис закроется, обновится и включится снова", CYAN)

    def show_problem(self, text):
        self.yes.setEnabled(True)
        self.yes.setText("Ещё раз")
        self.tell(text, RED)

    def tell(self, text, color):
        self.text.setStyleSheet(f"color: {color};")
        self.text.setText(text)
