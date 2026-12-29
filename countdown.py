"""Маленькое окошко с отсчётом таймера поверх всех окон."""
from datetime import datetime

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

CYAN, ORANGE = "#3ddcff", "#ff9838"
SHOW_END = 6  # сколько секунд показывать нули, когда время вышло
EDGE = 24     # отступ от угла экрана


class Countdown(QWidget):
    moved = Signal(str)  # окошко перетащили: «x,y»

    def __init__(self, place=""):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.setToolTip("Таймер. Можно перетащить мышкой")
        self.setWindowTitle("Таймер Джарвиса")
        self.place = place
        self.times = []        # когда сработают таймеры, по порядку
        self.hidden = False    # режим игры
        self.ended = None      # когда закончился последний
        self.grab = None
        self.clock = QTimer(self)
        self.clock.setInterval(200)
        self.clock.timeout.connect(self.refresh)
        self.setFixedSize(168, 62)

    def set_timers(self, times, hidden):
        now = datetime.now()
        finished = [when for when in self.times if when not in times and when <= now]
        if finished:
            self.ended = now
        self.times, self.hidden = sorted(times), hidden
        if self.times or self.ended:
            self.clock.start()
        self.refresh()

    def refresh(self):
        now = datetime.now()
        if self.ended and (now - self.ended).total_seconds() > SHOW_END:
            self.ended = None
        wanted = bool(self.times or self.ended) and not self.hidden
        if wanted and not self.isVisible():
            self.move(self.corner())
            self.show()
        elif not wanted and self.isVisible():
            self.hide()
        if not self.times and not self.ended:
            self.clock.stop()
        self.update()

    def corner(self):
        """Прежнее место, а если его нет на экране, правый верхний угол."""
        try:
            x, y = map(int, self.place.split(","))
            spot = QPoint(x, y)
            middle = spot + QPoint(self.width() // 2, self.height() // 2)
            if QGuiApplication.screenAt(middle):
                return spot
        except ValueError:
            pass
        area = QGuiApplication.primaryScreen().availableGeometry()
        return QPoint(area.right() - self.width() - EDGE, area.top() + EDGE)

    def text(self):
        if self.ended or not self.times:
            return "0:00"
        left = max(0, -int((datetime.now() - self.times[0]).total_seconds() // 1))
        hours, minutes, seconds = left // 3600, left // 60 % 60, left % 60
        return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        soon = bool(self.ended) or bool(self.times) and \
            (self.times[0] - datetime.now()).total_seconds() < 10
        color = QColor(ORANGE if soon else CYAN)
        painter.setPen(QPen(color, 1.5))
        painter.setBrush(QColor(27, 29, 38, 235))
        painter.drawRoundedRect(area, 12, 12)
        if self.ended and datetime.now().microsecond > 500_000:
            return  # нули мигают
        font = QFont("Segoe UI")
        text = self.text()
        font.setPixelSize(32 if len(text) < 8 else 26)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(color)
        more = len(self.times) - 1 if not self.ended else 0
        painter.drawText(area.adjusted(0, -2, 0, -12 if more > 0 else 0),
                         Qt.AlignmentFlag.AlignCenter, text)
        if more > 0:
            font.setPixelSize(11)
            font.setBold(False)
            painter.setFont(font)
            painter.setPen(QColor("#868c98"))
            painter.drawText(area.adjusted(0, 0, 0, -5), Qt.AlignmentFlag.AlignHCenter
                             | Qt.AlignmentFlag.AlignBottom, f"и ещё таймеров: {more}")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.grab = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event):
        if self.grab is not None:
            self.move(event.globalPosition().toPoint() - self.grab)

    def mouseReleaseEvent(self, event):
        if self.grab is not None:
            self.grab = None
            self.place = f"{self.x()},{self.y()}"
            self.moved.emit(self.place)
