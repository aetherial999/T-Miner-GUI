"""Загрузка и кэширование аватарок Twitch для интерфейса.

Картинки профилей приходят с публичного CDN Twitch (`profileImageURL`).
Загрузка идёт асинхронно через QNetworkAccessManager, результат кэшируется
в памяти. Пока картинка не загрузилась (или ссылки нет), рисуется аккуратная
заглушка с первой буквой ника.
"""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QObject, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from miner.constants import BROWSER_UA

from .theme import PURPLE, PURPLE_LIGHT

_AVATAR_BORDER = QColor(185, 147, 255, 110)
_PLACEHOLDER_FILL = QColor(PURPLE)
_PLACEHOLDER_FILL.setAlpha(46)
_MAX_AVATAR_BYTES = 5 * 1024 * 1024


def _render_pixmap(
    source: QImage | None,
    text: str,
    size: int,
    *,
    rounded: bool,
    radius: float,
    border: bool,
) -> QPixmap:
    """Рисует аватарку (или заглушку с буквой) в 2x для чёткости на HiDPI."""
    dpr = 2.0
    pixels = max(8, int(round(size * dpr)))
    pixmap = QPixmap(pixels, pixels)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    painter.scale(dpr, dpr)

    rect = QRectF(0.5, 0.5, size - 1.0, size - 1.0)
    clip = QPainterPath()
    if rounded:
        clip.addRoundedRect(rect, radius, radius)
    else:
        clip.addEllipse(rect)

    has_image = source is not None and not source.isNull()
    if has_image:
        painter.save()
        painter.setClipPath(clip)
        scaled = source.scaled(
            pixels,
            pixels,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        draw_w = scaled.width() / dpr
        draw_h = scaled.height() / dpr
        painter.drawImage(
            QRectF((size - draw_w) / 2.0, (size - draw_h) / 2.0, draw_w, draw_h),
            scaled,
        )
        painter.restore()
    else:
        painter.fillPath(clip, _PLACEHOLDER_FILL)
        font = QFont("Segoe UI")
        font.setBold(True)
        font.setPixelSize(max(10, int(round(size * 0.42))))
        painter.setFont(font)
        painter.setPen(QColor(PURPLE_LIGHT))
        painter.drawText(
            rect,
            int(Qt.AlignmentFlag.AlignCenter),
            (text.strip()[:1] or "?").upper(),
        )

    if border:
        painter.setPen(QPen(_AVATAR_BORDER, 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(clip)
    painter.end()
    pixmap.setDevicePixelRatio(dpr)
    return pixmap


@lru_cache(maxsize=256)
def placeholder_pixmap(
    text: str,
    size: int,
    *,
    rounded: bool = False,
    radius: float = 12.0,
) -> QPixmap:
    """Заглушка аватарки: полупрозрачный круг/скруглённый квадрат с буквой."""
    return _render_pixmap(
        None, text, size, rounded=rounded, radius=radius, border=True
    )


class AvatarStore(QObject):
    """Асинхронный загрузчик и кэш аватарок (один QNetworkAccessManager)."""

    loaded = Signal(str)
    failed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._nam = QNetworkAccessManager(self)
        self._images: dict[str, QImage] = {}
        self._pixmaps: dict[tuple[str, int, bool, float], QPixmap] = {}
        self._pending: set[str] = set()
        self._failed: set[str] = set()
        self._replies: dict[str, QNetworkReply] = {}

    # --- загрузка ----------------------------------------------------------

    def request(self, url: str) -> None:
        url = (url or "").strip()
        if not url or not url.startswith(("http://", "https://")):
            return
        if url in self._images or url in self._pending or url in self._failed:
            return
        self._pending.add(url)
        request = QNetworkRequest(QUrl(url))
        request.setHeader(QNetworkRequest.KnownHeaders.UserAgentHeader, BROWSER_UA)
        try:
            request.setAttribute(
                QNetworkRequest.Attribute.RedirectPolicyAttribute,
                QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy,
            )
        except Exception:  # noqa: BLE001 - старые версии Qt
            pass
        if hasattr(request, "setTransferTimeout"):
            request.setTransferTimeout(15000)
        reply = self._nam.get(request)
        self._replies[url] = reply
        reply.finished.connect(lambda u=url: self._on_finished(u))
        timer = QTimer(reply)
        timer.setSingleShot(True)
        timer.timeout.connect(reply.abort)
        timer.start(15000)

    def _on_finished(self, url: str) -> None:
        reply = self._replies.pop(url, None)
        if reply is None:
            return
        self._pending.discard(url)
        try:
            error = reply.error()
            data = bytes(reply.readAll()) if error == QNetworkReply.NetworkError.NoError else b""
        finally:
            reply.deleteLater()
        image = QImage()
        if data and len(data) <= _MAX_AVATAR_BYTES:
            image.loadFromData(data)
        if error != QNetworkReply.NetworkError.NoError or image.isNull():
            self._failed.add(url)
            self.failed.emit(url)
            return
        self._images[url] = image
        self.loaded.emit(url)

    # --- получение ---------------------------------------------------------

    def pixmap(
        self,
        url: str,
        size: int,
        *,
        rounded: bool = False,
        radius: float = 12.0,
    ) -> QPixmap | None:
        """Готовая аватарка из кэша; если её ещё нет — запускает загрузку."""
        url = (url or "").strip()
        if not url:
            return None
        key = (url, int(size), bool(rounded), float(radius))
        cached = self._pixmaps.get(key)
        if cached is not None:
            return cached
        image = self._images.get(url)
        if image is None:
            self.request(url)
            return None
        pixmap = _render_pixmap(
            image, "", int(size), rounded=rounded, radius=radius, border=True
        )
        self._pixmaps[key] = pixmap
        return pixmap

    def store_image(self, url: str, image: QImage | QPixmap) -> None:
        """Кладёт изображение в кэш (используется тестами и прогретыми данными)."""
        url = (url or "").strip()
        if not url:
            return
        qimage = image.toImage() if isinstance(image, QPixmap) else QImage(image)
        if qimage.isNull():
            return
        self._images[url] = qimage
        self._pending.discard(url)
        self._failed.discard(url)
        for key in [key for key in self._pixmaps if key[0] == url]:
            del self._pixmaps[key]
        self.loaded.emit(url)

    def clear(self) -> None:
        for reply in list(self._replies.values()):
            reply.abort()
            reply.deleteLater()
        self._replies.clear()
        self._pending.clear()
        self._failed.clear()
        self._images.clear()
        self._pixmaps.clear()


_store: AvatarStore | None = None


def avatar_store() -> AvatarStore:
    global _store
    if _store is None:
        _store = AvatarStore()
    return _store


def avatar_pixmap(
    url: str,
    text: str,
    size: int,
    *,
    rounded: bool = False,
    radius: float = 12.0,
) -> QPixmap:
    """Аватарка из кэша (с запуском загрузки) либо заглушка с первой буквой."""
    if url:
        pixmap = avatar_store().pixmap(
            url, size, rounded=rounded, radius=radius
        )
        if pixmap is not None:
            return pixmap
    return placeholder_pixmap(text, size, rounded=rounded, radius=radius)


__all__ = [
    "AvatarStore",
    "avatar_pixmap",
    "avatar_store",
    "placeholder_pixmap",
]
