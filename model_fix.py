"""Кнопка «Выбрать модель вручную» и копирование выбранной модели на место."""
import threading

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QFileDialog, QMenu, QPushButton

import journal
import models


class ManualButton(QPushButton):
    chosen = Signal(str)  # путь к папке или архиву

    def __init__(self):
        super().__init__("Выбрать модель вручную")
        menu = QMenu(self)
        menu.addAction("Скачанный архив .zip…", self.pick_archive)
        menu.addAction("Распакованная папка…", self.pick_folder)
        self.setMenu(menu)

    def pick_archive(self):
        self.tell(QFileDialog.getOpenFileName(self.window(), "Архив с моделью", "",
                                              "Архив (*.zip)")[0])

    def pick_folder(self):
        self.tell(QFileDialog.getExistingDirectory(self.window(), "Папка с моделью"))

    def tell(self, path):
        if path:
            self.chosen.emit(path)


class Adopter(QObject):
    """Копирует модель в стороне от окна, чтобы оно не застывало."""
    moved = Signal(str)
    done = Signal()
    failed = Signal(str)

    def __init__(self):
        super().__init__()
        self.stopped = False

    def start(self, item, path):
        def work():
            try:
                models.adopt(item, path, self.moved.emit, lambda: self.stopped)
            except models.Stopped:
                pass
            except models.DownloadError as error:
                journal.error("Модель, выбранная вручную, не подошла", error)
                self.failed.emit(str(error))
            else:
                self.done.emit()
        threading.Thread(target=work, daemon=True).start()
