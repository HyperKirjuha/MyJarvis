"""Окошко голосования."""
import threading

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton

import poll
from windows import CYAN, GREEN, GREY, RED, Frame, make_label


class PollWindow(Frame):
    loaded = Signal(str, object)  # что с голосованием и само голосование
    sent = Signal(object, bool)   # какое отправляли и приняла ли форма

    def __init__(self):
        super().__init__("Голосование")
        self.poll = None
        self.sending = False
        self.question = make_label("", size=20, bold=True)
        self.question.setWordWrap(True)
        self.body.addWidget(self.question)
        self.body.addWidget(make_label("Голосование анонимное", GREY, 12))
        self.body.addSpacing(6)
        self.choices = []
        self.place = self.body.count()  # сюда встают кнопки вариантов
        self.message = make_label("", CYAN)
        self.message.setWordWrap(True)
        self.body.addWidget(self.message)
        self.body.addStretch()
        self.later = QPushButton("Не сейчас")
        self.later.clicked.connect(self.close)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(self.later)
        self.body.addLayout(row)
        self.loaded.connect(self.on_loaded)
        self.sent.connect(self.on_sent)
        self.closer = QTimer(self)
        self.closer.setSingleShot(True)
        self.closer.timeout.connect(self.close)
        self.only_close()

    def check(self):
        """При запуске: спрашивает GitHub, не задерживая программу."""
        threading.Thread(target=lambda: self.loaded.emit(*poll.look()), daemon=True).start()

    def on_loaded(self, state, found):
        if state == "open":
            self.ask(found)

    def ask(self, found):
        if self.sending:
            self.bring_up()
            return
        self.closer.stop()
        self.poll = found
        self.question.setText(found.question)
        self.message.setText("")
        self.later.show()
        for button in self.choices:
            button.hide()
            button.deleteLater()
        self.choices = []
        for number, option in enumerate(found.options):
            button = QPushButton(poll.button_text(option))
            button.clicked.connect(lambda _=False, value=option: self.vote(value))
            self.body.insertWidget(self.place + number, button)
            self.choices.append(button)
        self.resize(480, 210 + 46 * len(self.choices))
        self.bring_up()

    def vote(self, option):
        if self.sending:
            return
        self.sending = True
        self.enable(False)
        self.tell("Отправляю…", CYAN)
        chosen = self.poll
        threading.Thread(target=lambda: self.sent.emit(chosen, poll.send(chosen, option)),
                         daemon=True).start()

    def on_sent(self, chosen, accepted):
        self.sending = False
        if not accepted:
            self.enable(True)
            self.tell("Не получилось отправить. Проверь интернет и попробуй ещё раз", RED)
            return
        poll.remember(chosen)
        self.later.hide()
        self.tell("Спасибо! Голос принят", GREEN)
        self.closer.start(2500)

    def enable(self, on):
        for button in self.choices:
            button.setEnabled(on)

    def tell(self, text, color):
        self.message.setStyleSheet(f"color: {color};")
        self.message.setText(text)
