"""Small custom widgets: status lamp, value tile, angle gauge."""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

GREEN = "#2e9d4b"
RED = "#d23c3c"
AMBER = "#e0a020"
BLUE = "#2f6fc4"
GREY = "#9a9a9a"
ORANGE = "#ee7a1a"
STALE_AFTER_S = 1.5


def _pen(color, width: float, cap=Qt.FlatCap) -> QPen:
    pen = QPen(QColor(color), width)
    pen.setCapStyle(cap)
    return pen


class Lamp(QWidget):
    """A coloured circle with a text label beside it."""

    def __init__(self, text: str = "", size: int = 16, parent=None) -> None:
        super().__init__(parent)
        self._color = QColor(GREY)
        self._size = size
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addSpacing(size + 6)
        self.label = QLabel(text)
        lay.addWidget(self.label, 1)
        self.setMinimumHeight(size + 4)

    def set_color(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(self._color.darker(140), 1))
        p.setBrush(self._color)
        y = (self.height() - self._size) / 2
        p.drawEllipse(QRectF(1, y, self._size, self._size))


class ValueTile(QFrame):
    """Big number with a caption and unit. Turns grey when no fresh data."""

    def __init__(self, caption: str, unit: str, fmt: str = "{:+.3f}",
                 color: str = "#555", big: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.StyledPanel)
        self.fmt = fmt
        self.unit = unit
        self.last_update = 0.0
        self.alarm = False
        lay = QVBoxLayout(self)
        lay.setSpacing(0)
        cap = QLabel(caption, alignment=Qt.AlignCenter)
        cap.setStyleSheet(f"color: {color}; font-weight: bold;")
        lay.addWidget(cap)
        self.value = QLabel("—", alignment=Qt.AlignCenter)
        f = QFont()
        f.setPointSize(28 if big else 18)
        f.setBold(True)
        self.value.setFont(f)
        if big:
            cap.setStyleSheet(f"color: {color}; font-weight: bold; font-size: 13pt;")
        lay.addWidget(self.value)
        self.set_stale(True)

    def set_value(self, v: float) -> None:
        self.value.setText(f"{self.fmt.format(v)} {self.unit}")
        self.last_update = time.monotonic()
        self.set_stale(False)

    def check_stale(self) -> None:
        if time.monotonic() - self.last_update > STALE_AFTER_S:
            self.set_stale(True)

    def set_alarm(self, alarm: bool) -> None:
        if alarm != self.alarm:
            self.alarm = alarm
            self.set_stale(False)

    def set_stale(self, stale: bool) -> None:
        if stale:
            self.setStyleSheet("")
            self.value.setStyleSheet(f"color: {GREY};")
        elif self.alarm:
            self.setStyleSheet(f"ValueTile {{ background: #fde3e3; border: 2px solid {RED}; }}")
            self.value.setStyleSheet(f"color: {RED};")
        else:
            self.setStyleSheet("")
            self.value.setStyleSheet("color: #111;")


class AngleGauge(QWidget):
    """Half-circle gauge from min_deg to max_deg with a needle."""

    def __init__(self, min_deg: float = 0, max_deg: float = 180, parent=None) -> None:
        super().__init__(parent)
        self.min_deg, self.max_deg = min_deg, max_deg
        self.angle: float | None = None
        self.stale = True
        self.setMinimumSize(220, 160)

    def set_angle(self, a: float) -> None:
        self.angle = a
        self.stale = False
        self.update()

    def set_stale(self, stale: bool) -> None:
        if stale != self.stale:
            self.stale = stale
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        # Room needed: arc radius + 26 px of tick labels above + 44 px of readout below.
        r = max(20.0, min(w / 2 - 36, h - 76))
        top = (h - (r + 70)) / 2
        cx, cy = w / 2, top + 26 + r
        rect = QRectF(cx - r, cy - r, 2 * r, 2 * r)
        p.setPen(_pen("#ddd", 14))
        p.drawArc(rect, 0, 180 * 16)
        # ticks every 30 degrees of range
        p.setPen(QPen(QColor("#666"), 1))
        f = p.font()
        f.setPointSize(8)
        p.setFont(f)
        span = self.max_deg - self.min_deg
        for i in range(7):
            val = self.min_deg + span * i / 6
            th = math.pi * (1 - i / 6)
            x1, y1 = cx + (r - 10) * math.cos(th), cy - (r - 10) * math.sin(th)
            x2, y2 = cx + (r + 8) * math.cos(th), cy - (r + 8) * math.sin(th)
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
            tx, ty = cx + (r + 18) * math.cos(th), cy - (r + 18) * math.sin(th)
            p.drawText(QRectF(tx - 20, ty - 8, 40, 16), Qt.AlignCenter, f"{val:.0f}")
        if self.angle is None:
            return
        frac = max(0.0, min(1.0, (self.angle - self.min_deg) / span))
        color = QColor(GREY if self.stale else BLUE)
        p.setPen(_pen(color, 14))
        p.drawArc(rect, int(180 * 16 * (1 - frac)), int(180 * 16 * frac))
        th = math.pi * (1 - frac)
        p.setPen(_pen(color.darker(130), 3, Qt.RoundCap))
        p.drawLine(QPointF(cx, cy), QPointF(cx + (r - 20) * math.cos(th), cy - (r - 20) * math.sin(th)))
        p.setBrush(color.darker(130))
        p.drawEllipse(QPointF(cx, cy), 5, 5)
        f.setPointSize(16)
        f.setBold(True)
        p.setFont(f)
        p.setPen(color.darker(130))
        p.drawText(QRectF(0, cy + 10, w, 30), Qt.AlignCenter, f"{self.angle:.1f}°")
