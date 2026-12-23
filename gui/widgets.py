"""Переиспользуемые виджеты интерфейса."""

from __future__ import annotations

import html
import time
from collections import deque
from datetime import datetime
from functools import lru_cache
from typing import Any, Iterable

from PySide6.QtCore import (
    QAbstractTableModel,
    QEasingCurve,
    QModelIndex,
    QPointF,
    QRectF,
    QSize,
    QSortFilterProxyModel,
    Qt,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QIcon,
    QPainter,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QSizePolicy,
)

from miner.models import (
    ACTIVE_ACTIONS,
    ACTION_DESCRIPTIONS,
    ACTION_TITLES,
)

from .avatars import avatar_pixmap, avatar_store
from .i18n import tr, tr_log
from .icons import icon, logo_pixmap, points_pixmap
from .theme import (
    AMBER,
    BLUE,
    BORDER,
    CARD,
    DIM,
    GREEN,
    LEVEL_COLORS,
    MUTED,
    PURPLE,
    PURPLE_LIGHT,
    RED,
    TAG_COLORS,
    TEXT,
)


def make_button(
    text: str = "",
    *,
    icon_name: str | None = None,
    variant: str | None = None,
    tooltip: str | None = None,
    icon_color: str | None = None,
) -> QPushButton:
    button = QPushButton(text)
    if icon_name:
        color = icon_color or ("#FFFFFF" if variant == "primary" else MUTED)
        button.setIcon(icon(icon_name, color))
        button.setIconSize(QSize(16, 16))
    if variant:
        button.setProperty("variant", variant)
    if tooltip:
        button.setToolTip(tooltip)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setMinimumHeight(34)
    return button


def icon_button(icon_name: str, tooltip: str, *, color: str = MUTED) -> QPushButton:
    button = QPushButton()
    button.setObjectName("IconButton")
    button.setIcon(icon(icon_name, color))
    button.setIconSize(QSize(18, 18))
    button.setFixedSize(34, 34)
    button.setToolTip(tooltip)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


def _rgba(color: str, alpha: float) -> str:
    c = QColor(color)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha:.2f})"


def _qc(color: str, alpha: int) -> QColor:
    c = QColor(color)
    c.setAlpha(max(0, min(255, int(alpha))))
    return c


ACTION_VISUALS: dict[str, dict[str, str]] = {
    "claim": {"icon": "bolt", "accent": AMBER},
    "watch": {"icon": "play", "accent": GREEN},
    "predictions": {"icon": "chart", "accent": BLUE},
    "raids": {"icon": "flag", "accent": "#FF8A65"},
    "drops": {"icon": "drops", "accent": PURPLE_LIGHT},
}


@lru_cache(maxsize=64)
def _action_pixmap(name: str, color: str, size: int = 14) -> QPixmap:
    return icon(name, color, size).pixmap(size, size)


def _icon_badge(icon_name: str, accent: str, size: int = 34, icon_size: int = 18) -> QLabel:
    badge = QLabel()
    badge.setFixedSize(size, size)
    badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
    badge.setPixmap(icon(icon_name, accent).pixmap(icon_size, icon_size))
    badge.setStyleSheet(
        f"background: {_rgba(accent, 0.14)};"
        f"border: 1px solid {_rgba(accent, 0.30)};"
        f"border-radius: {max(8, size // 3)}px;"
    )
    return badge


class ToggleSwitch(QAbstractButton):
    """Современный переключатель вкл/выкл с плавной анимацией."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(46, 26)
        self._offset = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)
        self.toggled.connect(self._animate)

    def _on_anim(self, value: object) -> None:
        self._offset = float(value)  # type: ignore[arg-type]
        self.update()

    def _animate(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(float(self._offset))
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def setChecked(self, checked: bool) -> None:  # noqa: N802
        super().setChecked(bool(checked))
        if hasattr(self, "_anim"):
            self._anim.stop()
            self._offset = 1.0 if checked else 0.0
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        t = self._offset
        if self.isEnabled():
            off_color, on_color = QColor("#2A2A3A"), QColor(PURPLE)
        else:
            off_color, on_color = QColor("#20202B"), QColor("#4C3A70")
        track = QColor(
            int(off_color.red() + (on_color.red() - off_color.red()) * t),
            int(off_color.green() + (on_color.green() - off_color.green()) * t),
            int(off_color.blue() + (on_color.blue() - off_color.blue()) * t),
        )
        painter.setPen(QPen(_qc(PURPLE_LIGHT, int(28 + 95 * t)), 1))
        painter.setBrush(track)
        painter.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), (h - 2) / 2, (h - 2) / 2)
        d = h - 8
        x = 4 + t * (w - 8 - d)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#FFFFFF") if self.isEnabled() else QColor("#8C8CA0"))
        painter.drawEllipse(QRectF(x, 4, d, d))
        painter.end()


class ToggleCard(QFrame):
    """Карточка с иконкой, описанием и переключателем."""

    def __init__(
        self,
        title: str,
        description: str,
        *,
        icon_name: str,
        accent: str,
        checked: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 11, 14, 11)
        layout.setSpacing(12)
        layout.addWidget(_icon_badge(icon_name, accent))
        text = QVBoxLayout()
        text.setSpacing(1)
        title_label = QLabel(title)
        title_label.setStyleSheet("font-weight: 600; font-size: 10.5pt;")
        desc_label = QLabel(description)
        desc_label.setObjectName("Dim")
        desc_label.setWordWrap(True)
        desc_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        text.addWidget(title_label)
        text.addWidget(desc_label)
        layout.addLayout(text, 1)
        self.toggle = ToggleSwitch()
        self.toggle.setChecked(checked)
        layout.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignVCenter)

    def isChecked(self) -> bool:  # noqa: N802
        return self.toggle.isChecked()

    def setChecked(self, checked: bool) -> None:  # noqa: N802
        self.toggle.setChecked(checked)


class ActionEditor(QWidget):
    """Единый выбор действия для всех строк: «как выше» / «вкл» / «выкл».

    Три сегмента-кнопки одинаковы во всех строках, поэтому список выглядит
    единообразно независимо от того, какое действие переопределено.
    """

    def __init__(
        self,
        values: dict[str, bool | None] | None = None,
        *,
        inherit_label: str = "Как у аккаунта",
        inherit_values: dict[str, bool] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        values = values or {}
        inherit_values = inherit_values or {}
        self._inherit_label = inherit_label
        self._inherit_values = dict(inherit_values)
        self._buttons: dict[str, dict[str, QPushButton]] = {}
        self._state_labels: dict[str, QLabel] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        for action in ACTIVE_ACTIONS:
            visual = ACTION_VISUALS[action]
            card = QFrame()
            card.setObjectName("Card")
            row = QHBoxLayout(card)
            row.setContentsMargins(14, 10, 12, 10)
            row.setSpacing(12)
            row.addWidget(_icon_badge(visual["icon"], visual["accent"]))
            text = QVBoxLayout()
            text.setSpacing(1)
            title = QLabel(ACTION_TITLES[action])
            title.setStyleSheet("font-weight: 600; font-size: 10.5pt;")
            desc = QLabel(ACTION_DESCRIPTIONS[action])
            desc.setObjectName("Dim")
            desc.setWordWrap(True)
            desc.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            text.addWidget(title)
            text.addWidget(desc)
            row.addLayout(text, 1)

            inherited = inherit_values.get(action)
            inherit_tip = "Наследовать настройку более высокого уровня"
            if inherited is not None:
                inherit_tip += f" (сейчас: {'включено' if inherited else 'выключено'})"

            segment_wrap = QWidget()
            segment_wrap.setFixedWidth(226)
            segment_col = QVBoxLayout(segment_wrap)
            segment_col.setContentsMargins(0, 0, 0, 0)
            segment_col.setSpacing(4)
            segment = QHBoxLayout()
            segment.setContentsMargins(0, 0, 0, 0)
            segment.setSpacing(4)

            buttons: dict[str, QPushButton] = {}
            for key, text_label, tip, width in (
                ("inherit", inherit_label, inherit_tip, None),
                ("on", "Вкл", "Принудительно включить действие на этом уровне", 50),
                ("off", "Выкл", "Принудительно выключить действие на этом уровне", 50),
            ):
                button = make_button(text_label, variant="segment", tooltip=tip)
                button.setProperty("segment", key)
                button.setCheckable(True)
                button.setAutoExclusive(True)
                button.setMinimumHeight(32)
                if width is not None:
                    button.setFixedWidth(width)
                button.clicked.connect(
                    lambda _checked=False, name=action: self._refresh_state(name)
                )
                buttons[key] = button
                segment.addWidget(button)
            segment_col.addLayout(segment)

            state_label = QLabel("")
            state_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            state_label.setStyleSheet(f"color: {DIM}; font-size: 8pt;")
            segment_col.addWidget(state_label)
            self._buttons[action] = buttons
            self._state_labels[action] = state_label
            row.addWidget(segment_wrap, 0, Qt.AlignmentFlag.AlignVCenter)
            layout.addWidget(card)

        for action in ACTIVE_ACTIONS:
            self.set_value(action, values.get(action))

    # --- состояние ----------------------------------------------------------

    def value(self, action: str) -> bool | None:
        buttons = self._buttons[action]
        if buttons["inherit"].isChecked():
            return None
        return bool(buttons["on"].isChecked())

    def set_value(self, action: str, value: bool | None) -> None:
        buttons = self._buttons[action]
        key = "inherit" if value is None else ("on" if value else "off")
        buttons[key].setChecked(True)
        self._refresh_state(action)

    def values(self) -> dict[str, bool | None]:
        return {action: self.value(action) for action in ACTIVE_ACTIONS}

    def button(self, action: str, state: str) -> QPushButton:
        """Кнопка сегмента: state — «inherit», «on» или «off»."""
        return self._buttons[action][state]

    def _refresh_state(self, action: str) -> None:
        value = self.value(action)
        label = self._state_labels[action]
        if value is None:
            inherited = self._inherit_values.get(action)
            if inherited is None:
                text = self._inherit_label.lower()
            else:
                text = (
                    f"{'включено' if inherited else 'выключено'} · "
                    f"{self._inherit_label.lower()}"
                )
            label.setText(text)
            label.setStyleSheet(f"color: {DIM}; font-size: 8pt;")
        elif value:
            label.setText("принудительно включено")
            label.setStyleSheet(f"color: {GREEN}; font-size: 8pt;")
        else:
            label.setText("принудительно выключено")
            label.setStyleSheet(f"color: {RED}; font-size: 8pt;")


class StatCard(QFrame):
    def __init__(
        self,
        title: str,
        value: str = "—",
        hint: str = "",
        *,
        accent: str = TEXT,
        icon_name: str | None = None,
    ) -> None:
        super().__init__()
        self.setObjectName("Card")
        self.setMinimumHeight(96)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        self._icon = QLabel()
        self._icon.setFixedSize(38, 38)
        self._icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if icon_name:
            self._icon.setPixmap(icon(icon_name, accent).pixmap(18, 18))
        self._icon.setStyleSheet(
            f"background: {_rgba(accent, 0.13)};"
            f"border: 1px solid {_rgba(accent, 0.28)};"
            "border-radius: 11px;"
        )
        layout.addWidget(self._icon, 0, Qt.AlignmentFlag.AlignTop)

        text = QVBoxLayout()
        text.setSpacing(0)
        title_label = QLabel(title.upper())
        title_label.setObjectName("CardTitle")
        text.addWidget(title_label)
        self._value = QLabel(value)
        self._value.setObjectName("CardValue")
        self._value.setStyleSheet(f"color: {accent};")
        text.addWidget(self._value)
        self._hint = QLabel(hint)
        self._hint.setObjectName("CardHint")
        text.addWidget(self._hint)
        layout.addLayout(text, 1)

    def set_value(self, value: str, hint: str | None = None) -> None:
        self._value.setText(value)
        if hint is not None:
            self._hint.setText(hint)


class ComboBox(QComboBox):
    """QComboBox с аккуратным шевроном в тёмной теме."""

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(MUTED), 1.6))
        x = self.width() - 15
        y = self.height() / 2 - 1
        painter.drawLine(x - 3, y - 2, x, y + 1)
        painter.drawLine(x, y + 1, x + 3, y - 2)
        painter.end()


class SpinBox(QSpinBox):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)


class DoubleSpinBox(QDoubleSpinBox):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)


class CheckBox(QCheckBox):
    """Чекбокс с явной галочкой (QSS рисует только заливку индикатора)."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if not self.isChecked():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor("#FFFFFF"), 2.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        top = (self.height() - 20) / 2
        painter.drawLine(QPointF(5.0, top + 10.0), QPointF(9.0, top + 14.0))
        painter.drawLine(QPointF(9.0, top + 14.0), QPointF(15.0, top + 6.5))
        painter.end()


class StatusPill(QLabel):
    def __init__(self) -> None:
        super().__init__("● Остановлен")
        self.setObjectName("Badge")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedHeight(36)
        self.setMinimumWidth(132)
        self.set_status("idle")

    def set_status(self, state: str, text: str | None = None) -> None:
        mapping = {
            "idle": ("● Остановлен", "Badge"),
            "starting": ("● Запускается…", "BadgeWarn"),
            "running": ("● Работает", "BadgeLive"),
            "stopping": ("● Останавливается…", "BadgeWarn"),
            "error": ("● Ошибка", "BadgeError"),
        }
        label, object_name = mapping.get(state, (text or state, "Badge"))
        self.setText(text or label)
        self.setObjectName(object_name)
        self.style().unpolish(self)
        self.style().polish(self)


class StatusLed(QWidget):
    """Светящийся индикатор состояния аккаунта."""

    _STATES: dict[str, tuple[str, bool, str]] = {
        "active": (GREEN, True, "Аккаунт активен"),
        "warning": (AMBER, True, "Запуск или смена сессии"),
        "error": (AMBER, True, "Ошибка аккаунта — подробности в журнале"),
        "idle": ("#55556A", False, "Аккаунт включён, но майнер не запущен"),
        "disabled": ("#4B4B5D", False, "Аккаунт выключен"),
    }

    def __init__(self, parent: QWidget | None = None, size: int = 17) -> None:
        super().__init__(parent)
        self.indicator = "idle"
        self._color = QColor("#55556A")
        self._glow = False
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.set_state("idle")

    def set_state(self, state: str) -> None:
        self.indicator = state if state in self._STATES else "idle"
        color, glow, tip = self._STATES[self.indicator]
        self._color = QColor(color)
        self._glow = glow
        self.setToolTip(tip)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        if self._glow:
            halo = QRadialGradient(cx, cy, self.width() / 2.0)
            c0 = QColor(self._color)
            c0.setAlpha(200)
            c1 = QColor(self._color)
            c1.setAlpha(70)
            c2 = QColor(self._color)
            c2.setAlpha(0)
            halo.setColorAt(0.0, c0)
            halo.setColorAt(0.5, c1)
            halo.setColorAt(1.0, c2)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(halo)
            painter.drawEllipse(QRectF(0, 0, self.width(), self.height()))
        radius = max(3.2, self.width() * 0.24)
        painter.setPen(QPen(QColor(18, 18, 28, 230), 2.0))
        painter.setBrush(self._color)
        painter.drawEllipse(QPointF(cx, cy), radius, radius)
        if self._glow:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 135))
            painter.drawEllipse(
                QPointF(cx - radius * 0.28, cy - radius * 0.3),
                radius * 0.34,
                radius * 0.34,
            )
        painter.end()


class LanguageSwitch(QFrame):
    """Компактный переключатель языка интерфейса RU | EN."""

    languageChanged = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("LanguageSwitch")
        self.setProperty("tms_no_translate", True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(2)
        self._buttons: dict[str, QPushButton] = {}
        for code, label in (("ru", "RU"), ("en", "EN")):
            button = QPushButton(label)
            button.setProperty("variant", "segment")
            button.setProperty("segment", code)
            button.setProperty("tms_no_translate", True)
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setFixedSize(34, 26)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(
                lambda checked=False, value=code: checked
                and self.languageChanged.emit(value)
            )
            self._buttons[code] = button
            layout.addWidget(button)

    def set_language(self, language: str) -> None:
        button = self._buttons.get(language, self._buttons["ru"])
        button.setChecked(True)


class ElidedLabel(QLabel):
    """QLabel, который сам обрезает длинный текст многоточием и хранит полный в подсказке."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full_text = ""
        self.setProperty("tms_no_translate", True)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)
        self.set_full_text(text)

    def set_full_text(self, text: str) -> None:
        self._full_text = text or ""
        self.setToolTip(self._full_text)
        self._apply_elide()

    def full_text(self) -> str:
        return self._full_text

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply_elide()

    def _apply_elide(self) -> None:
        metrics = self.fontMetrics()
        width = max(8, self.width())
        super().setText(
            metrics.elidedText(self._full_text, Qt.TextElideMode.ElideRight, width)
        )


class PointsBadge(QWidget):
    """Компактный бейдж баланса: цветной кристалл как в Twitch + число."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._icon = QLabel()
        self._icon.setPixmap(points_pixmap(14))
        self._icon.setFixedSize(14, 14)
        self._icon.setStyleSheet("background: transparent; border: none;")
        layout.addWidget(self._icon)
        self._text = QLabel("")
        self._text.setStyleSheet(f"color: {MUTED}; font-size: 8.5pt;")
        self._text.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._text)
        self.setToolTip("Баллы канала")
        self._icon.hide()

    def set_points(self, text: str) -> None:
        clean = (text or "").strip()
        for prefix in ("◆", "✦", "💎"):
            if clean.startswith(prefix):
                clean = clean[len(prefix) :].strip()
        self._text.setText(clean)
        self._icon.setVisible(bool(clean))
        self.setVisible(bool(clean))


class AccountRow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._show_avatar = True
        self._avatar_url = ""
        self._avatar_initial = "?"
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 8, 8)
        layout.setSpacing(9)

        self._avatar_wrap = QWidget()
        self._avatar_wrap.setFixedSize(38, 38)
        self._avatar = QLabel(self._avatar_wrap)
        self._avatar.setGeometry(0, 0, 38, 38)
        self._avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._avatar.setStyleSheet("background: transparent; border: none;")
        self._led = StatusLed(self._avatar_wrap)
        self._led.move(21, 21)
        self._led.raise_()
        layout.addWidget(self._avatar_wrap)
        avatar_store().loaded.connect(self._on_avatar_loaded)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(1)
        self._name = ElidedLabel("Аккаунт")
        self._name.setStyleSheet("font-weight: 600; font-size: 10pt;")
        self._sub = QLabel("нет данных")
        self._sub.setObjectName("Dim")
        self._sub.setStyleSheet(f"color: {MUTED}; font-size: 8.5pt;")
        self._sub.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._sub.setMinimumWidth(0)
        text_layout.addWidget(self._name)
        text_layout.addWidget(self._sub)
        layout.addLayout(text_layout, 1)

        right_wrap = QWidget()
        right_wrap.setFixedWidth(92)
        right = QVBoxLayout(right_wrap)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(1)
        self._points = PointsBadge()
        right.addWidget(self._points, 0, Qt.AlignmentFlag.AlignRight)
        self._dot = QLabel("")
        self._dot.setFixedWidth(92)
        self._dot.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._dot.setStyleSheet(f"color: {GREEN}; font-size: 8pt; font-weight: 600;")
        right.addWidget(self._dot, 0, Qt.AlignmentFlag.AlignRight)
        layout.addWidget(right_wrap)

    def update_view(
        self,
        name: str,
        subtitle: str,
        state: str,
        points: str,
        active_channels: list[str] | None = None,
        indicator: str | None = None,
        *,
        avatar_url: str = "",
        show_avatar: bool = True,
    ) -> None:
        self._name.set_full_text(name)
        self._sub.setText(subtitle)
        self._sub.setToolTip(subtitle)
        self._points.set_points(points)
        initial = next((ch for ch in name.strip() if ch.isalnum()), "?")
        self._avatar_initial = initial.upper()
        self._show_avatar = bool(show_avatar)
        self._avatar_url = avatar_url.strip() if self._show_avatar else ""
        self._apply_avatar()
        if indicator is None:
            if state in ("running", "online"):
                indicator = "active"
            elif state in ("starting", "stopping", "device_rotated"):
                indicator = "warning"
            elif state in ("auth_error", "error"):
                indicator = "error"
            else:
                indicator = "idle"
        self._led.set_state(indicator)
        active = active_channels or []
        if active:
            prefix = "▶ "
            suffix = f" +{len(active) - 1}" if len(active) > 1 else ""
            metrics = self._dot.fontMetrics()
            limit = max(
                24,
                88
                - metrics.horizontalAdvance(prefix)
                - metrics.horizontalAdvance(suffix),
            )
            shown = metrics.elidedText(active[0], Qt.TextElideMode.ElideRight, limit)
            self._dot.setText(prefix + shown + suffix)
            self._dot.setToolTip("Сейчас смотрю: " + ", ".join(f"@{login}" for login in active))
        else:
            self._dot.setText("")
            self._dot.setToolTip("")

    def _apply_avatar(self) -> None:
        if self._show_avatar:
            self._avatar_wrap.setFixedWidth(38)
            self._avatar.show()
            self._led.move(21, 21)
            self._avatar.setPixmap(
                avatar_pixmap(
                    self._avatar_url,
                    self._avatar_initial,
                    38,
                    rounded=True,
                    radius=12,
                )
            )
        else:
            self._avatar_wrap.setFixedWidth(18)
            self._avatar.hide()
            self._led.move(0, 10)

    def _on_avatar_loaded(self, url: str) -> None:
        if self._show_avatar and url and url == self._avatar_url:
            self._avatar.setPixmap(
                avatar_pixmap(
                    self._avatar_url,
                    self._avatar_initial,
                    38,
                    rounded=True,
                    radius=12,
                )
            )

    def sizeHint(self) -> QSize:
        return QSize(228, 66)


class ChannelTableModel(QAbstractTableModel):
    NAME_ROLE = int(Qt.ItemDataRole.UserRole) + 101
    LOGIN_ROLE = int(Qt.ItemDataRole.UserRole) + 102
    GAME_ROLE = int(Qt.ItemDataRole.UserRole) + 103
    ROW_ROLE = int(Qt.ItemDataRole.UserRole) + 104

    COLUMNS = (
        ("channel", "КАНАЛ", 250),
        ("priority", "ПРИОРИТЕТ", 92),
        ("status", "СТАТУС", 128),
        ("balance", "БАЛЛЫ", 100),
        ("watch", "ПРОСМОТР", 112),
        ("actions", "ДЕЙСТВИЯ", 132),
    )

    def __init__(self) -> None:
        super().__init__()
        self._rows: list[dict[str, Any]] = []

    # --- Qt API ------------------------------------------------------------

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation != Qt.Orientation.Horizontal or not (0 <= section < len(self.COLUMNS)):
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return tr(self.COLUMNS[section][1])
        if role == Qt.ItemDataRole.TextAlignmentRole:
            column = self.COLUMNS[section][0]
            if column == "balance":
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if column in ("priority", "status", "watch", "actions"):
                return int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        column = self.COLUMNS[index.column()][0]

        if role == Qt.ItemDataRole.DisplayRole:
            return self._display(row, column)
        if role == Qt.ItemDataRole.ForegroundRole:
            color = self._foreground(row, column)
            return QColor(color) if color else None
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if column == "balance":
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if column in ("priority", "status", "watch", "actions"):
                return int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.FontRole:
            if column == "channel":
                font = QFont()
                font.setBold(True)
                return font
            if column == "balance":
                font = QFont()
                font.setWeight(QFont.Weight.DemiBold)
                return font
            return None
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._tooltip(row)
        if role == self.NAME_ROLE:
            return row.get("display_name") or row.get("login") or ""
        if role == self.LOGIN_ROLE:
            return row.get("login") or ""
        if role == self.GAME_ROLE:
            return row.get("game") or ""
        if role == self.ROW_ROLE:
            return row
        if role == Qt.ItemDataRole.UserRole:
            return self._sort_value(row, column)
        if role == Qt.ItemDataRole.SizeHintRole:
            return QSize(100, 48)
        return None

    # --- данные ------------------------------------------------------------

    def set_rows(self, rows: Iterable[dict[str, Any]]) -> None:
        self.beginResetModel()
        self._rows = [dict(row) for row in rows]
        self.endResetModel()

    def update_row(self, row: dict[str, Any]) -> bool:
        key = (row.get("account_id"), row.get("login"))
        for i, existing in enumerate(self._rows):
            if (existing.get("account_id"), existing.get("login")) == key:
                merged = dict(existing)
                merged.update(row)
                if not merged.get("avatar_url"):
                    merged["avatar_url"] = existing.get("avatar_url") or ""
                if "show_avatars" not in row:
                    merged["show_avatars"] = existing.get("show_avatars", True)
                self._rows[i] = merged
                top = self.index(i, 0)
                bottom = self.index(i, len(self.COLUMNS) - 1)
                self.dataChanged.emit(top, bottom)
                return True
        return False

    def remove_row(self, account_id: str, login: str) -> None:
        for i, existing in enumerate(self._rows):
            if existing.get("account_id") == account_id and existing.get("login") == login:
                self.beginRemoveRows(QModelIndex(), i, i)
                del self._rows[i]
                self.endRemoveRows()
                return

    def row_at(self, index: QModelIndex) -> dict[str, Any] | None:
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        return self._rows[index.row()]

    def rows(self) -> list[dict[str, Any]]:
        return list(self._rows)

    # --- отображение -------------------------------------------------------

    def _display(self, row: dict[str, Any], column: str) -> str:
        if column == "channel":
            return row.get("display_name") or row.get("login") or ""
        if column == "priority":
            priority = int(row.get("priority") or 0)
            return f"{priority} ★" if priority else "—"
        if column == "status":
            if not row.get("enabled", True):
                return tr("Выключен")
            if row.get("not_found"):
                return tr("Не найден")
            if row.get("last_error") and not row.get("live"):
                return tr("Ошибка")
            if row.get("live"):
                viewers = row.get("viewers")
                if isinstance(viewers, int):
                    return f"{tr('В эфире')} · {_format_viewers(viewers)}"
                return tr("В эфире")
            return tr("Офлайн")
        if column == "balance":
            balance = row.get("balance")
            return f"{balance:,}".replace(",", " ") if isinstance(balance, int) else "—"
        if column == "watch":
            if row.get("watching"):
                return tr("▶ идёт")
            minutes = int(row.get("watch_minutes") or 0)
            if minutes:
                return f"{minutes} {tr('мин')}"
            return "—"
        if column == "actions":
            return ", ".join(
                tr(ACTION_TITLES[action])
                for action in ACTIVE_ACTIONS
                if row.get(f"{action}_enabled", True)
            )
        return ""

    def _foreground(self, row: dict[str, Any], column: str) -> str | None:
        if column == "priority":
            priority = int(row.get("priority") or 0)
            return PURPLE_LIGHT if priority else DIM
        if column == "status":
            if not row.get("enabled", True):
                return DIM
            if row.get("not_found") or (row.get("last_error") and not row.get("live")):
                return RED
            return GREEN if row.get("live") else MUTED
        if column == "balance":
            return TEXT
        if column == "watch":
            return GREEN if row.get("watching") else DIM
        if column == "actions":
            return TEXT
        return TEXT

    def _sort_value(self, row: dict[str, Any], column: str):
        if column == "channel":
            return (row.get("display_name") or row.get("login") or "").lower()
        if column == "priority":
            return -int(row.get("priority") or 0)
        if column == "status":
            if not row.get("enabled", True):
                return 9
            if row.get("not_found"):
                return 8
            if row.get("live"):
                return 0
            if row.get("last_error"):
                return 7
            return 5
        if column == "balance":
            value = row.get("balance")
            return value if isinstance(value, int) else -1
        if column == "watch":
            if row.get("watching"):
                return 0
            minutes = int(row.get("watch_minutes") or 0)
            return -minutes
        if column == "actions":
            return -sum(
                1
                for action in ACTIVE_ACTIONS
                if row.get(f"{action}_enabled", True)
            )
        return ""

    def _retry_seconds(self, row: dict[str, Any]) -> float:
        next_at = row.get("claim_next_at")
        if isinstance(next_at, (int, float)) and next_at > 0:
            return max(0.0, float(next_at) - time.time())
        return max(0.0, float(row.get("claim_retry_in") or 0.0))

    def _tooltip(self, row: dict[str, Any]) -> str:
        priority = int(row.get("priority") or 0)
        lines = [
            f"{row.get('display_name') or row.get('login')} (@{row.get('login')})",
            f"{tr('Статус')}: {tr('в эфире') if row.get('live') else tr('офлайн')}",
            f"{tr('Приоритет')}: {priority if priority else tr('обычный')}"
            + (f" {tr('из 5 — смотрим в первую очередь')}" if priority else ""),
        ]
        if row.get("live") and row.get("game"):
            lines.append(f"{tr('Категория')}: {row['game']}")
        if row.get("live") and row.get("viewers") is not None:
            lines.append(f"{tr('Зрителей')}: {row['viewers']}")
        if row.get("balance") is not None:
            lines.append(f"{tr('Баланс')}: {row['balance']}")
        if row.get("claim_available"):
            retry = int(self._retry_seconds(row))
            line = tr("Бонус: доступен")
            if retry > 1:
                line += f", {tr('повтор через')} {retry} {tr('с')}"
            lines.append(line)
        if row.get("claim_failures"):
            lines.append(
                f"{tr('Неудачных попыток бонуса подряд')}: {row['claim_failures']}"
            )
        if row.get("watch_minutes"):
            lines.append(f"{tr('Просмотр')}: {row['watch_minutes']} {tr('мин')}")
        action_text = ", ".join(
            f"{tr(ACTION_TITLES[action])}: "
            f"{tr('вкл') if bool(row.get(f'{action}_enabled', True)) else tr('выкл')}"
            for action in ACTIVE_ACTIONS
        )
        lines.append(f"{tr('Действия')}: {action_text}")
        if row.get("claim_error"):
            lines.append(f"{tr('Ошибка бонуса')}: {row['claim_error']}")
        if row.get("followed") is not None:
            answer = tr("да") if row.get("followed") else tr("нет")
            lines.append(f"{tr('Отслеживается')}: {answer}")
        if row.get("subscribed") is not None:
            answer = tr("да") if row.get("subscribed") else tr("нет")
            lines.append(f"{tr('Подписан')}: {answer}")
        if row.get("drops_available") is not None:
            drops = tr("доступны") if row.get("drops_available") else tr("нет")
            if row.get("drops_available") and not bool(row.get("drops_enabled", True)):
                drops += f" {tr('(действие «Дропсы» выключено)')}"
            lines.append(f"{tr('Twitch Drops')}: {drops}")
        if row.get("last_error"):
            lines.append(f"{tr('Последняя ошибка')}: {row['last_error']}")
        return "\n".join(lines)


class ChannelFilterProxy(QSortFilterProxyModel):
    def __init__(self) -> None:
        super().__init__()
        self._search = ""
        self.setSortRole(Qt.ItemDataRole.UserRole)
        self.setDynamicSortFilter(True)

    def set_search(self, text: str) -> None:
        if hasattr(self, "beginFilterChange"):
            self.beginFilterChange()
            self._search = (text or "").strip().lower()
            self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        else:  # pragma: no cover - старые версии Qt
            self._search = (text or "").strip().lower()
            self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:  # noqa: N802
        if not self._search:
            return True
        model = self.sourceModel()
        if not isinstance(model, ChannelTableModel):
            return True
        index = model.index(source_row, 0, source_parent)
        row = model.row_at(index)
        if row is None:
            return True
        haystack = " ".join(
            str(row.get(key) or "").lower()
            for key in ("login", "display_name", "game")
        )
        return all(part in haystack for part in self._search.split())


class ChannelNameDelegate(QStyledItemDelegate):
    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        painter.save()
        rect = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if selected:
            painter.fillRect(rect, QColor(145, 70, 255, 46))
        elif hovered:
            painter.fillRect(rect, QColor(255, 255, 255, 7))
        painter.setPen(QPen(QColor(BORDER), 1))
        painter.drawLine(rect.bottomLeft(), rect.bottomRight())

        name = str(index.data(ChannelTableModel.NAME_ROLE) or "")
        login = str(index.data(ChannelTableModel.LOGIN_ROLE) or "")
        game = str(index.data(ChannelTableModel.GAME_ROLE) or "")
        row = index.data(ChannelTableModel.ROW_ROLE) or {}
        enabled = bool(row.get("enabled", True))
        drops_available = bool(row.get("drops_available"))
        drops_enabled = bool(row.get("drops_enabled", True))

        status_icons: list[tuple[str, str]] = []
        if row.get("followed"):
            status_icons.append(("heart", "Отслеживается"))
        if row.get("subscribed"):
            status_icons.append(("star", "Подписан"))
        status_size = 14
        status_gap = 5
        # Два фиксированных слота у правого края колонки: сердечко всегда
        # на одном и том же месте, звёздочка — на своём. Значки больше не
        # «плавают» в зависимости от длины ника и логина.
        status_slots = (("heart", "Отслеживается"), ("star", "Подписан"))
        status_block_width = (
            len(status_slots) * status_size + (len(status_slots) - 1) * status_gap
        )

        padding = 12
        left = rect.x() + padding
        right = rect.x() + rect.width() - padding
        icons_left = right - status_block_width
        icons_gap = 8
        show_avatars = bool(row.get("show_avatars", True))
        if show_avatars:
            avatar_size = 32
            avatar_x = left
            avatar_y = rect.y() + (rect.height() - avatar_size) / 2.0
            avatar = avatar_pixmap(
                str(row.get("avatar_url") or ""),
                name or login or "?",
                avatar_size,
            )
            painter.drawPixmap(int(round(avatar_x)), int(round(avatar_y)), avatar)
            text_left = left + avatar_size + 9
        else:
            text_left = left
        width = max(40, icons_left - icons_gap - text_left)
        name_font = QFont(option.font)
        name_font.setPointSizeF(option.font.pointSizeF() + 0.5)
        name_font.setWeight(QFont.Weight.DemiBold)
        name_metrics = QFontMetrics(name_font)
        painter.setFont(name_font)
        painter.setPen(QColor(TEXT if enabled else DIM))
        name_rect = QRectF(
            text_left, rect.y() + 7, width, max(12.0, rect.height() / 2.0 - 7.0)
        )
        name_text = name_metrics.elidedText(name, Qt.TextElideMode.ElideRight, width)
        painter.drawText(
            name_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            name_text,
        )

        sub_font = QFont(option.font)
        sub_font.setPointSizeF(max(7.5, option.font.pointSizeF() - 1.5))
        painter.setFont(sub_font)
        painter.setPen(QColor(MUTED if enabled else DIM))
        sub_rect = QRectF(
            text_left,
            rect.y() + rect.height() / 2.0 + 1,
            width,
            max(12.0, rect.height() / 2.0 - 6.0),
        )
        sub_metrics = QFontMetrics(sub_font)
        drops_size = 14
        drops_gap = 4
        drops_slot = drops_size + drops_gap if drops_available else 0
        login_text = f"@{login}"
        suffix = f" · {game}" if game else ""
        if not drops_available:
            sub_text = sub_metrics.elidedText(
                login_text + suffix, Qt.TextElideMode.ElideRight, width
            )
            painter.drawText(
                sub_rect,
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                sub_text,
            )
        else:
            # Логин, сразу справа от него — сундучок Twitch Drops, затем категория.
            login_text = sub_metrics.elidedText(
                login_text, Qt.TextElideMode.ElideRight, max(20, width - drops_slot)
            )
            painter.drawText(
                sub_rect,
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                login_text,
            )
            login_width = sub_metrics.horizontalAdvance(login_text)
            drops_x = sub_rect.x() + login_width + drops_gap
            drops_color = PURPLE_LIGHT if enabled and drops_enabled else DIM
            drops_icon = _action_pixmap("drops", drops_color, drops_size)
            painter.drawPixmap(
                int(round(drops_x)),
                int(round(sub_rect.y() + (sub_rect.height() - drops_size) / 2)),
                drops_icon,
            )
            game_x = drops_x + drops_size + drops_gap
            game_room = int(sub_rect.x() + width - game_x)
            if suffix and game_room > 18:
                game_text = sub_metrics.elidedText(
                    suffix, Qt.TextElideMode.ElideRight, game_room
                )
                painter.drawText(
                    QRectF(game_x, sub_rect.y(), game_room, sub_rect.height()),
                    int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                    game_text,
                )

        if status_icons:
            present = {icon_name for icon_name, _tip in status_icons}
            icon_y = rect.y() + (rect.height() - status_size) / 2
            for slot, (icon_name, _tip) in enumerate(status_slots):
                if icon_name not in present:
                    continue
                pixmap = _action_pixmap(icon_name, PURPLE_LIGHT, status_size)
                painter.drawPixmap(
                    int(round(icons_left + slot * (status_size + status_gap))),
                    int(round(icon_y)),
                    pixmap,
                )
        painter.restore()

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:  # noqa: N802
        return QSize(240, 48)


class ActionsDelegate(QStyledItemDelegate):
    """Рисует четыре цветных чипа активных действий канала."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        painter.save()
        rect = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if selected:
            painter.fillRect(rect, QColor(145, 70, 255, 46))
        elif hovered:
            painter.fillRect(rect, QColor(255, 255, 255, 7))
        painter.setPen(QPen(QColor(BORDER), 1))
        painter.drawLine(rect.bottomLeft(), rect.bottomRight())

        row = index.data(ChannelTableModel.ROW_ROLE) or {}
        channel_enabled = bool(row.get("enabled", True))
        size = 22.0
        gap = 4.0
        total = size * len(ACTIVE_ACTIONS) + gap * (len(ACTIVE_ACTIONS) - 1)
        x = rect.x() + max(3.0, (rect.width() - total) / 2)
        cy = rect.center().y() + 0.5
        icon_size = 13

        for action in ACTIVE_ACTIONS:
            visual = ACTION_VISUALS[action]
            accent = visual["accent"]
            enabled = channel_enabled and bool(row.get(f"{action}_enabled", True))
            pill = QRectF(x, cy - size / 2, size, size)
            if enabled:
                painter.setPen(QPen(_qc(accent, 130), 1))
                painter.setBrush(_qc(accent, 40))
                painter.setOpacity(1.0)
            else:
                painter.setPen(QPen(QColor("#2C2C3B"), 1))
                painter.setBrush(QColor("#13131B"))
                painter.setOpacity(0.8)
            painter.drawRoundedRect(pill, 7, 7)
            pixmap = _action_pixmap(
                visual["icon"], accent if enabled else DIM, icon_size
            )
            painter.drawPixmap(
                int(pill.center().x() - icon_size / 2),
                int(pill.center().y() - icon_size / 2),
                pixmap,
            )
            painter.setOpacity(1.0)
            x += size + gap
        painter.restore()

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:  # noqa: N802
        return QSize(132, 48)


class LogView(QTextEdit):
    LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
    RANK = {name: i for i, name in enumerate(LEVELS)}

    def __init__(self, *, max_entries: int = 5000) -> None:
        super().__init__()
        self.setObjectName("LogView")
        self.setReadOnly(True)
        self.setAcceptRichText(True)
        self.setUndoRedoEnabled(False)
        self.document().setMaximumBlockCount(4000)
        self.document().setDocumentMargin(4)
        self._entries: deque[tuple[float, str, str]] = deque(maxlen=max_entries)
        self._min_level = "DEBUG"
        self._search = ""
        self._autoscroll = True

    def set_limits(self, *, max_entries: int, min_level: str, search: str) -> None:
        self._entries = deque(self._entries, maxlen=max_entries)
        self._min_level = min_level if min_level in self.RANK else "DEBUG"
        self._search = (search or "").strip().lower()
        self._render_all()

    def set_filter(self, min_level: str | None = None, search: str | None = None) -> None:
        if min_level is not None:
            self._min_level = min_level if min_level in self.RANK else "DEBUG"
        if search is not None:
            self._search = search.strip().lower()
        self._render_all()

    def append_log(self, level: str, message: str, ts: float | None = None) -> None:
        level = level.upper()
        if level not in self.RANK:
            level = "INFO"
        entry = (float(ts if ts is not None else datetime.now().timestamp()), level, message)
        self._entries.append(entry)
        if self._matches(*entry[1:]):
            self._append_line(*entry)

    def clear_log(self) -> None:
        self._entries.clear()
        self.clear()

    def _matches(self, level: str, message: str) -> bool:
        if self.RANK.get(level, 1) < self.RANK.get(self._min_level, 0):
            return False
        if self._search and self._search not in tr_log(message).lower():
            return False
        return True

    def _append_line(self, ts: float, level: str, message: str) -> None:
        scrollbar = self.verticalScrollBar()
        at_bottom = scrollbar.value() >= scrollbar.maximum() - 4
        if not self._autoscroll:
            at_bottom = False

        time_text = datetime.fromtimestamp(ts).strftime("%H:%M:%S")
        safe = html.escape(tr_log(message)).replace("\n", "<br/>")
        for tag, color in TAG_COLORS.items():
            escaped_tag = html.escape(tag)
            safe = safe.replace(escaped_tag, f'<span style="color:{color};font-weight:600">{escaped_tag}</span>')
        color = LEVEL_COLORS.get(level, "#C9C9D6")
        short_level = {
            "DEBUG": "DBG",
            "INFO": "INFO",
            "WARNING": "WARN",
            "ERROR": "ERR",
            "CRITICAL": "CRIT",
        }.get(level, level[:4])
        line = (
            f'<span style="color:#5F5F70">{time_text}</span> '
            f'<span style="color:{color};font-weight:600">{short_level:<4}</span> '
            f'<span style="color:#C9C9D6">{safe}</span>'
        )
        self.append(line)
        if at_bottom:
            scrollbar.setValue(scrollbar.maximum())

    def _render_all(self) -> None:
        self.clear()
        visible = [entry for entry in self._entries if self._matches(entry[1], entry[2])][-1500:]
        for entry in visible:
            self._append_line(*entry)
        self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())


class EmptyState(QWidget):
    def __init__(
        self,
        title: str,
        text: str,
        *,
        button_text: str | None = None,
        icon_name: str = "gem",
    ) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(10)
        layout.addStretch(1)

        logo = QLabel()
        logo.setPixmap(logo_pixmap(64))
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(logo)

        self._title = QLabel(title)
        self._title.setObjectName("SectionTitle")
        self._title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._title)

        self._text = QLabel(text)
        self._text.setObjectName("Muted")
        self._text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._text.setWordWrap(True)
        layout.addWidget(self._text)

        self.button: QPushButton | None = None
        if button_text:
            self.button = make_button(button_text, icon_name="plus", variant="primary")
            row = QHBoxLayout()
            row.addStretch(1)
            row.addWidget(self.button)
            row.addStretch(1)
            layout.addSpacing(6)
            layout.addLayout(row)

        layout.addStretch(1)

    def set_text(self, title: str, text: str) -> None:
        self._title.setText(title)
        self._text.setText(text)


def _format_viewers(value: int) -> str:
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if value >= 10_000:
        return f"{value / 1000:.0f}K"
    if value >= 1_000:
        return f"{value / 1000:.1f}K"
    return str(value)


def colored_dot(color: str, size: int = 8) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(color))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(0, 0, size, size)
    painter.end()
    return pm


__all__ = [
    "ACTION_VISUALS",
    "AccountRow",
    "ElidedLabel",
    "LanguageSwitch",
    "PointsBadge",
    "ActionEditor",
    "ActionsDelegate",
    "ChannelFilterProxy",
    "ChannelNameDelegate",
    "ChannelTableModel",
    "EmptyState",
    "LogView",
    "StatCard",
    "StatusLed",
    "StatusPill",
    "ToggleCard",
    "ToggleSwitch",
    "colored_dot",
    "icon_button",
    "make_button",
]
