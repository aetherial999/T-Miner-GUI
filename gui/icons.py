"""Векторные иконки, рисуемые QPainter (без внешних файлов)."""

from __future__ import annotations

import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)

from .theme import PURPLE_LIGHT, TEXT

_SCALE = 2


def _render(size: int, draw, color: str, stroke: float = 1.8) -> QIcon:
    pm = QPixmap(size * _SCALE, size * _SCALE)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(_SCALE, _SCALE)
    pen = QPen(QColor(color))
    pen.setWidthF(stroke)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    draw(p, float(size))
    p.end()
    pm.setDevicePixelRatio(_SCALE)
    return QIcon(pm)


@lru_cache(maxsize=256)
def icon(name: str, color: str = TEXT, size: int = 18) -> QIcon:
    drawer = _DRAWERS.get(name)
    if drawer is None:
        drawer = _DRAWERS["gem"]
    return _render(size, drawer, color)


def _gem(p: QPainter, s: float) -> None:
    top = QPointF(s * 0.5, s * 0.12)
    right = QPointF(s * 0.88, s * 0.38)
    bottom = QPointF(s * 0.5, s * 0.9)
    left = QPointF(s * 0.12, s * 0.38)
    p.drawPolygon(QPolygonF([top, right, bottom, left]))
    p.drawLine(QPointF(s * 0.12, s * 0.38), QPointF(s * 0.88, s * 0.38))
    p.drawLine(QPointF(s * 0.5, s * 0.12), QPointF(s * 0.32, s * 0.38))
    p.drawLine(QPointF(s * 0.5, s * 0.12), QPointF(s * 0.68, s * 0.38))
    p.drawLine(QPointF(s * 0.32, s * 0.38), QPointF(s * 0.5, s * 0.9))
    p.drawLine(QPointF(s * 0.68, s * 0.38), QPointF(s * 0.5, s * 0.9))


def _gem_filled(p: QPainter, s: float, color: str) -> None:
    p.setBrush(QColor(color))
    p.setPen(Qt.NoPen)
    p.drawPolygon(
        QPolygonF(
            [
                QPointF(s * 0.5, s * 0.12),
                QPointF(s * 0.88, s * 0.38),
                QPointF(s * 0.5, s * 0.9),
                QPointF(s * 0.12, s * 0.38),
            ]
        )
    )


@lru_cache(maxsize=32)
def points_pixmap(size: int = 14, scale: int = 2) -> QPixmap:
    """Цветная иконка баллов канала в стиле Twitch (гранёный фиолетовый кристалл)."""
    size = max(8, int(size))
    scale = max(1, int(scale))
    pm = QPixmap(size * scale, size * scale)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(scale, scale)
    s = float(size)
    cx = s * 0.5
    top = QPointF(cx, s * 0.07)
    left = QPointF(s * 0.07, s * 0.36)
    right = QPointF(s * 0.93, s * 0.36)
    gl = QPointF(s * 0.34, s * 0.36)
    gr = QPointF(s * 0.66, s * 0.36)
    bottom = QPointF(cx, s * 0.95)

    def facet(points: list[QPointF], color: str) -> None:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF(points))

    facet([top, left, gl], "#F6EDFF")
    facet([top, gl, gr], "#FFFFFF")
    facet([top, gr, right], "#D7BAFF")
    facet([left, gl, bottom], "#BC8CFF")
    facet([gl, gr, bottom], "#9146FF")
    facet([gr, right, bottom], "#6A29D6")

    p.setBrush(Qt.NoBrush)
    p.setPen(
        QPen(
            QColor("#3B147A"),
            max(0.7, s * 0.055),
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
    )
    p.drawPolygon(QPolygonF([top, right, bottom, left]))
    p.setPen(QPen(QColor(255, 255, 255, 110), max(0.5, s * 0.035)))
    p.drawLine(top, gl)
    p.drawLine(top, gr)
    p.end()
    pm.setDevicePixelRatio(scale)
    return pm


def _play(p: QPainter, s: float) -> None:
    color = QColor(p.pen().color())
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawPolygon(
        QPolygonF(
            [
                QPointF(s * 0.35, s * 0.22),
                QPointF(s * 0.8, s * 0.5),
                QPointF(s * 0.35, s * 0.78),
            ]
        )
    )


def _stop(p: QPainter, s: float) -> None:
    color = QColor(p.pen().color())
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawRoundedRect(QRectF(s * 0.28, s * 0.28, s * 0.44, s * 0.44), s * 0.08, s * 0.08)


def _plus(p: QPainter, s: float) -> None:
    p.drawLine(QPointF(s * 0.5, s * 0.2), QPointF(s * 0.5, s * 0.8))
    p.drawLine(QPointF(s * 0.2, s * 0.5), QPointF(s * 0.8, s * 0.5))


def _refresh(p: QPainter, s: float) -> None:
    p.drawArc(QRectF(s * 0.18, s * 0.18, s * 0.64, s * 0.64), 35 * 16, 290 * 16)
    p.drawLine(QPointF(s * 0.74, s * 0.12), QPointF(s * 0.79, s * 0.32))
    p.drawLine(QPointF(s * 0.79, s * 0.32), QPointF(s * 0.58, s * 0.3))


def _settings(p: QPainter, s: float) -> None:
    rows = ((0.3, 0.64), (0.5, 0.38), (0.7, 0.56))
    for y, knob in rows:
        p.drawLine(QPointF(s * 0.18, s * y), QPointF(s * 0.82, s * y))
        p.setBrush(QColor(p.pen().color()))
        p.drawEllipse(QPointF(s * knob, s * y), s * 0.075, s * 0.075)
        p.setBrush(Qt.NoBrush)


def _trash(p: QPainter, s: float) -> None:
    p.drawLine(QPointF(s * 0.2, s * 0.28), QPointF(s * 0.8, s * 0.28))
    p.drawLine(QPointF(s * 0.4, s * 0.18), QPointF(s * 0.6, s * 0.18))
    p.drawRoundedRect(QRectF(s * 0.3, s * 0.34, s * 0.4, s * 0.48), s * 0.05, s * 0.05)
    p.drawLine(QPointF(s * 0.42, s * 0.44), QPointF(s * 0.42, s * 0.72))
    p.drawLine(QPointF(s * 0.58, s * 0.44), QPointF(s * 0.58, s * 0.72))


def _edit(p: QPainter, s: float) -> None:
    path = QPainterPath()
    path.moveTo(s * 0.22, s * 0.78)
    path.lineTo(s * 0.3, s * 0.56)
    path.lineTo(s * 0.66, s * 0.2)
    path.lineTo(s * 0.8, s * 0.34)
    path.lineTo(s * 0.44, s * 0.7)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(s * 0.22, s * 0.78), QPointF(s * 0.3, s * 0.56))


def _copy(p: QPainter, s: float) -> None:
    p.drawRoundedRect(QRectF(s * 0.3, s * 0.3, s * 0.44, s * 0.5), s * 0.06, s * 0.06)
    p.drawLine(QPointF(s * 0.24, s * 0.66), QPointF(s * 0.22, s * 0.2))
    p.drawLine(QPointF(s * 0.22, s * 0.2), QPointF(s * 0.64, s * 0.2))


def _search(p: QPainter, s: float) -> None:
    p.drawEllipse(QRectF(s * 0.18, s * 0.18, s * 0.46, s * 0.46))
    p.drawLine(QPointF(s * 0.6, s * 0.6), QPointF(s * 0.82, s * 0.82))


def _x(p: QPainter, s: float) -> None:
    p.drawLine(QPointF(s * 0.24, s * 0.24), QPointF(s * 0.76, s * 0.76))
    p.drawLine(QPointF(s * 0.76, s * 0.24), QPointF(s * 0.24, s * 0.76))


def _folder(p: QPainter, s: float) -> None:
    path = QPainterPath()
    path.moveTo(s * 0.14, s * 0.3)
    path.lineTo(s * 0.4, s * 0.3)
    path.lineTo(s * 0.48, s * 0.4)
    path.lineTo(s * 0.86, s * 0.4)
    path.lineTo(s * 0.86, s * 0.76)
    path.lineTo(s * 0.14, s * 0.76)
    path.closeSubpath()
    p.drawPath(path)


def _bolt(p: QPainter, s: float) -> None:
    p.setBrush(QColor(p.pen().color()))
    p.setPen(Qt.NoPen)
    p.drawPolygon(
        QPolygonF(
            [
                QPointF(s * 0.56, s * 0.12),
                QPointF(s * 0.28, s * 0.54),
                QPointF(s * 0.48, s * 0.54),
                QPointF(s * 0.42, s * 0.88),
                QPointF(s * 0.72, s * 0.44),
                QPointF(s * 0.52, s * 0.44),
            ]
        )
    )


def _bell(p: QPainter, s: float) -> None:
    p.drawArc(QRectF(s * 0.27, s * 0.18, s * 0.46, s * 0.5), 0, 180 * 16)
    p.drawLine(QPointF(s * 0.27, s * 0.43), QPointF(s * 0.27, s * 0.66))
    p.drawLine(QPointF(s * 0.73, s * 0.43), QPointF(s * 0.73, s * 0.66))
    p.drawLine(QPointF(s * 0.18, s * 0.66), QPointF(s * 0.82, s * 0.66))
    p.drawEllipse(QPointF(s * 0.5, s * 0.79), s * 0.055, s * 0.055)


def _flag(p: QPainter, s: float) -> None:
    p.drawLine(QPointF(s * 0.3, s * 0.16), QPointF(s * 0.3, s * 0.86))
    color = QColor(p.pen().color())
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawPolygon(
        QPolygonF(
            [
                QPointF(s * 0.3, s * 0.2),
                QPointF(s * 0.78, s * 0.32),
                QPointF(s * 0.3, s * 0.5),
            ]
        )
    )


def _chart(p: QPainter, s: float) -> None:
    p.drawLine(QPointF(s * 0.18, s * 0.82), QPointF(s * 0.86, s * 0.82))
    p.drawLine(QPointF(s * 0.3, s * 0.72), QPointF(s * 0.3, s * 0.48))
    p.drawLine(QPointF(s * 0.5, s * 0.72), QPointF(s * 0.5, s * 0.28))
    p.drawLine(QPointF(s * 0.7, s * 0.72), QPointF(s * 0.7, s * 0.42))


def _heart(p: QPainter, s: float) -> None:
    path = QPainterPath()
    path.moveTo(s * 0.5, s * 0.84)
    path.cubicTo(s * 0.14, s * 0.60, s * 0.06, s * 0.44, s * 0.14, s * 0.28)
    path.cubicTo(s * 0.24, s * 0.11, s * 0.43, s * 0.15, s * 0.5, s * 0.32)
    path.cubicTo(s * 0.57, s * 0.15, s * 0.76, s * 0.11, s * 0.86, s * 0.28)
    path.cubicTo(s * 0.94, s * 0.44, s * 0.86, s * 0.60, s * 0.5, s * 0.84)
    path.closeSubpath()
    p.drawPath(path)


def _star(p: QPainter, s: float) -> None:
    cx, cy = s * 0.5, s * 0.52
    outer, inner = s * 0.42, s * 0.18
    points: list[QPointF] = []
    for i in range(10):
        angle = -math.pi / 2 + i * math.pi / 5
        radius = outer if i % 2 == 0 else inner
        points.append(QPointF(cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    p.drawPolygon(QPolygonF(points))


def _drops(p: QPainter, s: float) -> None:
    """Сундук Twitch Drops: крышка, корпус с замком и три луча сверху."""
    color = QColor(p.pen().color())
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawRoundedRect(
        QRectF(s * 0.43, s * 0.05, s * 0.14, s * 0.15), s * 0.03, s * 0.03
    )
    p.drawRoundedRect(
        QRectF(s * 0.21, s * 0.11, s * 0.10, s * 0.09), s * 0.025, s * 0.025
    )
    p.drawRoundedRect(
        QRectF(s * 0.69, s * 0.11, s * 0.10, s * 0.09), s * 0.025, s * 0.025
    )
    p.restore()

    lid = QPainterPath()
    lid.moveTo(s * 0.17, s * 0.55)
    lid.lineTo(s * 0.30, s * 0.34)
    lid.lineTo(s * 0.70, s * 0.34)
    lid.lineTo(s * 0.83, s * 0.55)
    lid.closeSubpath()
    p.drawPath(lid)

    body = QPainterPath()
    body.moveTo(s * 0.17, s * 0.55)
    body.lineTo(s * 0.17, s * 0.82)
    body.quadTo(s * 0.17, s * 0.89, s * 0.24, s * 0.89)
    body.lineTo(s * 0.76, s * 0.89)
    body.quadTo(s * 0.83, s * 0.89, s * 0.83, s * 0.82)
    body.lineTo(s * 0.83, s * 0.55)
    p.drawPath(body)
    p.drawLine(QPointF(s * 0.17, s * 0.55), QPointF(s * 0.83, s * 0.55))

    p.drawLine(QPointF(s * 0.43, s * 0.55), QPointF(s * 0.43, s * 0.69))
    p.drawLine(QPointF(s * 0.57, s * 0.55), QPointF(s * 0.57, s * 0.69))
    p.drawLine(QPointF(s * 0.43, s * 0.69), QPointF(s * 0.57, s * 0.69))


_DRAWERS = {
    "gem": _gem,
    "bell": _bell,
    "play": _play,
    "stop": _stop,
    "plus": _plus,
    "refresh": _refresh,
    "settings": _settings,
    "trash": _trash,
    "edit": _edit,
    "copy": _copy,
    "search": _search,
    "x": _x,
    "folder": _folder,
    "bolt": _bolt,
    "flag": _flag,
    "chart": _chart,
    "heart": _heart,
    "star": _star,
    "drops": _drops,
}


def _draw_logo(p: QPainter, s: float) -> None:
    """Иконка приложения: тёмная плитка, буква T в виде облачка чата и искра."""
    radius = s * 0.235
    tile = QRectF(0.0, 0.0, s, s)
    base = QLinearGradient(0.0, 0.0, s, s)
    base.setColorAt(0.0, QColor("#24154D"))
    base.setColorAt(0.52, QColor("#140D2C"))
    base.setColorAt(1.0, QColor("#090614"))
    p.save()
    clip = QPainterPath()
    clip.addRoundedRect(tile, radius, radius)
    p.setClipPath(clip)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(base))
    p.drawRect(tile)

    glow = QRadialGradient(QPointF(s * 0.22, s * 0.16), s * 0.72)
    glow.setColorAt(0.0, QColor(255, 79, 216, 95))
    glow.setColorAt(0.5, QColor(139, 92, 246, 35))
    glow.setColorAt(1.0, QColor(139, 92, 246, 0))
    p.setBrush(QBrush(glow))
    p.drawRect(tile)

    glow2 = QRadialGradient(QPointF(s * 0.88, s * 0.88), s * 0.62)
    glow2.setColorAt(0.0, QColor(56, 232, 255, 95))
    glow2.setColorAt(1.0, QColor(56, 232, 255, 0))
    p.setBrush(QBrush(glow2))
    p.drawRect(tile)
    p.restore()

    rim = QLinearGradient(0.0, 0.0, 0.0, s)
    rim.setColorAt(0.0, QColor(255, 255, 255, 110))
    rim.setColorAt(0.45, QColor(255, 255, 255, 22))
    rim.setColorAt(1.0, QColor(10, 5, 30, 120))
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QBrush(rim), max(0.8, s * 0.018)))
    inset = s * 0.009
    p.drawRoundedRect(tile.adjusted(inset, inset, -inset, -inset), radius - inset, radius - inset)

    # Перекладина-T в виде облачка чата с хвостиком.
    bubble = QPainterPath()
    bx, by, bw, bh, br = s * 0.17, s * 0.18, s * 0.66, s * 0.27, s * 0.105
    bubble.addRoundedRect(QRectF(bx, by, bw, bh), br, br)
    tail = QPolygonF(
        [
            QPointF(s * 0.285, by + bh - s * 0.015),
            QPointF(s * 0.195, by + bh + s * 0.145),
            QPointF(s * 0.415, by + bh - s * 0.015),
        ]
    )
    bubble.addPolygon(tail)
    bubble = bubble.simplified()
    grad = QLinearGradient(bx, 0.0, bx + bw, 0.0)
    grad.setColorAt(0.0, QColor("#FF4FD8"))
    grad.setColorAt(0.48, QColor("#9B5CFF"))
    grad.setColorAt(1.0, QColor("#38E8FF"))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(grad))
    p.drawPath(bubble)

    # Мягкий блик сверху на облачке.
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 120), max(0.6, s * 0.016), Qt.SolidLine, Qt.RoundCap))
    p.drawLine(
        QPointF(bx + br * 0.85, by + s * 0.032),
        QPointF(bx + bw - br * 0.85, by + s * 0.032),
    )

    # Ножка T с гранёным остриём внизу.
    stem = QPainterPath()
    sx0, sx1 = s * 0.432, s * 0.568
    stem.moveTo(sx0, s * 0.36)
    stem.lineTo(sx1, s * 0.36)
    stem.lineTo(sx1, s * 0.705)
    stem.lineTo(s * 0.5, s * 0.845)
    stem.lineTo(sx0, s * 0.705)
    stem.closeSubpath()
    stem_grad = QLinearGradient(0.0, s * 0.36, 0.0, s * 0.845)
    stem_grad.setColorAt(0.0, QColor("#FFFFFF"))
    stem_grad.setColorAt(0.55, QColor("#F0EAFF"))
    stem_grad.setColorAt(1.0, QColor("#C7B6FF"))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(stem_grad))
    p.drawPath(stem)

    # Тонкая грань на ножке.
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 150), max(0.5, s * 0.012), Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(s * 0.5, s * 0.43), QPointF(s * 0.5, s * 0.79))

    # Маленькая искра сверху справа.
    sx, sy, sr = s * 0.805, s * 0.175, s * 0.06
    spark = QPolygonF(
        [
            QPointF(sx, sy - sr),
            QPointF(sx + sr * 0.24, sy - sr * 0.24),
            QPointF(sx + sr, sy),
            QPointF(sx + sr * 0.24, sy + sr * 0.24),
            QPointF(sx, sy + sr),
            QPointF(sx - sr * 0.24, sy + sr * 0.24),
            QPointF(sx - sr, sy),
            QPointF(sx - sr * 0.24, sy - sr * 0.24),
        ]
    )
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 235))
    p.drawPolygon(spark)


def logo_pixmap(size: int = 40) -> QPixmap:
    """Логотип для шапки приложения."""
    scale = 2
    pm = QPixmap(size * scale, size * scale)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(scale, scale)
    _draw_logo(p, float(size))
    p.end()
    pm.setDevicePixelRatio(scale)
    return pm


@lru_cache(maxsize=1)
def app_icon() -> QIcon:
    result = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(size * 2, size * 2)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.scale(2, 2)
        _draw_logo(p, float(size))
        p.end()
        pm.setDevicePixelRatio(2)
        result.addPixmap(pm)
    return result
