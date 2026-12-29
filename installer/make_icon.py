"""Рисует иконку Джарвиса, светящийся реактор, и картинки для установщика.

Запускать нужно, только если хочется изменить рисунок. Готовые файлы лежат в папке design.
"""
import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QBuffer, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import (QBrush, QColor, QGuiApplication, QImage, QPainter, QPen,  # noqa: E402
                           QRadialGradient)

DESIGN = Path(__file__).parent.parent / "design"
CYAN, WHITE = "#3ddcff", "#c8faff"


def tint(alpha, color=CYAN):
    result = QColor(color)
    result.setAlphaF(alpha)
    return result


def draw(painter, center, full):
    """Реактор радиусом full. Чем мельче, тем меньше деталей: иначе будет каша."""
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    none = Qt.BrushStyle.NoBrush
    small = full <= 24
    disc = QRadialGradient(center, full)
    disc.setColorAt(0, QColor("#1d7f9d"))
    disc.setColorAt(0.55, QColor("#0e3a4b"))
    disc.setColorAt(1, QColor("#081a24"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(disc))
    painter.drawEllipse(center, full * 0.97, full * 0.97)

    painter.setBrush(none)
    if small:
        width = max(1.4, full * 0.17)
        painter.setPen(QPen(QColor(CYAN), width))
        painter.drawEllipse(center, full * 0.97 - width / 2, full * 0.97 - width / 2)
    else:
        for width, alpha in ((0.16, 0.10), (0.11, 0.16), (0.07, 0.30)):  # свечение
            painter.setPen(QPen(tint(alpha), full * width))
            painter.drawEllipse(center, full * 0.88, full * 0.88)
        painter.setPen(QPen(QColor(CYAN), full * 0.035))
        painter.drawEllipse(center, full * 0.88, full * 0.88)
        painter.setPen(QPen(QColor(CYAN), full * 0.018))
        painter.drawEllipse(center, full * 0.64, full * 0.64)
        for number in range(12):
            painter.save()
            painter.translate(center)
            painter.rotate(number * 30)
            block = QRectF(-full * 0.075, -full * 0.825, full * 0.15, full * 0.13)
            painter.setPen(QPen(QColor(CYAN), full * 0.012))
            painter.setBrush(tint(0.45))
            painter.drawRoundedRect(block, full * 0.02, full * 0.02)
            painter.restore()

    painter.setPen(Qt.PenStyle.NoPen)
    heart = QRadialGradient(center, full * 0.62)
    heart.setColorAt(0, QColor("#ffffff"))
    heart.setColorAt(0.38, QColor(WHITE))
    heart.setColorAt(0.52, tint(0.85))
    heart.setColorAt(1, tint(0))
    painter.setBrush(QBrush(heart))
    painter.drawEllipse(center, full * 0.62, full * 0.62)


def icon(size):
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    draw(painter, QPointF(size / 2, size / 2), size / 2)
    painter.end()
    return image


def poster(width, height, full, middle=0.5):
    """Реактор на тёмном фоне со свечением."""
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor("#0b1018"))
    painter = QPainter(image)
    center = QPointF(width / 2, height * middle)
    light = QRadialGradient(center, full * 1.45)
    light.setColorAt(0.6, tint(0.5))
    light.setColorAt(1, tint(0))
    painter.fillRect(image.rect(), QBrush(light))
    draw(painter, center, full)
    painter.end()
    return image


def png(image):
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def main():
    app = QGuiApplication(sys.argv)
    pictures = [(size, png(icon(size))) for size in (16, 20, 24, 32, 40, 48, 64, 128, 256)]
    head, body = struct.pack("<HHH", 0, 1, len(pictures)), b""
    for size, data in pictures:
        place = 6 + 16 * len(pictures) + len(body)
        head += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), place)
        body += data
    (DESIGN / "icon.ico").write_bytes(head + body)
    poster(512, 512, 186).save(str(DESIGN / "icon-512.png"))
    poster(328, 628, 120, 0.42).save(str(DESIGN / "installer-side.png"))
    icon(256).save(str(DESIGN / "installer-top.png"))


if __name__ == "__main__":
    main()
