"""Помощник установщика: скачивает модели с полоской, а при удалении убирает за собой.

Установщик запускает его так:
  MyJarvis.exe --setup small|big|keep [--autostart on|off]
  MyJarvis.exe --remove [--all]
"""
import re
import shutil
import threading

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QProgressBar, QPushButton

import journal
import models
import storage
import system
from model_fix import Adopter, ManualButton
from windows import CYAN, GREY, ORANGE, Frame, make_label


def clean_up(everything):
    """Убирает автозапуск, модели и журнал, а если попросили, то и личные данные."""
    if not storage.INSTALLED:
        return  # при запуске из исходников это стёрло бы рабочую папку
    if system.autostart_enabled():  # только запись этой программы, не чужой копии
        system.set_autostart(False)
    if everything:
        shutil.rmtree(storage.FOLDER, ignore_errors=True)
        return
    for name in ("model", "voices", "updates"):
        shutil.rmtree(storage.FOLDER / name, ignore_errors=True)
    for path in storage.FOLDER.glob("jarvis.log*"):
        path.unlink(missing_ok=True)
    if not any(storage.FOLDER.iterdir()):
        storage.FOLDER.rmdir()


class SetupWindow(Frame):
    """Окно с полоской загрузки. Код выхода: 0 всё скачано, 1 что-то осталось на потом."""
    told = Signal(str)
    step = Signal(str)
    failed = Signal(object, str)
    done = Signal()

    def __init__(self, options):
        super().__init__("Установка Джарвиса")
        self.stopped = False
        self.app = None
        self.lacking = None
        models.drop_duplicates()
        choice = options[0] if options else "keep"
        settings = storage.load_settings()
        if choice in ("small", "big") and (settings["model"] != choice
                                           or not storage.SETTINGS_FILE.exists()):
            settings["model"] = choice
            storage.save_settings(settings)
        if "--autostart" in options:
            wanted = options[options.index("--autostart") + 1:][:1] == ["on"]
            if wanted != system.autostart_enabled():
                system.set_autostart(wanted)
        self.items = models.NEEDED + [models.BIG] * (settings["model"] == "big")

        self.title = make_label("Скачиваю модель для распознавания речи", size=20, bold=True)
        self.title.setWordWrap(True)
        self.body.addWidget(self.title)
        self.stage = make_label("", GREY)
        self.body.addWidget(self.stage)
        self.line = QProgressBar()
        self.line.setTextVisible(False)
        self.body.addWidget(self.line)
        self.text = make_label("Подключаюсь…", CYAN)
        self.text.setWordWrap(True)
        self.body.addWidget(self.text)
        self.body.addStretch()
        self.again, self.skip = QPushButton("Скачать снова"), QPushButton("Потом")
        self.again.setObjectName("main")
        self.again.hide()
        self.again.clicked.connect(self.start)
        self.skip.clicked.connect(self.close)
        self.manual = ManualButton()
        self.manual.hide()
        self.manual.chosen.connect(self.take)
        self.adopter = Adopter()
        self.adopter.moved.connect(self.show_progress)
        self.adopter.failed.connect(lambda text: self.show_problem(self.lacking, text))
        self.adopter.done.connect(self.start)
        row = QHBoxLayout()
        row.addStretch()
        for button in (self.skip, self.manual, self.again):
            row.addWidget(button)
        self.body.addLayout(row)
        self.resize(560, 380)
        self.only_close()

        self.told.connect(self.show_progress)
        self.step.connect(self.stage.setText)
        self.failed.connect(self.show_problem)
        self.done.connect(lambda: self.app.exit(0))

    def work(self, app):
        self.app = app
        if not any(models.missing(item) for item in self.items):
            return 0
        self.start()
        self.bring_up()
        return app.exec()

    def closeEvent(self, event):
        """Закрыли или нажали «Потом»: Джарвис докачает при первом запуске."""
        self.stopped = self.adopter.stopped = True
        event.accept()
        self.app.exit(1)

    def take(self, path):
        self.again.hide()
        self.manual.hide()
        self.line.setValue(0)
        self.adopter.start(self.lacking, path)

    def start(self):
        self.again.hide()
        self.manual.hide()
        self.line.setValue(0)
        self.show_progress("Подключаюсь…")

        def work():
            need = [item for item in self.items if models.missing(item)]
            try:
                for number, item in enumerate(need, 1):
                    self.step.emit(f"Файл {number} из {len(need)}")
                    models.fetch(item, self.told.emit, lambda: self.stopped)
            except models.Stopped:
                return
            except models.DownloadError as error:
                journal.error("Установка: модель не скачалась", error)
                self.failed.emit(error.item, str(error))
            else:
                self.done.emit()
        threading.Thread(target=work, daemon=True).start()

    def show_progress(self, text):
        percent = re.search(r"(\d+)%", text)
        if percent:
            self.line.setValue(int(percent[1]))
        self.text.setStyleSheet(f"color: {CYAN};")
        self.text.setText(text[0].upper() + text[1:])

    def show_problem(self, item, text):
        self.lacking = item
        self.again.show()
        self.manual.setVisible(models.by_hand(item))
        self.text.setStyleSheet(f"color: {ORANGE};")
        after = "\nМожно нажать «Потом»: Джарвис будет работать с быстрой моделью." \
            if item is models.BIG else ""
        self.text.setText(text[0].upper() + text[1:] + after)
