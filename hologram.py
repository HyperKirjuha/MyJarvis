"""Монетка и кубик над светящимся голографическим столом."""
import math
import time

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF,
                           QRadialGradient, QTransform)
from PySide6.QtWidgets import QWidget

LANDED = 2.3    # через сколько секунд предмет лежит неподвижно
SHOWN = 6.5     # когда вернуть обычный круг
TILT = math.radians(38)  # под каким углом смотрим на стол
FACES = {1: (0, 1, 0), 6: (0, -1, 0), 2: (0, 0, 1), 5: (0, 0, -1), 3: (1, 0, 0), 4: (-1, 0, 0)}
PIPS = {1: [(0, 0)], 2: [(-1, -1), (1, 1)], 3: [(-1, -1), (0, 0), (1, 1)],
        4: [(-1, -1), (-1, 1), (1, -1), (1, 1)],
        5: [(-1, -1), (-1, 1), (1, -1), (1, 1), (0, 0)],
        6: [(-1, -1), (-1, 0), (-1, 1), (1, -1), (1, 0), (1, 1)]}
LABELS = {"heads": "ОРЁЛ", "tails": "РЕШКА"}


def turn(axis, angle):
    """Поворот вокруг оси."""
    x, y, z = np.array(axis, float) / np.linalg.norm(axis)
    cross = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3) + math.sin(angle) * cross + (1 - math.cos(angle)) * cross @ cross


def resting(kind, result):
    """Как предмет лежит в конце: выпавшая сторона смотрит вверх."""
    yaw = turn((0, 1, 0), math.radians(28))
    if kind == "coin":
        return turn((0, 1, 0), 0) if result == "heads" else turn((1, 0, 0), math.pi)
    normal = np.array(FACES[int(result)], float)
    if normal[1] == 1:
        return yaw
    if normal[1] == -1:
        return yaw @ turn((1, 0, 0), math.pi)
    return yaw @ turn(np.cross(normal, (0, 1, 0)), math.pi / 2)


def height(moment):
    """Высота над столом: бросок и два маленьких отскока."""
    for start, length, top in ((0, 1.5, 2.5), (1.5, 0.45, 0.45), (1.95, 0.3, 0.12)):
        part = (moment - start) / length
        if 0 <= part < 1:
            return 4 * top * part * (1 - part)
    return 0.0


class Hologram(QWidget):
    finished = Signal()

    def __init__(self):
        super().__init__()
        self.kind, self.result = "coin", "heads"
        self.started = 0.0
        self.final = np.eye(3)
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self.step)

    def throw(self, kind, result):
        self.kind, self.result = kind, result
        self.final = resting(kind, result)
        self.started = time.monotonic()
        self.timer.start()

    def step(self):
        if time.monotonic() - self.started > SHOWN:
            self.timer.stop()
            self.finished.emit()
        self.update()

    def hideEvent(self, event):
        self.timer.stop()

    # --- Рисование ---

    def point(self, place):
        """Точка из пространства на экран: смотрим сверху под углом."""
        x, y, z = place
        depth = 7 + z * math.cos(TILT) * -0.6 - y * 0.25  # чем дальше, тем меньше
        size = self.unit * 7 / max(depth, 2)
        return QPointF(self.middle.x() + x * size,
                       self.middle.y() + (z * math.sin(TILT) - y * math.cos(TILT)) * size)

    def paintEvent(self, event):
        moment = time.monotonic() - self.started
        self.unit = min(self.width(), self.height() * 1.05) * 0.142
        self.middle = QPointF(self.width() / 2, self.height() * 0.66)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(min(1, moment / 0.25, max(0, (SHOWN - moment) / 0.5)))
        self.draw_table(painter, moment)
        left = max(0.0, 1 - moment / LANDED)
        spin = turn((1, 0.25, 0.35) if self.kind == "dice" else (1, 0, 0.12),
                    2 * math.pi * (4 if self.kind == "dice" else 6) * left ** 1.6)
        lift = height(moment)
        self.draw_shadow(painter, lift)
        if self.kind == "dice":
            self.draw_dice(painter, spin @ self.final, lift)
        else:
            self.draw_coin(painter, spin @ self.final, lift, left)
        if moment > LANDED:
            self.draw_result(painter, min(1, (moment - LANDED) / 0.3))

    @staticmethod
    def light(alpha, color="#3ddcff"):
        result = QColor(color)
        result.setAlphaF(max(0.0, min(1.0, alpha)))
        return result

    def ring(self, radius, start=0.0, end=360.0):
        steps = max(8, int((end - start) / 5))
        angles = [math.radians(start + (end - start) * i / steps) for i in range(steps + 1)]
        return QPolygonF([self.point((radius * math.cos(a), 0, radius * math.sin(a)))
                          for a in angles])

    def draw_table(self, painter, moment):
        glow = QRadialGradient(self.middle, self.unit * 3)
        glow.setColorAt(0, self.light(0.38))
        glow.setColorAt(1, self.light(0.03))
        painter.setBrush(QBrush(glow))
        painter.setPen(QPen(self.light(0.9), 2.4))
        painter.drawPolygon(self.ring(2.75))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(self.light(0.25), 1))
        for line in range(-5, 6):  # сетка внутри круга
            side = math.sqrt(max(0, 2.6 ** 2 - (line / 2) ** 2))
            painter.drawLine(self.point((line / 2, 0, -side)), self.point((line / 2, 0, side)))
            painter.drawLine(self.point((-side, 0, line / 2)), self.point((side, 0, line / 2)))
        for radius, speed, width in ((2.45, 40, 3), (1.95, -65, 2), (1.35, 90, 2)):
            painter.setPen(QPen(self.light(0.75), width))
            for part in range(3):  # дуги медленно едут по кругу
                begin = moment * speed + part * 120
                painter.drawPolyline(self.ring(radius, begin, begin + 62))
        since = moment - 1.5  # волна в момент падения
        if 0 < since < 0.8:
            painter.setPen(QPen(self.light(0.9 * (1 - since / 0.8)), 3))
            painter.drawPolygon(self.ring(0.5 + since * 2.8))

    def draw_shadow(self, painter, lift):
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.light(0.5 / (1 + lift)))
        painter.drawPolygon(self.ring(0.75 + 0.15 * lift))

    def draw_dice(self, painter, rotation, lift):
        half = 0.62
        center = np.array([0, lift + half, 0])
        eye = np.array([0, math.sin(TILT), math.cos(TILT)])
        for number, normal in FACES.items():
            normal = np.array(normal, float)
            facing = rotation @ normal
            seen = float(facing @ eye)
            if seen <= 0.02:
                continue  # грань с обратной стороны
            side = np.array([0, 0, 1.0]) if abs(normal[2]) < 0.5 else np.array([1.0, 0, 0])
            up = np.cross(normal, side)

            def spot(a, b):
                return self.point(center + rotation @ (normal + a * side + b * up) * half)
            painter.setBrush(self.light(0.25 + 0.4 * seen, "#1c86a8"))
            painter.setPen(QPen(self.light(1, "#a8f2ff"), 2.2,
                                j=Qt.PenJoinStyle.RoundJoin))
            painter.drawPolygon(QPolygonF([spot(-1, -1), spot(1, -1), spot(1, 1), spot(-1, 1)]))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#eafcff"))
            for a, b in PIPS[number]:
                painter.drawPolygon(QPolygonF([
                    spot(a * 0.5 + 0.17 * math.cos(k * math.pi / 8),
                         b * 0.5 + 0.17 * math.sin(k * math.pi / 8)) for k in range(16)]))

    def draw_coin(self, painter, rotation, lift, left):
        radius, thick = 0.95, 0.07
        center = np.array([0, lift + thick + 0.35 * min(1, left * 3), 0])
        eye = np.array([0, math.sin(TILT), math.cos(TILT)])
        top = float((rotation @ (0, 1, 0)) @ eye) > 0
        side = 1 if top else -1

        def spot(a, b, level):
            return self.point(center + rotation @ np.array([a * radius, level, b * radius]))

        def rim(scale, level):
            return QPolygonF([spot(scale * math.cos(k * math.pi / 24),
                                   scale * math.sin(k * math.pi / 24), level) for k in range(48)])
        painter.setPen(QPen(self.light(0.9, "#ffd76a"), 1.5))
        painter.setBrush(self.light(0.9, "#8a6420"))
        painter.drawPolygon(rim(1, -side * thick))
        painter.setBrush(self.light(0.95, "#d9a53a"))
        painter.setPen(QPen(self.light(1, "#ffe9a8"), 2))
        painter.drawPolygon(rim(1, side * thick))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolygon(rim(0.84, side * thick))
        # Рисунок на стороне: у орла птица, у решки цифра
        level = side * thick
        corners = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
        if not top:  # обратная сторона, иначе рисунок будет зеркальным
            corners = [(-1, 1), (1, 1), (1, -1), (-1, -1)]
        square = QPolygonF([QPointF(-100, -100), QPointF(100, -100), QPointF(100, 100),
                            QPointF(-100, 100)])
        place = QTransform.quadToQuad(square, QPolygonF([spot(a, b, level) for a, b in corners]))
        if place is None or abs(float((rotation @ (0, 1, 0)) @ eye)) < 0.12:
            return  # монетка повёрнута ребром
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#5a3d0c"))
        painter.drawPath(place.map(eagle() if top else digit()))

    def draw_result(self, painter, alpha):
        text = LABELS.get(self.result, str(self.result))
        font = QFont("Segoe UI")
        font.setBold(True)
        font.setPixelSize(int(self.unit * 0.95))
        painter.setFont(font)
        box = QRectF(0, self.height() * 0.06, self.width(), self.unit * 1.3)
        painter.setOpacity(painter.opacity() * alpha)
        for shift, light in ((3, 0.2), (1.5, 0.35)):  # свечение вокруг букв
            painter.setPen(self.light(light))
            for dx, dy in ((-shift, 0), (shift, 0), (0, -shift), (0, shift)):
                painter.drawText(box.translated(dx, dy), Qt.AlignmentFlag.AlignCenter, text)
        painter.setPen(QColor("#dffaff"))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)


def eagle():
    """Простая птица с раскрытыми крыльями."""
    path = QPainterPath()
    path.moveTo(0, -52)
    for x, y in ((9, -44), (20, -40), (10, -34), (12, -20), (34, -38), (66, -40), (58, -26),
                 (62, -14), (50, -8), (50, 4), (36, 6), (32, 16), (14, 14), (12, 30), (24, 50),
                 (8, 44), (0, 54), (-8, 44), (-24, 50), (-12, 30), (-14, 14), (-32, 16),
                 (-36, 6), (-50, 4), (-50, -8), (-62, -14), (-58, -26), (-66, -40), (-34, -38),
                 (-12, -20), (-10, -40)):
        path.lineTo(x, y)
    path.closeSubpath()
    return path


def digit():
    path = QPainterPath()
    font = QFont("Segoe UI")
    font.setBold(True)
    font.setPixelSize(130)
    path.addText(0, 0, font, "1")
    box = path.boundingRect()
    return path.translated(-box.center().x(), -box.center().y())
