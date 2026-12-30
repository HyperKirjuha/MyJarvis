"""Окна Джарвиса: главное со светящимся кругом, «Настройки» и «Мои команды»."""
import math
import re
import threading
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QBrush, QColor, QDesktopServices, QIcon, QKeySequence, QPainter, QPen,
                           QRadialGradient)
from PySide6.QtWidgets import (QAbstractButton, QCheckBox, QComboBox, QFileDialog,
                               QGridLayout, QHBoxLayout, QKeySequenceEdit, QLabel, QLineEdit,
                               QListWidget,
                               QListWidgetItem, QProgressBar, QPushButton, QScrollArea, QSlider,
                               QStackedWidget, QVBoxLayout, QWidget)

import channels
import folders
import keyboard
import listener
import models
import neural
import replies
import screenshots
import skills
import storage
import system
from about import TELEGRAM, VERSION
from hologram import Hologram
from model_fix import ManualButton

MIC_TEST = 6  # сколько секунд длится проверка микрофона
CYAN, GREEN, ORANGE, RED = "#3ddcff", "#4ade70", "#ff9838", "#d04848"
TEXT, GREY = "#dce4f0", "#868c98"
PANEL, TITLE_BAR, BORDER = "#1b1d26", "#20242e", "#383c48"

DESIGN = (storage.CODE / "design").as_posix()

STYLE = f"""
* {{ font-family: "Segoe UI"; font-size: 14px; color: {TEXT}; }}
QLabel {{ background: transparent; }}
QLineEdit, QComboBox, QListWidget {{
    background: #242832; border: 1px solid {BORDER}; border-radius: 6px; padding: 7px 10px; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {CYAN}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: url("{DESIGN}/arrow.svg"); width: 11px; height: 11px; }}
QCheckBox::indicator, QListWidget::indicator {{ width: 16px; height: 16px;
    background: #242832; border: 1px solid #6a7080; border-radius: 4px; }}
QCheckBox::indicator:checked, QListWidget::indicator:checked {{
    image: url("{DESIGN}/check.svg"); border-color: {CYAN}; }}
QComboBox QAbstractItemView {{ background: #242832; selection-background-color: #1f6f8b; }}
QPushButton {{ background: transparent; border: 2px solid #4a5060; border-radius: 8px;
    padding: 8px 14px; font-weight: bold; }}
QPushButton:hover {{ border-color: {CYAN}; }}
QPushButton#main {{ background: #1f6f8b; border-color: #1f6f8b; }}
QPushButton#main:hover {{ background: #2786a8; }}
QPushButton#add {{ color: {GREEN}; border-color: {GREEN}; }}
QPushButton#add:hover {{ background: #1f3a2a; }}
QPushButton#remove {{ border: none; color: {GREY}; padding: 2px 8px; }}
QPushButton#remove:hover {{ color: {RED}; }}
QSlider::groove:horizontal {{ height: 3px; background: #4a5060; }}
QSlider::sub-page:horizontal {{ background: {CYAN}; }}
QSlider::handle:horizontal {{ background: {CYAN}; width: 14px; height: 14px;
    margin: -6px 0; border-radius: 7px; }}
QProgressBar {{ background: #242832; border: 1px solid {BORDER}; border-radius: 6px;
    min-height: 14px; max-height: 14px; }}
QProgressBar::chunk {{ background: {CYAN}; border-radius: 5px; }}
QProgressBar[voice="true"]::chunk {{ background: {GREEN}; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 8px; }}
QScrollBar::handle:vertical {{ background: #4a5060; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QToolTip, QMenu {{ background: #242832; border: 1px solid {BORDER}; }}
QMenu::item {{ padding: 6px 22px; }}
QMenu::item:selected {{ background: #1f6f8b; }}
"""


def make_label(text, color=TEXT, size=14, bold=False):
    widget = QLabel(text)
    weight = "bold" if bold else "normal"
    widget.setStyleSheet(f"color: {color}; font-size: {size}px; font-weight: {weight};")
    return widget


def make_icon():
    """Значок для трея, окон и панели задач. Рисует его installer/make_icon.py."""
    return QIcon(f"{DESIGN}/icon.ico")


class DotButton(QAbstractButton):
    """Круглая кнопка в заголовке окна. Знак появляется при наведении."""

    def __init__(self, color, sign, tip):
        super().__init__()
        self.color, self.sign = QColor(color), sign
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(24, 24)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.color.lighter(130) if self.underMouse() else self.color)
        painter.drawEllipse(QRectF(5, 5, 14, 14))
        if self.underMouse():
            painter.setPen(QPen(QColor("#101218"), 1.6))
            if self.sign == "close":
                painter.drawLine(9, 9, 15, 15)
                painter.drawLine(15, 9, 9, 15)
            elif self.sign == "minimize":
                painter.drawLine(9, 12, 15, 12)
            else:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(9, 9, 6, 6)


class Frame(QWidget):
    """Тёмное окно со своим заголовком. Закрыть и свернуть значит спрятать."""

    def __init__(self, title):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(title)
        self.really_close = False

        self.bar = QWidget()
        self.bar.setFixedHeight(40)
        row = QHBoxLayout(self.bar)
        row.setContentsMargins(18, 0, 12, 0)
        row.setSpacing(2)
        row.addWidget(make_label(title, GREY))
        row.addStretch()
        for color, sign, tip, action in (
                ("#5f6470", "minimize", "Спрятать в трей", self.close),
                ("#5f6470", "maximize", "На весь экран", self.toggle_size),
                (RED, "close", "Закрыть (Джарвис останется в трее)", self.close)):
            button = DotButton(color, sign, tip)
            button.clicked.connect(action)
            row.addWidget(button)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(1, 1, 1, 1)
        outer.setSpacing(0)
        outer.addWidget(self.bar)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(28, 24, 28, 24)
        self.body.setSpacing(8)
        outer.addLayout(self.body, 1)

    def only_close(self):
        """Маленькому окошку хватит одной кнопки «Закрыть»."""
        for button in self.bar.findChildren(DotButton):
            button.setVisible(button.sign == "close")
            button.setToolTip("Закрыть")

    def toggle_size(self):
        self.showNormal() if self.isMaximized() else self.showMaximized()

    def bring_up(self):
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        if self.really_close:
            event.accept()
        else:
            event.ignore()
            self.hide()

    def changeEvent(self, event):
        # Свернули через панель задач: тоже прячем в трей
        if event.type() == event.Type.WindowStateChange and self.isMinimized():
            QTimer.singleShot(0, self.hide)
        super().changeEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() <= 41:
            self.windowHandle().startSystemMove()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(TITLE_BAR))
        painter.drawRoundedRect(area, 12, 12)
        painter.setBrush(QColor(PANEL))
        painter.drawRoundedRect(area.adjusted(0, 40, 0, 0), 12, 12)
        painter.drawRect(area.adjusted(0, 40, 0, -20))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(BORDER), 1.5))
        painter.drawRoundedRect(area, 12, 12)


class Orb(QWidget):
    """Круг Джарвиса. Ярко светится, когда слушает команду."""

    LOOK = {"loading": (0.25, CYAN), "idle": (0.3, CYAN), "listening": (1.0, CYAN),
            "speaking": (0.75, GREEN), "error": (0.45, RED)}

    def __init__(self):
        super().__init__()
        self.setMinimumSize(320, 320)
        self.state = "loading"
        self.sound = 0.0   # громкость с микрофона
        self.glow = 0.2    # яркость сейчас, плавно идёт к нужной
        self.phase = 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.animate)

    def showEvent(self, event):
        self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()  # в трее круг не рисуется и не тратит процессор

    def animate(self):
        target = self.LOOK[self.state][0]
        if self.state == "listening":
            target += 0.12 * math.sin(self.phase * 5) + 0.25 * self.sound
        self.glow += (target - self.glow) * 0.15
        self.phase += 0.033
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = QPointF(self.width() / 2, self.height() / 2)
        full = min(self.width(), self.height()) / 2
        radius = full * 0.76
        glow = max(0.0, min(1.3, self.glow))
        color = QColor(self.LOOK[self.state][1])

        def tint(alpha):
            result = QColor(color)
            result.setAlphaF(max(0.0, min(1.0, alpha)))
            return result

        light = QRadialGradient(center, full)
        light.setColorAt(0, tint(0.6 * glow))
        light.setColorAt(0.72, tint(0.32 * glow))
        light.setColorAt(1, tint(0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(light))
        painter.drawEllipse(center, full, full)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        line = 0.35 + 0.65 * min(1, glow)
        painter.setPen(QPen(tint(line), radius * 0.03))
        painter.drawEllipse(center, radius, radius)
        painter.setPen(QPen(tint(line), radius * 0.014))
        painter.drawEllipse(center, radius * 0.82, radius * 0.82)

        size = radius * 0.11
        for number in range(12):  # квадратики медленно едут по кольцу
            painter.save()
            painter.translate(center)
            painter.rotate(number * 30 + self.phase * 6)
            painter.drawRect(QRectF(-size / 2, -radius * 0.91 - size / 2, size, size))
            painter.restore()

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(tint(0.2 + 0.4 * glow))
        middle = radius * (0.47 + 0.08 * self.sound * min(1, glow))
        painter.drawEllipse(center, middle, middle)
        core = QColor("#c8faff") if self.state != "error" else QColor("#ffd0d0")
        core.setAlphaF(min(1.0, 0.35 + 0.65 * glow))
        painter.setBrush(core)
        painter.drawEllipse(center, radius * 0.27, radius * 0.27)


class MainWindow(Frame):
    model_again = Signal()       # «Скачать снова»
    model_chosen = Signal(str)   # «Выбрать модель вручную»: папка или архив
    STATUS = {"loading": "Загружаюсь…", "listening": "Слушаю…",
              "speaking": "Отвечаю…", "error": "Есть проблема"}

    def __init__(self, wake_word):
        super().__init__("Мой Джарвис")
        self.wake_word = wake_word
        self.last_heard = ""

        name = QVBoxLayout()
        name.setSpacing(0)
        name.addWidget(make_label("ДЖАРВИС", size=34, bold=True))
        name.addWidget(make_label(f"версия {VERSION}", GREEN))
        self.commands_button = QPushButton("КОМАНДЫ")
        self.settings_button = QPushButton("НАСТРОЙКИ")
        top = QHBoxLayout()
        top.setSpacing(10)
        top.addLayout(name)
        top.addStretch()
        for button in (self.commands_button, self.settings_button):
            top.addWidget(button, alignment=Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(top)

        self.orb = Orb()
        self.hologram = Hologram()
        self.stage = QStackedWidget()  # круг, а на время броска стол с монеткой
        self.stage.addWidget(self.orb)
        self.stage.addWidget(self.hologram)
        self.hologram.finished.connect(lambda: self.stage.setCurrentWidget(self.orb))
        self.body.addWidget(self.stage, 1)
        self.status = make_label("", CYAN, 22, True)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body.addWidget(self.status)
        self.body.addWidget(self.make_fix())
        self.body.addSpacing(14)

        cells = QHBoxLayout()
        self.mic = self.add_cell(cells, "Микрофон", GREEN, "…")
        self.recognizer = self.add_cell(cells, "Распознавание", ORANGE, "…")
        self.memory = self.add_cell(cells, "Память", CYAN, "…")
        self.body.addLayout(cells)
        self.body.addSpacing(12)
        lines = QGridLayout()
        lines.setVerticalSpacing(3)
        lines.setColumnStretch(1, 1)
        self.lines = {}
        for number, (key, title) in enumerate((("heard", "Услышал:"), ("understood", "Понял:"),
                                               ("answer", "Ответил:"))):
            lines.addWidget(make_label(title, GREY, 13), number, 0, Qt.AlignmentFlag.AlignTop)
            self.lines[key] = make_label("…", TEXT if key == "heard" else GREY, 13)
            self.lines[key].setWordWrap(True)
            if key != "heard":  # текст ошибки от нейросети показываем как есть
                self.lines[key].setTextFormat(Qt.TextFormat.PlainText)
                self.lines[key].setTextInteractionFlags(
                    Qt.TextInteractionFlag.TextSelectableByMouse)
            lines.addWidget(self.lines[key], number, 1)
        self.body.addLayout(lines)
        self.telegram = QPushButton("Наш Telegram")
        self.telegram.setToolTip(TELEGRAM)
        self.telegram.setCursor(Qt.CursorShape.PointingHandCursor)
        self.telegram.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(TELEGRAM)))
        self.body.addSpacing(4)
        self.body.addWidget(self.telegram, alignment=Qt.AlignmentFlag.AlignCenter)
        self.resize(600, 790)

        self.memory_timer = QTimer(self)
        self.memory_timer.timeout.connect(self.show_memory)
        self.memory_timer.start(3000)
        self.show_memory()
        self.set_state("loading")

    def make_fix(self):
        """Что делать, если модель не скачалась. Обычно спрятано."""
        self.fix = QWidget()
        column = QVBoxLayout(self.fix)
        column.setContentsMargins(0, 4, 0, 0)
        self.fix_text = make_label("", ORANGE, 13)
        self.fix_text.setWordWrap(True)
        self.fix_text.setTextFormat(Qt.TextFormat.PlainText)
        self.fix_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        column.addWidget(self.fix_text)
        self.fix_buttons = QWidget()
        row = QHBoxLayout(self.fix_buttons)
        row.setContentsMargins(0, 0, 0, 0)
        self.fix_again = QPushButton("Скачать снова")
        self.fix_again.setObjectName("main")
        self.fix_again.clicked.connect(self.model_again)
        self.fix_manual = ManualButton()
        self.fix_manual.chosen.connect(self.model_chosen)
        self.fix_later = QPushButton("Позже")
        self.fix_later.clicked.connect(self.fix.hide)
        row.addStretch()
        for button in (self.fix_again, self.fix_manual, self.fix_later):
            row.addWidget(button)
        row.addStretch()
        column.addWidget(self.fix_buttons)
        self.fix.hide()
        return self.fix

    def show_model_problem(self, item, text):
        vital = item is not models.BIG
        if vital:
            self.status.setText("Нужна модель речи")
        else:
            text += "\nПока слушает быстрая модель, командами можно пользоваться."
        self.fix_text.setText(text[0].upper() + text[1:])
        self.fix_manual.setVisible(models.by_hand(item))
        self.fix_later.setVisible(not vital)
        self.fix_buttons.show()
        self.fix.show()

    def show_model_progress(self, text):
        self.fix_text.setText(text[0].upper() + text[1:])
        self.fix_buttons.hide()
        self.fix.show()

    def add_cell(self, row, title, color, value):
        cell = QVBoxLayout()
        cell.setSpacing(0)
        cell.addWidget(make_label("●  " + title, color, 15, True))
        text = make_label(value, GREY, 12)
        text.setContentsMargins(20, 0, 0, 0)
        cell.addWidget(text)
        row.addLayout(cell, 1)
        return text

    def show_memory(self):
        if self.isVisible() or self.memory.text() == "…":
            self.memory.setText(f"{system.memory_mb()} МБ")

    def set_state(self, state):
        self.orb.state = state
        color = Orb.LOOK[state][1] if state != "idle" else GREY
        self.status.setStyleSheet(f"color: {color}; font-size: 22px; font-weight: bold;")
        self.status.setText(self.STATUS.get(state)
                            or f"Скажи «{self.wake_word.capitalize()}»")

    def show_throw(self, kind, result):
        self.stage.setCurrentWidget(self.hologram)
        self.hologram.throw(kind, result)

    def hideEvent(self, event):
        self.stage.setCurrentWidget(self.orb)
        super().hideEvent(event)

    def set_level(self, level):
        self.orb.sound += (level - self.orb.sound) * 0.5

    def set_microphone(self, name):
        short = re.sub(r"^Microphone \((?:\d+- )?(.*?)\)?$", r"\1", name)
        self.mic.setText(short)

    def set_heard(self, text, confidence):
        self.last_heard = text
        color = GREEN if confidence >= 75 else ORANGE if confidence >= 45 else RED
        self.lines["heard"].setText(
            f"«{text}» <span style='color:{color}'>— уверенность {confidence}%</span>"
            if text else "только имя")

    def set_understood(self, text):
        self.lines["understood"].setText(f"«{text}»" if text else "не нашёл такой команды")

    def set_answer(self, text):
        self.lines["answer"].setText(text)

    def set_problem(self, text):
        if text:
            self.lines["answer"].setText(text)


class SettingsWindow(Frame):
    saved = Signal(dict)
    mic_test_started = Signal(int)
    key_checked = Signal(str, str)  # какая нейросеть, что не так (пусто = ключ подошёл)

    def __init__(self, settings, knows_word):
        super().__init__("Настройки")
        self.settings = settings
        self.knows_word = knows_word
        self.voices = []
        self.keys = {}  # введённые ключи; в файл попадают по кнопке «Сохранить»

        self.mic = QComboBox()
        self.voice = QComboBox()
        volume_row, self.volume = self.make_slider("Как громко отвечает Джарвис")
        sense_row, self.sensitivity = self.make_slider(
            "Больше: слышит тихую речь. Меньше: реже срабатывает случайно")
        self.sensitivity.setToolTip("Обычно хватает 50%. Тебя не слышит: больше. "
                                    "Отзывается на посторонние разговоры: меньше")
        self.model = QComboBox()
        self.model.addItem("Быстрая (маленькая)", "small")
        self.model.addItem("Точная (большая), скачает 2 ГБ" if models.missing(models.BIG)
                           else "Точная (большая)", "big")
        self.model.setToolTip("Точная занимает на 1 ГБ памяти больше. Если её ещё нет, "
                              "Джарвис сам скачает 2 ГБ")
        self.disk = QComboBox()
        self.character = QComboBox()
        for title, key in replies.CHARACTERS.items():
            self.character.addItem(title, key)
        self.my_channel = QLineEdit()
        self.my_channel.setPlaceholderText("youtube.com/@имя")
        self.twitch, self.youtube = QLineEdit(), QLineEdit()
        for field in (self.twitch, self.youtube):
            field.setPlaceholderText("название канала, без ключа")
        youtube_box = self.with_hint(
            self.youtube, "чтобы стримить сразу на Twitch и YouTube, нужен плагин для OBS")
        self.smart = QCheckBox("спрашивать, если команды нет в списке")
        self.service = QComboBox()
        for key, title in neural.SERVICES.items():
            self.service.addItem(title, key)
        self.service.currentIndexChanged.connect(self.show_key)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("ключ API этой нейросети")
        self.key.textEdited.connect(self.remember_key)
        self.check = QPushButton("Проверить ключ")
        self.check.clicked.connect(self.check_key)
        self.key_checked.connect(self.show_check)
        key_box = QWidget()
        row = QHBoxLayout(key_box)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.key, 1)
        row.addWidget(self.check)

        self.answer_mode = QComboBox()
        self.answer_mode.addItem("Быстрый ответ", "fast")
        self.answer_mode.addItem("Умный ответ (думает дольше)", "smart")
        self.chime = QCheckBox("тихое «дзынь», когда услышал имя")
        self.city = QLineEdit()
        self.city.setPlaceholderText("определяется автоматически")
        self.clip = QKeySequenceEdit()
        self.clip.setMaximumSequenceLength(1)
        self.shots = QLineEdit()
        self.shots.setPlaceholderText(screenshots.default_folder())
        browse = QPushButton("Выбрать…")
        browse.clicked.connect(self.choose_folder)
        shots_box = QWidget()
        row = QHBoxLayout(shots_box)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.shots, 1)
        row.addWidget(browse)

        self.night = QComboBox()
        self.night.addItem("Спящий режим", "sleep")
        self.night.addItem("Выключение (спросит «Точно?»)", "off")
        self.prank = QCheckBox("выпадает то, что выбрано ниже")
        self.prank_coin, self.prank_dice = QComboBox(), QComboBox()
        self.prank_coin.addItem("Орёл", "heads")
        self.prank_coin.addItem("Решка", "tails")
        for number in range(1, 7):
            self.prank_dice.addItem(str(number), number)
        for box in (self.prank_coin, self.prank_dice):
            box.setEnabled(False)
            self.prank.toggled.connect(box.setEnabled)

        self.mic_test = QPushButton("Проверить микрофон")
        self.mic_test.clicked.connect(self.start_mic_test)
        self.mic_level = QProgressBar()
        self.mic_level.setRange(0, 100)
        self.mic_level.setTextVisible(False)
        self.mic_text = make_label("", GREY, 12)
        self.mic_timer = QTimer(self)
        self.mic_timer.setSingleShot(True)
        self.mic_timer.timeout.connect(self.finish_mic_test)
        test_box = QWidget()
        column = QGridLayout(test_box)
        column.setContentsMargins(0, 0, 0, 0)
        column.setVerticalSpacing(3)
        column.addWidget(self.mic_test, 0, 0)
        column.addWidget(self.mic_level, 0, 1)
        column.addWidget(self.mic_text, 1, 0, 1, 2)
        column.setColumnStretch(1, 1)

        self.wake = QLineEdit()
        self.autostart = QCheckBox("включать вместе с компьютером")
        self.polls = QCheckBox("спрашивать моё мнение при запуске")
        self.tray = QCheckBox("прятать в трей (не выключать)")
        self.tray.setChecked(True)
        self.tray.setEnabled(False)
        self.tray.setToolTip("Всегда так. Выключить: правой кнопкой по значку в трее → «Выход»")

        page = QWidget()
        grid = QGridLayout(page)
        grid.setContentsMargins(0, 0, 14, 0)
        grid.setVerticalSpacing(11)
        grid.setColumnStretch(1, 1)
        grid.setColumnMinimumWidth(0, 210)
        number = 0
        for section, rows in (
                ("Слух", (("Микрофон", self.mic), ("Чувствительность", sense_row),
                          ("", test_box), ("Распознавание", self.model),
                          ("Слово активации", self.wake), ("Звук после имени", self.chime))),
                ("Голос", (("Голос ответа", self.voice), ("Характер", self.character),
                           ("Громкость ответа", volume_row))),
                ("Нейросеть", (("Умный режим", self.smart), ("Нейросеть", self.service),
                               ("Ответ", self.with_hint(
                                   self.answer_mode, "выбор работает для Gemini; самая умная "
                                                     "модель отвечает только с платным ключом")),
                               ("Ключ API", key_box))),
                ("Погода и клипы", (
                    ("Город", self.with_hint(
                        self.city, "если город неправильный, впиши свой. Если поле пустое, "
                                   "город определяется через интернет, не всегда точно")),
                    ("Сохранить клип", self.with_hint(
                        self.clip, "щёлкни и нажми клавиши «мгновенного повтора» NVIDIA, "
                                   "обычно это Alt+F10")),
                    ("Папка скриншотов", shots_box))),
                ("Канал и трансляция", (
                    ("Мой канал", self.with_hint(
                        self.my_channel, "ссылка; её откроет команда «открой мой канал»")),
                    ("Twitch для стрима", self.twitch),
                    ("YouTube для стрима", youtube_box))),
                ("Монетка и кубик", (("Пранк-режим", self.prank), ("Монетка", self.prank_coin),
                                     ("Кубик", self.prank_dice))),
                ("Компьютер", (("«Я пошёл спать»", self.night), ("Диск для новых папок", self.disk),
                               ("Автозапуск с Windows", self.autostart),
                               ("Показывать голосования", self.polls),
                               ("При закрытии окна", self.tray)))):
            grid.addWidget(make_label(section, CYAN, 16, True), number, 0, 1, 2)
            number += 1
            for title, widget in rows:
                grid.addWidget(make_label(title, size=15, bold=True), number, 0)
                grid.addWidget(widget, number, 1)
                number += 1
        grid.setRowStretch(number, 1)
        for widget in page.findChildren(QComboBox) + page.findChildren(QSlider):
            widget.wheelEvent = lambda event: event.ignore()  # колесо листает страницу
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(page)
        self.body.addWidget(self.scroll, 1)
        self.body.addSpacing(8)

        save = QPushButton("Сохранить")
        save.setObjectName("main")
        save.setMinimumWidth(190)
        save.clicked.connect(self.save)
        self.message = make_label("", GREEN)
        self.message.setWordWrap(True)
        bottom = QHBoxLayout()
        bottom.addWidget(save)
        bottom.addSpacing(12)
        bottom.addWidget(self.message, 1)
        self.body.addLayout(bottom)
        self.resize(680, 760)

    @staticmethod
    def with_hint(widget, text):
        """Поле с серой подписью под ним."""
        box = QWidget()
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(3)
        column.addWidget(widget)
        hint = make_label(text, GREY, 12)
        hint.setWordWrap(True)
        column.addWidget(hint)
        return box

    def choose_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Куда сохранять скриншоты",
                                                self.shots.text())
        if path:
            self.shots.setText(path.replace("/", "\\"))

    @staticmethod
    def make_slider(tip):
        """Ползунок от 0 до 100 с процентами справа."""
        box = QWidget()
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(0, 100)
        slider.setToolTip(tip)
        percent = make_label("0%", CYAN)
        percent.setFixedWidth(44)
        slider.valueChanged.connect(lambda value: percent.setText(f"{value}%"))
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(slider)
        row.addWidget(percent)
        return box, slider

    def set_voices(self, names):
        self.voices = names
        self.fill_voices()  # окно могли открыть раньше, чем голоса нашлись

    def fill_voices(self):
        self.voice.clear()
        self.voice.addItems(self.voices or ["Русский голос не найден"])
        self.voice.setEnabled(bool(self.voices))
        self.voice.setCurrentIndex(max(0, self.voice.findText(self.settings["voice"])))

    # --- Проверка микрофона ---

    def start_mic_test(self):
        self.mic_heard, self.mic_best, self.mic_overload = 0, 0.0, 0
        self.mic_text.setText("Говори что-нибудь: зелёная полоска значит, что слышен голос")
        self.mic_test.setEnabled(False)
        self.mic_test_started.emit(MIC_TEST)
        self.mic_timer.start(MIC_TEST * 1000)

    def show_mic_level(self, level, is_voice, overload):
        if self.mic_timer.isActive():
            self.mic_overload += overload
            self.mic_level.setValue(round(level * 100))
            self.mic_best = max(self.mic_best, level)
            self.mic_heard += is_voice
            if self.mic_level.property("voice") != is_voice:
                self.mic_level.setProperty("voice", is_voice)
                self.mic_level.style().polish(self.mic_level)

    def finish_mic_test(self):
        self.mic_level.setValue(0)
        self.mic_test.setEnabled(True)
        if self.mic_best == 0:
            text = "Звука нет совсем. Проверь, что микрофон включён"
        elif self.mic_overload >= 2:
            text = "Слишком громко, звук хрипит. Убавь громкость микрофона в Windows"
        elif self.mic_heard < 3:  # меньше 0,6 секунды: это не речь
            text = "Голос не слышен. Говори ближе или добавь чувствительности"
        elif self.mic_best < 0.25:
            text = "Голос слышен, но тихо. Добавь чувствительности"
        else:
            text = "Отлично, голос слышен хорошо"
        self.mic_text.setText(text)

    # --- Нейросеть ---

    def show_key(self):
        self.key.setText(self.keys.get(self.service.currentData(), ""))

    def remember_key(self, text):
        self.keys[self.service.currentData()] = text.strip()

    def check_key(self):
        service = self.service.currentData()
        key = self.keys.get(service, "")
        if not key:
            self.tell("Сначала вставь ключ", RED)
            return
        self.check.setEnabled(False)
        self.tell("Проверяю ключ…", GREY)

        def work():
            try:
                neural.check_key(service, key)
                problem = ""
            except neural.NeuralError as error:
                problem = str(error)
            self.key_checked.emit(service, problem)
        threading.Thread(target=work, daemon=True).start()

    def show_check(self, service, problem):
        self.check.setEnabled(True)
        name = neural.SERVICES[service]
        if problem:
            self.tell(f"{name}: {problem}", RED)
        else:
            self.tell(f"{name}: ключ подходит. Не забудь сохранить")

    def bring_up(self):
        self.fill()
        super().bring_up()

    def fill(self):
        self.tell("")
        self.mic.clear()
        self.mic.addItem("Как в Windows", "")
        chosen = self.settings["microphone"]
        names = listener.list_microphones()
        for name in names:
            self.mic.addItem(name, name)
        if chosen and chosen not in names:
            self.mic.addItem(f"{chosen} (не подключён)", chosen)
        self.mic.setCurrentIndex(max(0, self.mic.findData(chosen)))
        self.fill_voices()
        self.character.setCurrentIndex(
            max(0, self.character.findData(self.settings["character"])))
        self.my_channel.setText(self.settings["my_channel"])
        self.twitch.setText(self.settings["twitch"])
        self.youtube.setText(self.settings["youtube"])
        self.volume.setValue(self.settings["volume"])
        self.sensitivity.setValue(self.settings["sensitivity"])
        self.model.setCurrentIndex(max(0, self.model.findData(self.settings["model"])))
        self.keys = neural.load_keys()
        self.smart.setChecked(self.settings["smart"])
        self.service.setCurrentIndex(max(0, self.service.findData(self.settings["service"])))
        self.show_key()
        self.answer_mode.setCurrentIndex(
            max(0, self.answer_mode.findData(self.settings["answer_mode"])))
        self.chime.setChecked(self.settings["chime"])
        self.polls.setChecked(self.settings["polls"])
        self.city.setText(self.settings["city"])
        self.clip.setKeySequence(QKeySequence(self.settings["clip_keys"]))
        self.shots.setText(self.settings["screenshots"])
        self.night.setCurrentIndex(max(0, self.night.findData(self.settings["night"])))
        self.prank.setChecked(self.settings["prank"])
        self.prank_coin.setCurrentIndex(
            max(0, self.prank_coin.findData(self.settings["prank_coin"])))
        self.prank_dice.setCurrentIndex(
            max(0, self.prank_dice.findData(self.settings["prank_dice"])))
        self.disk.clear()
        disks = folders.list_disks()
        current = folders.default_disk(self.settings["disk"])
        for letter in disks:
            self.disk.addItem(f"Диск {letter}", letter)
        if current not in disks:
            self.disk.addItem(f"Диск {current} (сейчас не подключён)", current)
        self.disk.setCurrentIndex(self.disk.findData(current))
        self.wake.setText(self.settings["wake_word"].capitalize())
        self.autostart.setChecked(system.autostart_enabled())

    def tell(self, text, color=GREEN):
        self.message.setStyleSheet(f"color: {color};")
        self.message.setText(text)

    def save(self):
        wake = self.wake.text().strip().lower()
        if not re.fullmatch(r"[а-яё]{3,}", wake):
            self.tell("Слово активации: одно русское слово, хотя бы 3 буквы", RED)
            return
        if not self.knows_word(wake):
            self.tell(f"Модель речи не знает слово «{wake}», выбери другое", RED)
            return
        try:
            twitch = channels.clean(self.twitch.text(), "Twitch")
            youtube = channels.clean(self.youtube.text(), "YouTube")
            my_channel = channels.link(self.my_channel.text())
        except channels.ChannelError as error:
            self.tell(str(error), RED)
            return
        clip = self.clip.keySequence().toString().replace("Meta", "Win")
        if not keyboard.split_keys(clip):
            self.tell("Эту клавишу нажать не смогу, выбери другую. Обычно это Alt+F10", RED)
            return
        folder = self.shots.text().strip().strip('"')
        if folder and not Path(folder).is_dir():
            self.tell("Такой папки для скриншотов нет", RED)
            return
        self.settings.update(
            answer_mode=self.answer_mode.currentData(), chime=self.chime.isChecked(),
            polls=self.polls.isChecked(),
            city=" ".join(self.city.text().split()), clip_keys=clip, screenshots=folder,
            character=self.character.currentData(), twitch=twitch, youtube=youtube,
            my_channel=my_channel, night=self.night.currentData(),
            prank=self.prank.isChecked(), prank_coin=self.prank_coin.currentData(),
            prank_dice=self.prank_dice.currentData(),
            microphone=self.mic.currentData() or "",
            voice=self.voice.currentText() if self.voices else self.settings["voice"],
            volume=self.volume.value(), wake_word=wake,
            sensitivity=self.sensitivity.value(), disk=self.disk.currentData(),
            model=self.model.currentData(), smart=self.smart.isChecked(),
            service=self.service.currentData())
        try:
            neural.save_keys(self.keys)
            storage.save_settings(self.settings)
            if self.autostart.isChecked() != system.autostart_enabled():
                system.set_autostart(self.autostart.isChecked())
        except OSError as error:
            self.tell(f"Не получилось сохранить: {error}", RED)
            return
        self.saved.emit(dict(self.settings))
        if self.settings["smart"] and not self.keys.get(self.settings["service"]):
            self.tell("Сохранено, но для умного режима нужен ключ", ORANGE)
        else:
            self.tell("Сохранено")


class CommandsWindow(Frame):
    changed = Signal(list)

    def __init__(self, commands):
        super().__init__("Мои команды")
        self.commands = commands
        self.adder = AddWindow(self.taken)
        self.adder.added.connect(self.add)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body.addWidget(self.scroll, 1)
        button = QPushButton("+ Добавить")
        button.setObjectName("add")
        button.clicked.connect(self.adder.bring_up)
        self.body.addWidget(button, alignment=Qt.AlignmentFlag.AlignRight)
        self.resize(700, 560)
        self.refresh()

    def taken(self, phrase):
        return any(c["phrase"].lower() == phrase for c in storage.MODES + self.commands)

    def refresh(self):
        page = QWidget()
        grid = QGridLayout(page)
        grid.setContentsMargins(0, 0, 8, 0)
        grid.setVerticalSpacing(14)
        grid.setColumnStretch(1, 1)
        grid.setHorizontalSpacing(24)
        rows = [(phrase, result, None) for phrase, result in skills.HELP]
        for command in storage.MODES + self.commands:
            names = [self.short(target) for target in command["open"]]
            rows.append((f"«{command['phrase']}»", " + ".join(names),
                         command if command in self.commands else None))
        for number, (phrase, result, command) in enumerate(rows):
            grid.addWidget(make_label(phrase, size=15, bold=True), number, 0)
            text = make_label("→ " + result, GREY, 15)
            text.setWordWrap(True)
            grid.addWidget(text, number, 1)
            if command:
                remove = QPushButton("✕")
                remove.setObjectName("remove")
                remove.setToolTip("Убрать команду из списка")
                remove.clicked.connect(lambda _=False, c=command: self.remove(c))
                grid.addWidget(remove, number, 2)
        grid.setRowStretch(len(rows), 1)
        self.scroll.setWidget(page)

    @staticmethod
    def short(target):
        if re.match(r"https?://", target):
            return re.sub(r"https?://(www\.)?", "", target).rstrip("/")
        return re.split(r"[\\/]", target)[-1]

    def add(self, command):
        self.update_commands(self.commands + [command])

    def remove(self, command):
        self.update_commands([c for c in self.commands if c is not command])

    def update_commands(self, commands):
        self.commands = commands
        storage.save_commands(commands)
        self.changed.emit(list(commands))
        QTimer.singleShot(0, self.refresh)


class AddWindow(Frame):
    added = Signal(dict)

    def __init__(self, taken):
        super().__init__("Новая команда")
        self.taken = taken
        self.body.addWidget(make_label("Что ты скажешь", size=15, bold=True))
        self.phrase = QLineEdit()
        self.phrase.setPlaceholderText("например: время учиться")
        self.body.addWidget(self.phrase)
        self.body.addSpacing(8)
        self.body.addWidget(make_label("Что открыть (можно несколько)", size=15, bold=True))
        self.search = QLineEdit()
        self.search.setPlaceholderText("поиск программы")
        self.search.textChanged.connect(self.filter)
        self.body.addWidget(self.search)
        self.list = QListWidget()
        self.body.addWidget(self.list, 1)
        self.extra = QLineEdit()
        self.extra.setPlaceholderText("или сайт, например youtube.com")
        browse = QPushButton("Файл…")
        browse.clicked.connect(self.browse)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.extra, 1)
        row.addWidget(browse)
        self.body.addLayout(row)
        self.message = make_label("", RED)
        self.message.setWordWrap(True)
        save = QPushButton("Добавить")
        save.setObjectName("main")
        save.clicked.connect(self.save)
        bottom = QHBoxLayout()
        bottom.addWidget(self.message, 1)
        bottom.addWidget(save)
        self.body.addLayout(bottom)
        self.resize(480, 560)

    def set_programs(self, names):
        self.list.clear()
        for name in names:
            item = QListWidgetItem(name)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.list.addItem(item)

    def items(self):
        return [self.list.item(i) for i in range(self.list.count())]

    def filter(self, text):
        for item in self.items():
            item.setHidden(text.lower() not in item.text().lower())

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Что открыть")
        if path:
            self.extra.setText(path.replace("/", "\\"))

    def bring_up(self):
        self.phrase.clear()
        self.search.clear()
        self.extra.clear()
        self.message.clear()
        for item in self.items():
            item.setCheckState(Qt.CheckState.Unchecked)
        super().bring_up()
        self.phrase.setFocus()

    def save(self):
        phrase = " ".join(self.phrase.text().lower().split()).strip("«».,!? ")
        targets = [i.text() for i in self.items() if i.checkState() == Qt.CheckState.Checked]
        extra = self.extra.text().strip().strip('"')
        if not re.fullmatch(r"[а-яё -]{3,}", phrase):
            self.message.setText("Напиши фразу русскими буквами, числа тоже словами")
            return
        if self.taken(phrase):
            self.message.setText("Такая команда уже есть")
            return
        if extra:
            if re.match(r"[A-Za-z]:\\", extra) or re.match(r"https?://\S+$", extra):
                targets.append(extra)
            elif re.fullmatch(r"[\w-]+(\.[\w-]+)+(/\S*)?", extra):
                targets.append("https://" + extra)
            else:
                self.message.setText("Не понял адрес сайта. Пример: youtube.com")
                return
        if not targets:
            self.message.setText("Выбери, что открыть")
            return
        self.added.emit({"phrase": phrase, "open": targets})
        self.close()
