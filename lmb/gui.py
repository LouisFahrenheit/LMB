import logging
import math
import os
import random
import shutil
import subprocess
import sys
import time

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, QThread, QUrl, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QDesktopServices,
    QFont,
    QFontMetrics,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTextCursor,
)
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSplitter,
    QSystemTrayIcon,
    QTabWidget,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from typing import Optional

from lmb import APP_VERSION
from lmb.bot_service import DiscordBotThread
from lmb.config import BotConfig
from lmb.i18n import Translator
from lmb.icons import icon_size, vector_icon, vector_pixmap
from lmb.library import get_album_art, scan_music_folder_files
from lmb.player import clear_latest_spectrum, get_latest_spectrum
from lmb.paths import (
    apply_taskbar_icon,
    ensure_app_file_logging,
    find_ffmpeg,
    resolve_icon_path,
    set_taskbar_icon,
)

EMPTY_CH_INDEX_TO_ACTION = {0: "none", 1: "pause", 2: "sleep", 3: "disconnect"}
EMPTY_CH_ACTION_TO_INDEX = {v: k for k, v in EMPTY_CH_INDEX_TO_ACTION.items()}
SINGLE_INSTANCE_KEY = "LocalMusicBot_SingleInstance_v1"

CONTROL_H = 28
LABEL_COL_W = 180
ACTION_BTN_W = 98


def _reveal_file_in_explorer(file_path: str) -> None:
    norm_path = os.path.abspath(os.path.normpath(file_path.replace("/", os.sep)))
    if not os.path.exists(norm_path):
        raise FileNotFoundError(norm_path)
    if sys.platform == "win32":
        if os.path.isdir(norm_path):
            os.startfile(norm_path)
            return
        try:
            import ctypes
            from ctypes import wintypes

            ole32 = ctypes.windll.ole32
            shell32 = ctypes.windll.shell32
            ole32.CoInitialize(None)

            il_create = shell32.ILCreateFromPathW
            il_create.argtypes = [wintypes.LPCWSTR]
            il_create.restype = ctypes.c_void_p

            il_free = shell32.ILFree
            il_free.argtypes = [ctypes.c_void_p]
            il_free.restype = None

            sh_open = shell32.SHOpenFolderAndSelectItems
            sh_open.argtypes = [ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p, wintypes.DWORD]
            sh_open.restype = ctypes.c_long

            pidl = il_create(norm_path)
            if pidl:
                try:
                    if sh_open(pidl, 0, None, 0) == 0:
                        return
                finally:
                    il_free(pidl)
        except Exception:
            pass
        subprocess.Popen(f'explorer.exe /select,"{norm_path}"')
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", norm_path])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(norm_path)])


def _status_dot_pixmap(color_hex: str, diameter: int = 9) -> QPixmap:
    dpr = 2.0
    px = int(diameter * dpr)
    pm = QPixmap(px, px)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(color_hex)))
    p.drawEllipse(1, 1, diameter - 2, diameter - 2)
    p.end()
    return pm


class StyledComboBox(QComboBox):
    """QComboBox с чётким векторным шевроном вместо артефактов CSS-стрелки Qt и без скролла колесом."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, event) -> None:
        event.ignore()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor("#bdbdbd") if self.isEnabled() else QColor("#606060")
        pen = QPen(color, 1.7)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        cx = self.width() - 13
        cy = self.height() // 2
        path = QPainterPath()
        path.moveTo(cx - 4, cy - 2)
        path.lineTo(cx, cy + 2)
        path.lineTo(cx + 4, cy - 2)
        painter.drawPath(path)
        painter.end()


class StyledCheckBox(QCheckBox):
    """QCheckBox с чёткой белой галочкой поверх акцентного индикатора."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(self._escape_ampersand(text), parent)

    def setText(self, text: str) -> None:
        super().setText(self._escape_ampersand(text))

    @staticmethod
    def _escape_ampersand(text: str) -> str:
        # Qt interprets a single '&' as a mnemonic shortcut (renders as '_').
        if "&" not in text:
            return text
        return text.replace("&&", "&").replace("&", "&&")

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self.isChecked():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor("#ffffff"), 1.9)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        cy = self.height() / 2.0
        path = QPainterPath()
        path.moveTo(4.2, cy + 0.2)
        path.lineTo(7.2, cy + 3.2)
        path.lineTo(12.6, cy - 2.8)
        painter.drawPath(path)
        painter.end()


def _compact_settings_combo(combo: QComboBox, min_w: int = 0, max_w: int = 0) -> None:
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(8)
    combo.setSizePolicy(
        QSizePolicy.Policy.Expanding if max_w >= 400 else QSizePolicy.Policy.Preferred,
        QSizePolicy.Policy.Fixed,
    )
    combo.setFixedHeight(CONTROL_H)
    if min_w:
        combo.setMinimumWidth(min_w)
    if max_w:
        combo.setMaximumWidth(max_w)


def _shorten_path_for_status(path: str, max_len: int = 72) -> str:
    p = (path or "").strip()
    if len(p) <= max_len:
        return p
    half = (max_len - 1) // 2
    return p[:half] + "…" + p[-half:]


def _rounded_pixmap(src: QPixmap, size: int, radius: int = 8) -> QPixmap:
    scaled = src.scaled(
        size,
        size,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    x = max(0, (scaled.width() - size) // 2)
    y = max(0, (scaled.height() - size) // 2)
    cropped = scaled.copy(x, y, size, size)

    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    path = QPainterPath()
    path.addRoundedRect(0.0, 0.0, float(size), float(size), float(radius), float(radius))
    painter.setClipPath(path)
    painter.drawPixmap(0, 0, cropped)
    painter.end()
    return out


class EmittingStream:
    def __init__(self, signal):
        self.signal = signal

    def write(self, text: str) -> None:
        if text and text.strip():
            try:
                self.signal.emit(text)
            except RuntimeError:
                pass

    def flush(self) -> None:
        pass


class LibraryScanWorker(QThread):
    """Фоновое сканирование папки с музыкой без блокировки главного окна Qt."""

    scanned = pyqtSignal(list)

    def __init__(self, config: BotConfig, force: bool = False, parent=None):
        super().__init__(parent)
        self.config = config
        self.force = force

    def run(self) -> None:
        try:
            files = scan_music_folder_files(self.config, force=self.force)
        except Exception:
            files = []
        self.scanned.emit(files)


class CustomAction(QWidgetAction):
    def __init__(self, text: str, parent=None, icon_name: Optional[str] = None, icon_color: str = "#dcdcdc"):
        super().__init__(parent)
        self.text = text
        self.icon_name = icon_name
        self.icon_color = icon_color

    def createWidget(self, parent):
        widget = QWidget(parent)
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(10, 4, 12, 4)
        layout.setSpacing(9)

        if self.icon_name:
            ic_lbl = QLabel()
            ic_lbl.setPixmap(vector_pixmap(self.icon_name, 15, self.icon_color))
            ic_lbl.setFixedSize(16, 16)
            ic_lbl.setStyleSheet("background: transparent; border: none;")
            layout.addWidget(ic_lbl)

        text_label = QLabel(self.text)
        text_label.setStyleSheet("color: #ececec; font-size: 12.5px; padding: 2px 0; background: transparent;")
        layout.addWidget(text_label)
        layout.addStretch()

        widget.setStyleSheet(
            """
            QWidget { border-radius: 4px; }
            QWidget:hover { background-color: #4a4a4a; }
            """
        )
        return widget


class VolumeSlider(QSlider):
    """Плавный векторный регулятор громкости без обрезания ручки Qt QSS и с кликом в любую точку."""

    PAD_X = 11.0
    TRACK_H = 5.0

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setFixedHeight(26)
        self.setMinimumWidth(72)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self._hovered = False
        self._dragging = False

    def _x_to_val(self, x: float) -> int:
        span = max(1.0, self.width() - 2.0 * self.PAD_X)
        ratio = max(0.0, min(1.0, (x - self.PAD_X) / span))
        return int(round(self.minimum() + ratio * (self.maximum() - self.minimum())))

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self.setValue(self._x_to_val(event.position().x()))
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging and (event.buttons() & Qt.MouseButton.LeftButton):
            self.setValue(self._x_to_val(event.position().x()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta != 0:
            step = 2 if delta > 0 else -2
            self.setValue(max(self.minimum(), min(self.maximum(), self.value() + step)))
            event.accept()
            return
        super().wheelEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = float(self.width())
        h = float(self.height())
        cy = h / 2.0
        left = self.PAD_X
        right = max(left + 1.0, w - self.PAD_X)
        span = right - left

        val_span = max(1, self.maximum() - self.minimum())
        ratio = max(0.0, min(1.0, (self.value() - self.minimum()) / val_span))
        tx = left + ratio * span

        # Незаполненная дорожка
        track_rect = QRectF(left, cy - self.TRACK_H / 2.0, span, self.TRACK_H)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(QColor("#434343")))
        p.drawRoundedRect(track_rect, self.TRACK_H / 2.0, self.TRACK_H / 2.0)

        # Заполненная часть дорожки
        fill_w = tx - left
        if fill_w > 0.5:
            fill_rect = QRectF(left, cy - self.TRACK_H / 2.0, fill_w, self.TRACK_H)
            grad = QLinearGradient(left, cy, right, cy)
            grad.setColorAt(0.0, QColor("#1565C0"))
            grad.setColorAt(1.0, QColor("#42A5F5"))
            p.setBrush(QBrush(grad))
            p.drawRoundedRect(fill_rect, self.TRACK_H / 2.0, self.TRACK_H / 2.0)

        # Мягкое свечение вокруг кружка при наведении / перетаскивании
        active = self._hovered or self._dragging
        if active:
            p.setBrush(QBrush(QColor(33, 150, 243, 58)))
            p.drawEllipse(QPointF(tx, cy), 10.0, 10.0)

        # Внешнее акцентное кольцо кружка
        ring_r = 7.2 if active else 6.6
        ring_col = QColor("#42A5F5") if active else QColor("#2196F3")
        if self.value() <= 0 and not active:
            ring_col = QColor("#757575")
        p.setBrush(QBrush(ring_col))
        p.drawEllipse(QPointF(tx, cy), ring_r, ring_r)

        # Внутреннее светлое ядро кружка
        core_r = 4.4 if active else 4.0
        p.setBrush(QBrush(QColor("#ffffff") if active else QColor("#f0f0f0")))
        p.drawEllipse(QPointF(tx, cy), core_r, core_r)
        p.end()


class SeekProgressBar(QWidget):
    """Интерактивная полоса прогресса с перемоткой кликом и перетаскиванием."""

    seek_requested = pyqtSignal(float)
    seek_preview = pyqtSignal(float)

    PAD_X = 6.0
    TRACK_H = 5.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(16)
        self.setMouseTracking(True)
        self._ratio = 0.0
        self._seekable = False
        self._hovered = False
        self._dragging = False

    @property
    def is_dragging(self) -> bool:
        return self._dragging

    def set_seekable(self, seekable: bool) -> None:
        self._seekable = bool(seekable)
        self.setCursor(
            Qt.CursorShape.PointingHandCursor if self._seekable else Qt.CursorShape.ArrowCursor
        )
        if not self._seekable:
            self._dragging = False
        self.update()

    def set_ratio(self, ratio: float) -> None:
        if self._dragging:
            return
        self._ratio = max(0.0, min(1.0, float(ratio)))
        self.update()

    def setValue(self, pct: int) -> None:
        self.set_ratio(max(0.0, min(1.0, float(pct) / 100.0)))

    def _x_to_ratio(self, x: float) -> float:
        span = max(1.0, self.width() - 2.0 * self.PAD_X)
        return max(0.0, min(1.0, (x - self.PAD_X) / span))

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._seekable:
            self._dragging = True
            self._ratio = self._x_to_ratio(event.position().x())
            self.seek_preview.emit(self._ratio)
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging and (event.buttons() & Qt.MouseButton.LeftButton):
            self._ratio = self._x_to_ratio(event.position().x())
            self.seek_preview.emit(self._ratio)
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self._ratio = self._x_to_ratio(event.position().x())
            self.update()
            self.seek_requested.emit(self._ratio)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = float(self.width())
        h = float(self.height())
        cy = h / 2.0
        left = self.PAD_X
        right = max(left + 1.0, w - self.PAD_X)
        span = right - left
        tx = left + self._ratio * span

        track_h = self.TRACK_H + (1.0 if (self._hovered or self._dragging) and self._seekable else 0.0)
        track_rect = QRectF(left, cy - track_h / 2.0, span, track_h)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(QColor("#424242")))
        p.drawRoundedRect(track_rect, track_h / 2.0, track_h / 2.0)

        fill_w = tx - left
        if fill_w > 0.5:
            fill_rect = QRectF(left, cy - track_h / 2.0, fill_w, track_h)
            grad = QLinearGradient(left, cy, right, cy)
            grad.setColorAt(0.0, QColor("#2196F3"))
            grad.setColorAt(1.0, QColor("#42A5F5"))
            p.setBrush(QBrush(grad))
            p.drawRoundedRect(fill_rect, track_h / 2.0, track_h / 2.0)

        if self._seekable and (self._hovered or self._dragging):
            p.setBrush(QBrush(QColor(33, 150, 243, 55)))
            p.drawEllipse(QPointF(tx, cy), 7.5, 7.5)
            p.setBrush(QBrush(QColor("#ffffff")))
            p.drawEllipse(QPointF(tx, cy), 4.6, 4.6)

        p.end()


class SpectrumWidget(QWidget):
    """Аудио-спектроанализатор в реальном времени по PCM-фреймам играющего трека."""

    BAR_COUNT = 26
    BAR_GAP = 3
    COLOR_LOW = QColor(0x21, 0x96, 0xF3)
    COLOR_HIGH = QColor(0x09, 0x61, 0xAA)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(32)
        self._bars = [0.0] * self.BAR_COUNT
        self._active = False
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)

    def set_active(self, active: bool) -> None:
        self._active = active
        if active:
            self._timer.start()
        else:
            self._timer.stop()
            clear_latest_spectrum()
            self._bars = [0.0] * self.BAR_COUNT
            self.update()

    def _tick(self) -> None:
        bands = get_latest_spectrum()
        if bands and len(bands) == self.BAR_COUNT:
            for i in range(self.BAR_COUNT):
                target = min(1.0, max(0.06, bands[i] * 1.15))
                alpha = 0.72 if target > self._bars[i] else 0.26
                self._bars[i] += (target - self._bars[i]) * alpha
        else:
            for i in range(self.BAR_COUNT):
                self._bars[i] *= 0.72
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        bar_w = max(2.0, (w - (self.BAR_COUNT + 1) * self.BAR_GAP) / self.BAR_COUNT)
        idle = not self._active and all(b < 0.01 for b in self._bars)
        for i, val in enumerate(self._bars):
            x = self.BAR_GAP + i * (bar_w + self.BAR_GAP)
            if idle:
                painter.setBrush(QBrush(QColor(0x3C, 0x3C, 0x3C)))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(int(x), h - 3, int(bar_w), 3, 1, 1)
                continue
            bar_h = max(3.0, val * h)
            y = h - bar_h
            grad = QLinearGradient(x, h, x, y)
            grad.setColorAt(0.0, self.COLOR_LOW)
            grad.setColorAt(1.0, self.COLOR_HIGH)
            painter.setBrush(QBrush(grad))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(int(x), int(y), int(bar_w), int(bar_h), 2, 2)
        painter.end()


class ModernButton(QPushButton):
    def __init__(
        self,
        text: str = "",
        parent=None,
        color: str = "#3c3c3c",
        hover_color: str = "#4a4a4a",
        height: int = CONTROL_H,
        icon_name: Optional[str] = None,
        icon_px: int = 14,
        padding: str = "4px 10px",
        radius: int = 6,
    ):
        super().__init__(text, parent)
        self.default_color = color
        self.hover_color = hover_color
        self._padding = padding
        self._radius = radius
        self._pressed_in = False
        self._flash_alpha = 0.0
        self._flash_color = QColor("#64B5F6")
        self._flash_timer = QTimer(self)
        self._flash_timer.setInterval(20)
        self._flash_timer.timeout.connect(self._tick_flash)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(height)
        self.clicked.connect(lambda _=False: self.trigger_flash())
        if icon_name:
            self.set_vector_icon(icon_name, icon_px)
        self.update_style()

    def trigger_flash(self, color: Optional[str] = None) -> None:
        if color:
            self._flash_color = QColor(color)
        else:
            self._flash_color = QColor("#64B5F6")
        self._flash_alpha = 1.0
        if not self._flash_timer.isActive():
            self._flash_timer.start()
        self.update()

    def _tick_flash(self) -> None:
        self._flash_alpha = max(0.0, self._flash_alpha - 0.09)
        if self._flash_alpha <= 0.0:
            self._flash_timer.stop()
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self._pressed_in = True
            self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._pressed_in:
            self._pressed_in = False
            self.update()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._flash_alpha > 0.01:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            fill_col = QColor(255, 255, 255, int(36 * self._flash_alpha))
            ring_col = QColor(self._flash_color)
            ring_col.setAlpha(int(190 * self._flash_alpha))
            p.setPen(QPen(ring_col, 1.4))
            p.setBrush(QBrush(fill_col))
            rect = QRectF(0.75, 0.75, self.width() - 1.5, self.height() - 1.5)
            p.drawRoundedRect(rect, float(self._radius), float(self._radius))
            p.end()

    def set_vector_icon(self, icon_name: str, px: int = 14, color: str = "#f2f2f2") -> None:
        self.setIcon(vector_icon(icon_name, size=px, color=color))
        self.setIconSize(icon_size(px))

    def update_style(self) -> None:
        self.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {self.default_color};
                color: #f2f2f2;
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: {self._radius}px;
                font-weight: 600;
                font-size: 12.5px;
                padding: {self._padding};
            }}
            QPushButton:hover {{
                background-color: {self.hover_color};
                border: 1px solid rgba(100, 181, 246, 0.45);
            }}
            QPushButton:pressed {{
                background-color: {self.darken_color(self.default_color)};
                border: 1px solid rgba(100, 181, 246, 0.7);
            }}
            QPushButton:disabled {{
                background-color: #2c2c2c;
                color: #666666;
                border: 1px solid #3a3a3a;
            }}
            """
        )

    def darken_color(self, color: str) -> str:
        if color.startswith("#") and len(color) == 7:
            r = max(0, int(color[1:3], 16) - 20)
            g = max(0, int(color[3:5], 16) - 20)
            b = max(0, int(color[5:7], 16) - 20)
            return f"#{r:02x}{g:02x}{b:02x}"
        return color


class SpinningRefreshButton(ModernButton):
    """Кнопка обновления только с векторной иконкой и плавным вращением по нажатию."""

    def __init__(
        self,
        size: int = 32,
        icon_px: int = 16,
        color: str = "#3c3c3c",
        hover_color: str = "#4c4c4c",
        radius: int = 6,
        parent=None,
    ):
        super().__init__(
            "",
            parent=parent,
            color=color,
            hover_color=hover_color,
            height=size,
            padding="0px",
            radius=radius,
        )
        self._icon_px = icon_px
        self._angle = 0.0
        self._spinning = False
        self._stop_requested = False
        self._spin_until = 0.0
        self._spin_timer = QTimer(self)
        self._spin_timer.setInterval(16)
        self._spin_timer.timeout.connect(self._tick_spin)
        self.setFixedSize(size, size)

    def start_spin(self, min_ms: int = 550) -> None:
        self._spinning = True
        self._stop_requested = False
        self._spin_until = time.monotonic() + max(0, min_ms) / 1000.0
        if not self._spin_timer.isActive():
            self._spin_timer.start()
        self.update()

    def stop_spin(self) -> None:
        if self._spinning:
            self._stop_requested = True

    def spin_once(self, ms: int = 550) -> None:
        self.start_spin(min_ms=ms)
        self.stop_spin()

    def _tick_spin(self) -> None:
        self._angle = (self._angle + 14.0) % 360.0
        if self._stop_requested and time.monotonic() >= self._spin_until and self._angle < 16.0:
            self._angle = 0.0
            self._spinning = False
            self._stop_requested = False
            self._spin_timer.stop()
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self.isEnabled() and not self._spinning:
            col = "#666666"
        elif self._spinning:
            col = "#64B5F6"
        elif self.underMouse():
            col = "#ffffff"
        else:
            col = "#ececec"
        pm = vector_pixmap("refresh", size=self._icon_px, color=col)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        cy = self.height() / 2.0 + (1.0 if self._pressed_in else 0.0)
        p.translate(self.width() / 2.0, cy)
        p.rotate(self._angle)
        p.drawPixmap(QPointF(-self._icon_px / 2.0, -self._icon_px / 2.0), pm)
        p.end()


class IconTransportButton(ModernButton):
    def __init__(
        self,
        icon_name: str,
        width: int = 38,
        height: int = 36,
        icon_px: int = 17,
        color: str = "#3c3c3c",
        hover_color: str = "#4c4c4c",
        radius: int = 9,
        parent=None,
    ):
        super().__init__(
            "",
            parent=parent,
            color=color,
            hover_color=hover_color,
            height=height,
            icon_name=icon_name,
            icon_px=icon_px,
            padding="0px",
            radius=radius,
        )
        self.setFixedSize(width, height)


class MusicWallpaperWidget(QWidget):
    """Контейнер списка треков с полупрозрачным фоновым изображением."""

    BASE_BG = QColor(38, 38, 38)
    IMAGE_OPACITY = 0.30

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAutoFillBackground(False)
        self._wallpaper_enabled = False
        self._wallpaper_path = ""
        self._wallpaper_pixmap = None

    def set_wallpaper(self, enabled: bool, path: str) -> None:
        self._wallpaper_enabled = bool(enabled)
        self._wallpaper_path = (path or "").strip()
        self._wallpaper_pixmap = None
        if self._wallpaper_enabled and self._wallpaper_path and os.path.isfile(self._wallpaper_path):
            pm = QPixmap(self._wallpaper_path)
            if not pm.isNull():
                self._wallpaper_pixmap = pm
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), self.BASE_BG)
        if self._wallpaper_enabled and self._wallpaper_pixmap and not self._wallpaper_pixmap.isNull():
            painter.setOpacity(self.IMAGE_OPACITY)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            sw, sh = self.width(), self.height()
            if sw > 0 and sh > 0:
                scaled = self._wallpaper_pixmap.scaled(
                    sw,
                    sh,
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                x = max(0, (scaled.width() - sw) // 2)
                y = max(0, (scaled.height() - sh) // 2)
                painter.drawPixmap(0, 0, scaled, x, y, sw, sh)
        painter.end()


class QueueListWidget(QListWidget):
    """Список очереди с поддержкой клавиши Delete для быстрого удаления позиции."""

    delete_pressed = pyqtSignal()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Delete:
            self.delete_pressed.emit()
            return
        super().keyPressEvent(event)


def _color_dot_icon(hex_color: str, size: int = 10) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    col = QColor(hex_color) if hex_color else QColor("#64B5F6")
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(col)
    p.drawEllipse(1, 1, size - 2, size - 2)
    p.end()
    return QIcon(pm)


class DropdownComboBox(QComboBox):
    """QComboBox с чёткой векторной стрелкой вниз на кнопке раскрытия."""

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        col = QColor("#d4d4d4") if self.isEnabled() else QColor("#6e6e6e")
        pen = QPen(col, 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        cx = self.width() - 12.0
        cy = self.height() / 2.0
        p.drawLine(QPointF(cx - 4.0, cy - 2.0), QPointF(cx, cy + 2.5))
        p.drawLine(QPointF(cx, cy + 2.5), QPointF(cx + 4.0, cy - 2.0))
        p.end()


class AccessListCard(QFrame):
    """Карточка управления списком ролей и пользователей (выбор из списка + ручной ввод ID)."""

    changed = pyqtSignal()

    def __init__(self, accent_color: str = "#cfcfcf", btn_color: str = "#3c3c3c", btn_hover: str = "#4c4c4c", parent=None):
        super().__init__(parent)
        self._accent = accent_color
        self._entries: list[dict] = []  # [{"kind": "role"|"user"|"id", "id": int, "label": str, "color": str}]
        self._known_roles: dict[int, dict] = {}
        self._known_members: dict[int, dict] = {}
        self._lbl_role = "Роль"
        self._lbl_user = "Юзер"
        self._lbl_empty = "Список пуст"
        self._lbl_remove_tip = "Удалить"
        self._lbl_grp_roles = "── Роли сервера ──"
        self._lbl_grp_users = "── Пользователи ──"
        self._lbl_no_server_items = "Запустите бота для загрузки ролей и участников"
        self._lbl_invalid = "Invalid ID"
        self._lbl_error = "Error"

        self.setObjectName("accessListCard")
        self.setStyleSheet(
            """
            QFrame#accessListCard {
                background-color: #272727;
                border: 1px solid #3f3f3f;
                border-radius: 8px;
            }
            QFrame#accessListCard:disabled {
                background-color: #242424;
                border-color: #333333;
            }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(9, 8, 9, 8)
        root.setSpacing(6)

        hdr = QHBoxLayout()
        hdr.setSpacing(6)
        self._dot = QLabel()
        self._dot.setFixedSize(8, 8)
        self._dot.setStyleSheet(f"background-color: {accent_color}; border-radius: 4px; border: none;")
        hdr.addWidget(self._dot)

        self._title_lbl = QLabel("")
        self._title_lbl.setStyleSheet("color: #f0f0f0; font-size: 12.5px; font-weight: 700; background: transparent; border: none;")
        hdr.addWidget(self._title_lbl, 1)

        self._count_badge = QLabel("0")
        self._count_badge.setStyleSheet(
            f"""
            QLabel {{
                color: {accent_color};
                background-color: rgba(255, 255, 255, 0.06);
                border: 1px solid rgba(255, 255, 255, 0.12);
                border-radius: 9px;
                font-size: 11px;
                font-weight: 700;
                padding: 1px 7px;
            }}
            """
        )
        hdr.addWidget(self._count_badge)
        root.addLayout(hdr)

        add_row = QHBoxLayout()
        add_row.setSpacing(5)

        self._combo = DropdownComboBox()
        self._combo.setEditable(True)
        self._combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._combo.setMaxVisibleItems(12)
        self._combo.setFixedHeight(CONTROL_H)
        self._combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._combo.setMinimumWidth(140)
        self._combo.setStyleSheet(
            """
            QComboBox {
                background-color: #363636;
                color: #f0f0f0;
                border: 1px solid #4e4e4e;
                border-radius: 6px;
                padding: 2px 28px 2px 8px;
                font-size: 12px;
            }
            QComboBox:focus, QComboBox:hover { border-color: #2196F3; }
            QComboBox:disabled { background-color: #2c2c2c; color: #777777; border-color: #3a3a3a; }
            QComboBox::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 24px;
                border-left: 1px solid #4e4e4e;
                border-top-right-radius: 6px;
                border-bottom-right-radius: 6px;
                background-color: #404040;
            }
            QComboBox::drop-down:hover { background-color: #4d4d4d; }
            QComboBox::down-arrow { image: none; width: 0px; height: 0px; border: none; }
            QComboBox QAbstractItemView {
                background-color: #2e2e2e;
                color: #ececec;
                border: 1px solid #525252;
                selection-background-color: #0961aa;
                selection-color: #ffffff;
                outline: none;
                padding: 3px;
            }
            """
        )
        if self._combo.view() is not None:
            self._combo.view().setMinimumWidth(260)
        le = self._combo.lineEdit()
        if le is not None:
            le.returnPressed.connect(self._on_add_clicked)
        comp = QCompleter(self._combo.model(), self._combo)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        self._combo.setCompleter(comp)
        add_row.addWidget(self._combo, 1)

        self._add_btn = ModernButton("", color=btn_color, hover_color=btn_hover, height=CONTROL_H, icon_name="plus")
        self._add_btn.clicked.connect(self._on_add_clicked)
        add_row.addWidget(self._add_btn)
        root.addLayout(add_row)

        self._list = QueueListWidget()
        self._list.setMinimumHeight(210)
        self._list.setSpacing(2)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setStyleSheet(
            """
            QListWidget {
                background-color: #1f1f1f;
                border: 1px solid #383838;
                border-radius: 6px;
                padding: 3px;
                outline: none;
            }
            QListWidget::item {
                border-radius: 5px;
                padding: 0px;
            }
            QListWidget::item:selected {
                background-color: rgba(33, 150, 243, 0.18);
            }
            QListWidget:disabled {
                background-color: #222222;
                border-color: #303030;
            }
            """
        )
        self._list.delete_pressed.connect(self._remove_selected_row)
        root.addWidget(self._list)

        self._rebuild_list()

    def retranslate(
        self,
        title: str,
        placeholder: str,
        add_tip: str,
        remove_tip: str,
        role_lbl: str,
        user_lbl: str,
        empty_lbl: str,
        grp_roles: str,
        grp_users: str,
        no_server_items: str,
        invalid_msg: str,
        error_title: str,
    ) -> None:
        self._title_lbl.setText(title)
        le = self._combo.lineEdit()
        if le is not None:
            le.setPlaceholderText(placeholder)
        self._add_btn.setText(add_tip)
        self._add_btn.setToolTip(add_tip)
        self._lbl_remove_tip = remove_tip
        self._lbl_role = role_lbl
        self._lbl_user = user_lbl
        self._lbl_empty = empty_lbl
        self._lbl_grp_roles = grp_roles
        self._lbl_grp_users = grp_users
        self._lbl_no_server_items = no_server_items
        self._lbl_invalid = invalid_msg
        self._lbl_error = error_title
        self._rebuild_combo_headers()
        self._rebuild_list()

    def _rebuild_combo_headers(self) -> None:
        for i in range(self._combo.count()):
            data = self._combo.itemData(i)
            if data == "__hdr_roles__":
                self._combo.setItemText(i, self._lbl_grp_roles)
            elif data == "__hdr_users__":
                self._combo.setItemText(i, self._lbl_grp_users)
            elif data == "__hdr_empty__":
                self._combo.setItemText(i, self._lbl_no_server_items)

    def set_available_choices(self, roles: list[dict], members: list[dict]) -> None:
        self._known_roles = {int(r["id"]): r for r in roles if r.get("id")}
        self._known_members = {int(m["id"]): m for m in members if m.get("id")}

        prev_text = self._combo.currentText()
        self._combo.blockSignals(True)
        self._combo.clear()

        model = self._combo.model()
        if not roles and not members:
            self._combo.addItem(self._lbl_no_server_items, "__hdr_empty__")
            it = model.item(self._combo.count() - 1) if hasattr(model, "item") else None
            if it is not None:
                it.setFlags(Qt.ItemFlag.NoItemFlags)
        if roles:
            self._combo.addItem(self._lbl_grp_roles, "__hdr_roles__")
            it = model.item(self._combo.count() - 1) if hasattr(model, "item") else None
            if it is not None:
                it.setFlags(Qt.ItemFlag.NoItemFlags)
            for r in roles:
                rid = int(r["id"])
                name = str(r.get("name") or rid)
                g_suf = f" ({r['guild']})" if r.get("guild") else ""
                color = str(r.get("color") or "")
                disp = f"@{name}{g_suf}"
                self._combo.addItem(
                    _color_dot_icon(color or "#64B5F6", 10),
                    disp,
                    {"kind": "role", "id": rid, "label": f"@{name}", "color": color},
                )

        if members:
            self._combo.addItem(self._lbl_grp_users, "__hdr_users__")
            it = model.item(self._combo.count() - 1) if hasattr(model, "item") else None
            if it is not None:
                it.setFlags(Qt.ItemFlag.NoItemFlags)
            for m in members:
                uid = int(m["id"])
                name = str(m.get("name") or uid)
                uname = str(m.get("username") or "")
                disp = f"{name} (@{uname})" if uname and uname.lower() != name.lower() else name
                self._combo.addItem(
                    _color_dot_icon("#81c784", 10),
                    disp,
                    {"kind": "user", "id": uid, "label": name, "color": ""},
                )

        self._combo.setCurrentIndex(-1)
        if prev_text:
            self._combo.setEditText(prev_text)
        self._combo.blockSignals(False)

        # Refresh kind/labels/colors on already added entries when bot provides guild data
        updated = False
        for entry in self._entries:
            eid = entry["id"]
            if eid in self._known_roles:
                r = self._known_roles[eid]
                new_lbl = f"@{r['name']}"
                new_col = str(r.get("color") or "")
                if entry.get("kind") != "role" or entry.get("label") != new_lbl or entry.get("color") != new_col:
                    entry["kind"] = "role"
                    entry["label"] = new_lbl
                    entry["color"] = new_col
                    updated = True
            elif eid in self._known_members:
                m = self._known_members[eid]
                new_lbl = str(m.get("name") or eid)
                if entry.get("kind") != "user" or entry.get("label") != new_lbl:
                    entry["kind"] = "user"
                    entry["label"] = new_lbl
                    entry["color"] = ""
                    updated = True
        if updated:
            self._rebuild_list()

    def set_entries(self, role_ids: list[int], user_ids: list[int], labels_map: Optional[dict[str, str]] = None) -> None:
        labels = labels_map or {}
        entries: list[dict] = []
        seen: set[int] = set()
        for rid in role_ids or []:
            eid = int(rid)
            if eid in seen:
                continue
            seen.add(eid)
            if eid in self._known_roles:
                r_info = self._known_roles[eid]
                entries.append(
                    {"kind": "role", "id": eid, "label": f"@{r_info['name']}", "color": str(r_info.get("color") or "")}
                )
            elif eid in self._known_members:
                m_info = self._known_members[eid]
                entries.append({"kind": "user", "id": eid, "label": str(m_info["name"]), "color": ""})
            else:
                lbl = str(labels.get(str(eid), "") or "")
                kind = "role" if lbl.startswith("@") else "id"
                entries.append({"kind": kind, "id": eid, "label": lbl, "color": ""})
        for uid in user_ids or []:
            eid = int(uid)
            if eid in seen:
                continue
            seen.add(eid)
            if eid in self._known_members:
                m_info = self._known_members[eid]
                entries.append({"kind": "user", "id": eid, "label": str(m_info["name"]), "color": ""})
            elif eid in self._known_roles:
                r_info = self._known_roles[eid]
                entries.append(
                    {"kind": "role", "id": eid, "label": f"@{r_info['name']}", "color": str(r_info.get("color") or "")}
                )
            else:
                lbl = str(labels.get(str(eid), "") or "")
                entries.append({"kind": "user", "id": eid, "label": lbl, "color": ""})
        self._entries = entries
        self._rebuild_list()

    def get_entries(self) -> tuple[list[int], list[int], dict[str, str]]:
        role_ids: list[int] = []
        user_ids: list[int] = []
        labels: dict[str, str] = {}
        for e in self._entries:
            eid = int(e["id"])
            if e["kind"] == "user":
                user_ids.append(eid)
            else:
                role_ids.append(eid)
            if e.get("label"):
                labels[str(eid)] = str(e["label"])
        return role_ids, user_ids, labels

    def _on_add_clicked(self) -> None:
        raw_text = self._combo.currentText().strip()
        if not raw_text:
            return

        chosen: Optional[dict] = None
        cur_idx = self._combo.currentIndex()
        if cur_idx >= 0 and self._combo.itemText(cur_idx).strip() == raw_text:
            data = self._combo.itemData(cur_idx)
            if isinstance(data, dict) and data.get("id"):
                chosen = dict(data)

        if chosen is None:
            for i in range(self._combo.count()):
                if self._combo.itemText(i).strip().lower() == raw_text.lower():
                    data = self._combo.itemData(i)
                    if isinstance(data, dict) and data.get("id"):
                        chosen = dict(data)
                        break

        if chosen is None:
            # Manual ID entry (auto-detects role/user from Discord data or stores as generic ID)
            cleaned = raw_text.strip()
            inferred_kind = "id"
            if cleaned.startswith("<@&") and cleaned.endswith(">"):
                inferred_kind = "role"
                cleaned = cleaned[3:-1]
            elif cleaned.startswith("<@!") and cleaned.endswith(">"):
                inferred_kind = "user"
                cleaned = cleaned[3:-1]
            elif cleaned.startswith("<@") and cleaned.endswith(">"):
                inferred_kind = "user"
                cleaned = cleaned[2:-1]
            if cleaned.isdigit() and int(cleaned) > 0:
                num_id = int(cleaned)
                if num_id in self._known_roles:
                    r = self._known_roles[num_id]
                    chosen = {
                        "kind": "role",
                        "id": num_id,
                        "label": f"@{r['name']}",
                        "color": str(r.get("color") or ""),
                    }
                elif num_id in self._known_members:
                    m = self._known_members[num_id]
                    chosen = {"kind": "user", "id": num_id, "label": str(m["name"]), "color": ""}
                else:
                    chosen = {"kind": inferred_kind, "id": num_id, "label": "", "color": ""}

        if chosen is None:
            QMessageBox.warning(self, self._lbl_error, self._lbl_invalid)
            return

        if not any(int(e["id"]) == int(chosen["id"]) for e in self._entries):
            self._entries.append(chosen)
            self._rebuild_list()
            self.changed.emit()

        self._combo.blockSignals(True)
        self._combo.setCurrentIndex(-1)
        self._combo.setEditText("")
        self._combo.blockSignals(False)

    def _remove_entry(self, kind: str, target_id: int) -> None:
        before = len(self._entries)
        self._entries = [e for e in self._entries if not (e["kind"] == kind and int(e["id"]) == int(target_id))]
        if len(self._entries) != before:
            self._rebuild_list()
            self.changed.emit()

    def _remove_selected_row(self) -> None:
        item = self._list.currentItem()
        if not item:
            return
        data = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(data, tuple) and len(data) == 2:
            self._remove_entry(data[0], data[1])

    def _rebuild_list(self) -> None:
        self._list.clear()
        self._count_badge.setText(str(len(self._entries)))
        if not self._entries:
            ph = QListWidgetItem(self._lbl_empty)
            ph.setFlags(Qt.ItemFlag.NoItemFlags)
            ph.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            ph.setForeground(QBrush(QColor("#757575")))
            ph.setSizeHint(QSize(0, 32))
            self._list.addItem(ph)
            return

        for entry in self._entries:
            kind = entry["kind"]
            eid = int(entry["id"])
            label = str(entry.get("label") or "")
            color = str(entry.get("color") or "")

            it = QListWidgetItem()
            it.setData(Qt.ItemDataRole.UserRole, (kind, eid))
            it.setSizeHint(QSize(0, 30))
            self._list.addItem(it)

            row_w = QWidget()
            row_w.setStyleSheet("background: transparent;")
            rl = QHBoxLayout(row_w)
            rl.setContentsMargins(6, 2, 4, 2)
            rl.setSpacing(6)

            badge_txt = self._lbl_role if kind == "role" else (self._lbl_user if kind == "user" else "ID")
            badge_col = (
                color
                if (kind == "role" and color)
                else ("#64B5F6" if kind == "role" else ("#81c784" if kind == "user" else "#b0bec5"))
            )
            badge = QLabel(badge_txt)
            badge.setStyleSheet(
                f"""
                QLabel {{
                    color: {badge_col};
                    background-color: rgba(255, 255, 255, 0.06);
                    border: 1px solid {badge_col};
                    border-radius: 4px;
                    font-size: 10px;
                    font-weight: 700;
                    padding: 1px 5px;
                }}
                """
            )
            badge.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            rl.addWidget(badge)

            main_txt = label if label else str(eid)
            name_lbl = QLabel(main_txt)
            name_lbl.setStyleSheet("color: #f0f0f0; font-size: 12px; font-weight: 600; background: transparent;")
            name_lbl.setToolTip(f"{main_txt}  (ID: {eid})")
            rl.addWidget(name_lbl, 1)

            if label:
                id_lbl = QLabel(str(eid))
                id_lbl.setStyleSheet("color: #808080; font-family: Consolas, monospace; font-size: 10.5px; background: transparent;")
                id_lbl.setToolTip(str(eid))
                rl.addWidget(id_lbl)

            rm_btn = QPushButton()
            rm_btn.setFixedSize(22, 22)
            rm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            rm_btn.setIcon(vector_icon("x", 12, "#b5b5b5"))
            rm_btn.setIconSize(QSize(12, 12))
            rm_btn.setToolTip(self._lbl_remove_tip)
            rm_btn.setStyleSheet(
                """
                QPushButton {
                    background: transparent;
                    border: none;
                    border-radius: 4px;
                }
                QPushButton:hover {
                    background-color: rgba(194, 22, 10, 0.35);
                }
                """
            )
            rm_btn.clicked.connect(lambda _chk=False, k=kind, i=eid: self._remove_entry(k, i))
            rl.addWidget(rm_btn)

            self._list.setItemWidget(it, row_w)


class AccessControlDialog(QDialog):
    """Модальное окно настройки списков ролей и пользователей (Управление / Админы)."""

    def __init__(self, translator: Translator, parent=None, on_refresh=None):
        super().__init__(parent)
        self.tr = translator
        self._on_refresh = on_refresh
        self.setModal(True)
        self.setWindowTitle(self.tr.t("access_dialog_title"))
        self.resize(800, 470)
        self.setMinimumSize(680, 390)
        self.setStyleSheet(
            """
            QDialog {
                background-color: #222222;
                color: #ececec;
            }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        top_row = QHBoxLayout()
        top_row.setSpacing(10)
        hint_lbl = QLabel(self.tr.t("access_dialog_hint"))
        hint_lbl.setWordWrap(True)
        hint_lbl.setStyleSheet("color: #b0b0b0; font-size: 12px; background: transparent;")
        top_row.addWidget(hint_lbl, 1)

        if callable(on_refresh):
            self.refresh_btn = SpinningRefreshButton(
                size=CONTROL_H, icon_px=15, color="#3c3c3c", hover_color="#4c4c4c", radius=6
            )
            self.refresh_btn.setToolTip(self.tr.t("refresh_channels"))

            def _handle_refresh() -> None:
                self.refresh_btn.spin_once()
                on_refresh()

            self.refresh_btn.clicked.connect(_handle_refresh)
            top_row.addWidget(self.refresh_btn)
        root.addLayout(top_row)

        cards_row = QHBoxLayout()
        cards_row.setSpacing(12)
        self.control_card = AccessListCard(
            accent_color="#cfcfcf", btn_color="#3c3c3c", btn_hover="#4c4c4c"
        )
        self.admin_card = AccessListCard(
            accent_color="#cfcfcf", btn_color="#3c3c3c", btn_hover="#4c4c4c"
        )
        cards_row.addWidget(self.control_card, 1)
        cards_row.addWidget(self.admin_card, 1)
        root.addLayout(cards_row, 1)

        common = dict(
            placeholder=self.tr.t("access_add_placeholder"),
            add_tip=self.tr.t("access_add_btn"),
            remove_tip=self.tr.t("access_remove_tip"),
            role_lbl=self.tr.t("access_kind_role"),
            user_lbl=self.tr.t("access_kind_user"),
            empty_lbl=self.tr.t("access_empty"),
            grp_roles=self.tr.t("access_group_roles"),
            grp_users=self.tr.t("access_group_users"),
            no_server_items=self.tr.t("access_no_server_items"),
            invalid_msg=self.tr.t("access_invalid_id"),
            error_title=self.tr.t("error"),
        )
        self.control_card.retranslate(title=self.tr.t("control_role"), **common)
        self.admin_card.retranslate(title=self.tr.t("admin_role"), **common)

        foot = QHBoxLayout()
        foot.addStretch(1)
        self.cancel_btn = ModernButton(
            self.tr.t("access_btn_cancel"), color="#3a3a3a", hover_color="#4c4c4c", height=32
        )
        self.cancel_btn.clicked.connect(self.reject)
        foot.addWidget(self.cancel_btn)

        self.save_btn = ModernButton(
            self.tr.t("access_btn_save"), color="#3c3c3c", hover_color="#4c4c4c", height=32, icon_name="check"
        )
        self.save_btn.clicked.connect(self.accept)
        foot.addWidget(self.save_btn)
        root.addLayout(foot)

    def set_available_choices(self, roles: list[dict], members: list[dict]) -> None:
        self.control_card.set_available_choices(roles, members)
        self.admin_card.set_available_choices(roles, members)


class ClickablePathLabel(QLabel):
    """Отображение пути без редактирования; клик открывает папку в проводнике."""

    clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._full_path = ""
        self._tooltip_hint = ""
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.setWordWrap(False)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.setFixedHeight(CONTROL_H)
        self.setMinimumWidth(60)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def set_tooltip_hint(self, hint: str) -> None:
        self._tooltip_hint = (hint or "").strip()
        self._sync_tooltip()

    def set_path(self, path: str) -> None:
        self._full_path = (path or "").strip()
        self._refresh_elided()
        self._sync_tooltip()

    def setText(self, text: str) -> None:
        self.set_path(text or "")

    def text(self) -> str:
        return self._full_path

    def _sync_tooltip(self) -> None:
        parts = []
        if self._tooltip_hint:
            parts.append(self._tooltip_hint)
        if self._full_path:
            parts.append(self._full_path)
        super().setToolTip("\n\n".join(parts) if parts else "")

    def _refresh_elided(self) -> None:
        if not self._full_path:
            super().setText("—")
            return
        fm = QFontMetrics(self.font())
        w = self.contentsRect().width()
        if w < 12:
            w = max(self.width() - 20, 40)
        w = max(int(w) - 8, 24)
        elided = fm.elidedText(self._full_path, Qt.TextElideMode.ElideMiddle, w)
        super().setText(elided)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._refresh_elided()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class MainWindow(QMainWindow):
    _console_stream_signal = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        _icon_path = resolve_icon_path()
        _app_icon = QIcon(_icon_path) if os.path.isfile(_icon_path) else QIcon()
        self.setWindowIcon(_app_icon)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.Window)

        self._win_icons = set_taskbar_icon(_icon_path)
        self._tray_icon = None
        self._tray_show_action = None
        self._tray_pause_action = None
        self._tray_skip_action = None
        self._tray_quit_action = None

        self.config = BotConfig()
        self.tr = Translator(self.config.language)
        self.bot_thread = None
        self._scan_worker = None
        self.settings_loaded = False
        self.is_playing = False
        self.is_paused = False
        self.loop_mode = "off"
        self._np_state = "idle"
        self._pre_mute_volume = 50
        self.current_track_path = None
        self.current_album_art = None
        self.progress_timer = QTimer(self)
        self.progress_timer.timeout.connect(self.update_progress_display)
        self.progress_timer.setInterval(1000)
        self.current_position = 0
        self.total_duration = 0
        self.bot_name = None
        self.cached_music_files: list[dict] = []
        self._last_queue_snapshot: Optional[dict] = None
        self._starting_bot = False
        self._stopping_bot = False

        self.loaded_guild_id = None
        self.loaded_voice_channel_id = None
        self.loaded_text_channel_id = None
        self.loaded_auto_connect = False

        self.reconnect_status_label = QLabel()
        self.spectrum_widget = SpectrumWidget()

        if QSystemTrayIcon.isSystemTrayAvailable():
            self._tray_icon = QSystemTrayIcon(_app_icon, self)
            self._tray_icon.setToolTip("Local Music Bot")
            tray_menu = QMenu()
            tray_menu.setStyleSheet(
                """
                QMenu {
                    background-color: #343434;
                    color: #ececec;
                    border: 1px solid #525252;
                    border-radius: 6px;
                    padding: 4px;
                }
                QMenu::item { padding: 6px 20px; border-radius: 4px; }
                QMenu::item:selected { background-color: #0961aa; color: white; }
                QMenu::separator { height: 1px; background: #4a4a4a; margin: 4px 6px; }
                QMenu::item:disabled { color: #666; }
                """
            )
            self._tray_show_action = QAction(vector_icon("window", 15), self.tr.t("tray_show"), self)
            self._tray_show_action.triggered.connect(self._tray_show_window)
            tray_menu.addAction(self._tray_show_action)
            tray_menu.addSeparator()

            self._tray_pause_action = QAction(vector_icon("pause", 15), self.tr.t("tray_pause"), self)
            self._tray_pause_action.setEnabled(False)
            self._tray_pause_action.triggered.connect(self._tray_toggle_playback)
            tray_menu.addAction(self._tray_pause_action)

            self._tray_skip_action = QAction(vector_icon("skip", 15), self.tr.t("tray_skip"), self)
            self._tray_skip_action.setEnabled(False)
            self._tray_skip_action.triggered.connect(self.skip_track)
            tray_menu.addAction(self._tray_skip_action)

            tray_menu.addSeparator()
            self._tray_quit_action = QAction(vector_icon("logout", 15, "#ff7878"), self.tr.t("tray_quit"), self)
            self._tray_quit_action.triggered.connect(self._tray_quit)
            tray_menu.addAction(self._tray_quit_action)
            self._tray_icon.setContextMenu(tray_menu)
            self._tray_icon.activated.connect(self._on_tray_activated)
            self._tray_icon.show()

        self.init_ui()
        self.load_settings()

        self._console_stream_signal.connect(self.python_output)
        self._stderr_stream = EmittingStream(self._console_stream_signal)
        sys.stderr = self._stderr_stream
        self.destroyed.connect(self._restore_stderr_on_destroy)

        QTimer.singleShot(100, self.check_autostart)
        QTimer.singleShot(200, self._apply_taskbar_icon)

    def _restore_stderr_on_destroy(self, *_args) -> None:
        if sys.stderr is getattr(self, "_stderr_stream", None):
            sys.stderr = sys.__stderr__

    def _apply_taskbar_icon(self) -> None:
        if sys.platform != "win32" or not self._win_icons:
            return
        try:
            apply_taskbar_icon(int(self.winId()), self._win_icons)
        except Exception:
            pass

    def check_autostart(self) -> None:
        if self.config.autostart:
            self.log_message(self.tr.t("autostart_enabled"))
            if self.config.discord_enabled and not self.config.token:
                self.log_message(self.tr.t("autostart_failed").format(self.tr.t("enter_token")), is_error=True)
            elif not self.config.music_folder or not os.path.exists(self.config.music_folder):
                self.log_message(self.tr.t("autostart_failed").format(self.tr.t("select_folder")), is_error=True)
            else:
                self.start_bot()

    def _empty_channel_combo_labels(self) -> list[str]:
        return [
            self.tr.t("empty_ch_none"),
            self.tr.t("empty_ch_pause"),
            self.tr.t("empty_ch_sleep"),
            self.tr.t("empty_ch_disconnect"),
        ]

    def _placeholder_not_playing_text(self) -> str:
        return "—" if not self.tr.t("not_playing") else self.tr.t("not_playing")

    def update_ui_language(self) -> None:
        self.setWindowTitle(self.tr.t("window_title"))
        if self._np_state == "sleeping":
            self.now_playing_label.setText(self.tr.t("sleeping_status"))
        elif self._np_state == "stopped":
            self.now_playing_label.setText(self.tr.t("stopped"))
        elif not self.is_playing:
            self.now_playing_label.setText(self._placeholder_not_playing_text())

        self.time_elapsed_label.setText(self.tr.t("time_elapsed"))
        self.time_total_label.setText(self.tr.t("time_total"))
        online = self._bot_ui_considered_online()
        self.status_text.setText(self.tr.t("bot_running") if online else self.tr.t("bot_stopped_status"))
        self.status_light.setPixmap(_status_dot_pixmap("#4CAF50" if online else "#ff6b6b"))
        self.bot_control_btn.setToolTip(self.tr.t("stop") if online else self.tr.t("start"))
        self.bot_control_btn.default_color = "#c2160a" if online else "#00802b"
        self.bot_control_btn.hover_color = "#e02416" if online else "#00a838"
        self.bot_control_btn.set_vector_icon("stop" if online else "power", 17)
        self.bot_control_btn.update_style()
        self.playback_control_btn.setToolTip(self.tr.t("resume") if self.is_paused else self.tr.t("pause"))
        self.playback_control_btn.set_vector_icon("play" if self.is_paused else "pause", 18)
        self.prev_btn.setToolTip(self.tr.t("prev"))
        self.skip_btn.setToolTip(self.tr.t("skip"))
        self._sync_loop_button()
        self.mute_btn.setToolTip(self.tr.t("volume"))
        self.now_playing_group.setTitle(self.tr.t("now_playing_group"))
        self.logs_group.setTitle(self.tr.t("events"))

        user_q_count = (self._last_queue_snapshot or {}).get("user_total", 0)
        q_tab_title = (
            self.tr.t("queue_tab_count").format(user_q_count)
            if user_q_count > 0
            else self.tr.t("queue_tab")
        )
        tab_titles = [
            self.tr.t("music_tab"),
            q_tab_title,
            self.tr.t("settings_tab"),
            self.tr.t("info_tab"),
            self.tr.t("errors_tab"),
        ]
        for i in range(min(self.tabs.count(), len(tab_titles))):
            self.tabs.setTabText(i, tab_titles[i])

        self.search_label.setText(self.tr.t("search"))
        self.search_input.setPlaceholderText(self.tr.t("search_placeholder"))
        self.refresh_btn.setToolTip(self.tr.t("refresh"))
        self.queue_next_btn.setText(self.tr.t("queue_btn_next"))
        self.queue_remove_btn.setText(self.tr.t("queue_btn_remove"))
        self.queue_clear_btn.setText(self.tr.t("queue_btn_clear"))
        self.queue_footer_label.setText(self.tr.t("queue_footer_hint"))
        self._render_queue_snapshot(self._last_queue_snapshot)
        self.settings_group_ui.setTitle(self.tr.t("settings_cat_ui_web"))
        self.settings_group_discord.setTitle(self.tr.t("settings_cat_discord"))
        self.settings_group_library.setTitle(self.tr.t("settings_cat_library"))
        self.token_label.setText(self.tr.t("bot_token"))
        self.music_folder_label.setText(self.tr.t("music_folder"))
        self.music_folder_display.set_tooltip_hint(self.tr.t("music_folder_open_tooltip"))
        self.browse_btn.setText(self.tr.t("browse"))
        self.ffmpeg_label.setText(self.tr.t("ffmpeg"))
        self.ffmpeg_display.set_tooltip_hint(self.tr.t("ffmpeg_open_tooltip"))
        self.wallpaper_path_display.set_tooltip_hint(self.tr.t("wallpaper_open_tooltip"))
        self.web_wallpaper_path_display.set_tooltip_hint(self.tr.t("web_wallpaper_open_tooltip"))
        self.ffmpeg_browse_btn.setText(self.tr.t("browse"))
        self.ffmpeg_auto_btn.setText(self.tr.t("ffmpeg_auto_btn"))
        self.autoplay_check.setText(self.tr.t("enable_autoplay"))
        self.autoplay_mode_label.setText(self.tr.t("autoplay_mode"))
        self.language_label.setText(self.tr.t("language"))
        self.settings_version_label.setText(f"{self.tr.t('version')} {APP_VERSION}")
        self.autostart_check.setText(self.tr.t("autostart"))
        self.show_album_art_check.setText(self.tr.t("show_album_art"))
        self.wallpaper_enable_check.setText(self.tr.t("enable_wallpaper"))
        self.wallpaper_file_label.setText(self.tr.t("wallpaper_file"))
        self.wallpaper_browse_btn.setText(self.tr.t("browse"))
        self.web_wallpaper_enable_check.setText(self.tr.t("enable_web_wallpaper"))
        self.web_wallpaper_file_label.setText(self.tr.t("web_wallpaper_file"))
        self.web_wallpaper_browse_btn.setText(self.tr.t("browse"))
        self.startup_song_label.setText(self.tr.t("startup_song_label"))
        self.startup_song_browse_btn.setText(self.tr.t("browse"))
        self.startup_song_path_display.set_tooltip_hint(self.tr.t("startup_song_open_tooltip"))
        self.exclude_repeats_check.setText(self.tr.t("exclude_repeats"))
        self.exclude_repeats_check.setToolTip(self.tr.t("exclude_repeats_desc"))
        self.normalize_audio_check.setText(self.tr.t("normalize_audio"))
        self.normalize_audio_check.setToolTip(self.tr.t("normalize_audio_tip"))
        self.restore_session_check.setText(self.tr.t("restore_session"))
        self.restore_session_check.setToolTip(self.tr.t("restore_session_tip"))

        self.discord_enable_check.setText(self.tr.t("enable_discord"))
        self.enable_role_protection.setText(self.tr.t("enable_role_protection"))
        self.configure_access_btn.setText(self.tr.t("access_configure_btn"))
        self._update_access_summary_pills()

        self.auto_connect_check.setText(self.tr.t("enable_auto_connect"))
        self.select_server_label.setText(self.tr.t("select_server"))
        self.select_voice_channel_label.setText(self.tr.t("select_voice_channel"))
        self.select_text_channel_label.setText(self.tr.t("select_text_channel"))
        self.refresh_channels_btn.setToolTip(self.tr.t("refresh_channels"))
        self.clear_errors_btn.setText(self.tr.t("clear_errors"))

        self.reconnect_check.setText(self.tr.t("reconnect_check_lbl"))
        self.reconnect_delay_label.setText(self.tr.t("reconnect_delay_lbl"))
        self.reconnect_max_label.setText(self.tr.t("reconnect_max_lbl"))
        self.empty_ch_action_label.setText(self.tr.t("empty_ch_action_lbl"))
        self.empty_ch_timeout_label.setText(self.tr.t("empty_ch_timeout_lbl"))
        self.empty_ch_hint_label.setText(self.tr.t("empty_ch_hint"))
        self.web_enable_check.setText(self.tr.t("web_enable"))
        self.web_open_btn.setText(self.tr.t("web_open_btn"))
        self.web_port_label.setText(self.tr.t("web_port_lbl"))
        self.web_pin_label.setText(self.tr.t("web_pin_lbl"))
        self.web_pin_input.setPlaceholderText(self.tr.t("web_pin_ph"))
        self.web_pin_input.setToolTip(self.tr.t("web_pin_tip"))

        self.autoplay_mode.blockSignals(True)
        self.autoplay_mode.clear()
        self.autoplay_mode.addItems([self.tr.t("shuffle"), self.tr.t("sequential")])
        self.autoplay_mode.setCurrentIndex(0 if self.config.autoplay_mode == "shuffle" else 1)
        self.autoplay_mode.blockSignals(False)

        cur_ec = self.empty_ch_action_combo.currentIndex()
        self.empty_ch_action_combo.blockSignals(True)
        self.empty_ch_action_combo.clear()
        self.empty_ch_action_combo.addItems(self._empty_channel_combo_labels())
        self.empty_ch_action_combo.setCurrentIndex(max(0, cur_ec))
        self.empty_ch_action_combo.blockSignals(False)

        self.follow_mode_label.setText(self.tr.t("follow_mode_lbl"))
        cur_fm = self.follow_mode_combo.currentIndex()
        self.follow_mode_combo.blockSignals(True)
        self.follow_mode_combo.clear()
        self.follow_mode_combo.addItems(
            [self.tr.t("follow_mode_0"), self.tr.t("follow_mode_1"), self.tr.t("follow_mode_2")]
        )
        self.follow_mode_combo.setCurrentIndex(max(0, cur_fm))
        self.follow_mode_combo.blockSignals(False)
        self.follow_user_id_input.setPlaceholderText(self.tr.t("follow_user_id_ph"))

        if self.server_combo.count() > 0:
            self.server_combo.setItemText(0, self.tr.t("select_server"))
        if self.voice_channel_combo.count() > 0:
            self.voice_channel_combo.setItemText(0, self.tr.t("select_voice_channel"))
        if self.text_channel_combo.count() > 0:
            self.text_channel_combo.setItemText(0, self.tr.t("select_text_channel"))

        if self._tray_show_action:
            self._tray_show_action.setText(self.tr.t("tray_show"))
        if self._tray_pause_action:
            self._tray_pause_action.setText(
                self.tr.t("tray_resume") if self.is_paused else self.tr.t("tray_pause")
            )
        if self._tray_skip_action:
            self._tray_skip_action.setText(self.tr.t("tray_skip"))
        if self._tray_quit_action:
            self._tray_quit_action.setText(self.tr.t("tray_quit"))

        if online and self.config.autoplay_enabled:
            self.autoplay_indicator.setText(self.tr.t("autoplay_status"))
            self.autoplay_indicator.setVisible(True)
        else:
            self.autoplay_indicator.setText("")
            self.autoplay_indicator.setVisible(False)
        self.filter_music_list()
        self._update_folder_status_from_cache()
        self._update_ffmpeg_status_label()
        self.info_text.setHtml(self.get_info_html())

    def _info_commands_table_rows(self) -> str:
        t = self.tr.t

        def ex(*names):
            return ", ".join(f"!{n}" for n in names)

        rows = [
            ("/play", f"!play · {ex('p', 'pl')}", f"{t('info_random_track')} / {t('info_search_track')}"),
            ("/playnext", f"!playnext · {ex('pn', 'next', 'pnx')}", t("info_add_next")),
            ("/prev", f"!prev · {ex('back', 'b')}", t("info_prev")),
            ("/skip", f"!skip · {ex('s', 'n')}", t("info_skip")),
            ("/seek", f"!seek · {ex('sk')}", t("info_seek")),
            ("/loop", f"!loop · {ex('repeat', 'lp')}", t("info_loop")),
            ("/stop", f"!stop · {ex('st', 'leave', 'dc')}", t("info_stop")),
            ("/pause", f"!pause · {ex('pa', 'pau')}", t("info_pause")),
            ("/resume", f"!resume · {ex('res', 'r', 'continue')}", t("info_resume")),
            ("/queue", f"!queue · {ex('q', 'list', 'ls')}", t("info_show_queue")),
            ("/current", f"!current · {ex('now', 'c', 'np')}", t("info_current_track")),
            ("/clear", f"!clear · {ex('cl', 'cq')}", t("info_clear_queue")),
            ("/volume", f"!volume · {ex('vol', 'v')}", t("info_volume")),
            ("/shuffle", f"!shuffle · {ex('sh', 'rand')}", t("info_shuffle_mode")),
            ("/sequential", f"!sequential · {ex('seq', 'order')}", t("info_sequential_mode")),
            ("/autoplay", f"!autoplay · {ex('ap', 'auto')}", t("info_toggle_autoplay")),
            ("/delete", f"!delete · {ex('del', 'remove', 'rm')}", t("info_delete_track_short")),
            ("/help", f"!help · {ex('h', 'commands', '?')}", t("info_cmd_help_desc")),
        ]
        html_rows = []
        for idx, (sl, pr, d) in enumerate(rows):
            bg = "#303030" if idx % 2 == 0 else "#2a2a2a"
            html_rows.append(
                f"<tr style='background:{bg};'>"
                f"<td style='padding:6px 10px; font-family:Consolas,monospace; color:#64B5F6;'>{sl}</td>"
                f"<td style='padding:6px 10px; font-family:Consolas,monospace; color:#e0e0e0;'>{pr}</td>"
                f"<td style='padding:6px 10px; color:#d0d0d0;'>{d}</td>"
                f"</tr>"
            )
        return "".join(html_rows)

    def get_info_html(self) -> str:
        return f"""
        <style>
            body {{ font-family: 'Segoe UI', sans-serif; color: #e2e2e2; line-height: 1.48; font-size: 13px; }}
            h2 {{ color: #2196F3; margin-bottom: 2px; }}
            h3 {{ color: #64B5F6; margin-top: 16px; margin-bottom: 6px; }}
            .app-version {{ color: #9a9a9a; font-size: 12px; margin: 0 0 12px 0; }}
            .tips {{ background: #333333; padding: 12px 14px; border-left: 3px solid #2196F3; border-radius: 6px; margin: 8px 0; }}
            .perm-col {{ margin: 12px 0 6px 0; color: #90CAF9; font-size: 13px; }}
            ul.perm-list {{ margin: 0 0 4px 0; padding-left: 22px; }}
            ul.perm-list li {{ margin: 5px 0; }}
            code {{ font-family: Consolas, monospace; background-color: #3e3e3e; color: #90CAF9; font-size: 12px; }}
            .instr-step {{ margin: 8px 0; line-height: 1.48; }}
            a {{ color: #64B5F6; text-decoration: none; }}
            a:hover {{ text-decoration: underline; }}
        </style>
        <h2>{self.tr.t('info_title')}</h2>
        <p class='app-version'><b>{self.tr.t('version')} {APP_VERSION}</b></p>
        <h3>{self.tr.t('info_commands_intro_title')}</h3>
        <div class='tips'><p>{self.tr.t('info_commands_intro_body')}</p></div>
        <h3>{self.tr.t('commands_title')}</h3>
        <table style='border-collapse: collapse; width: 100%; border: 1px solid #424242;'>
        <tr>
            <th style='background:#383838; padding:8px 10px; text-align:left; color:#90CAF9;'>{self.tr.t('info_cmd_table_col_slash')}</th>
            <th style='background:#383838; padding:8px 10px; text-align:left; color:#90CAF9;'>{self.tr.t('info_cmd_table_col_exclam')}</th>
            <th style='background:#383838; padding:8px 10px; text-align:left; color:#90CAF9;'>{self.tr.t('info_description_col')}</th>
        </tr>
        {self._info_commands_table_rows()}
        </table>
        <h3>{self.tr.t('info_where_title')}</h3>
        <div class='tips'><p>{self.tr.t('info_where_body')}</p></div>
        <h3>{self.tr.t('info_perms_title')}</h3>
        <div class='tips'>
            <p class='instr-step'><b>1.</b> {self.tr.t('info_perms_step1')}</p>
            <p class='instr-step'><b>2.</b> {self.tr.t('info_perms_step2')}</p>
            <p class='instr-step'><b>3.</b> {self.tr.t('info_perms_step3')}</p>
            <p class='instr-step'><b>4.</b> {self.tr.t('info_perms_step4')}</p>
            <p class='perm-col'><b>{self.tr.t('info_perms_col_general')}</b></p>
            <ul class='perm-list'>
                <li><b>View Channels:</b> {self.tr.t('info_perm_view_channels')}</li>
            </ul>
            <p class='perm-col'><b>{self.tr.t('info_perms_col_text')}</b></p>
            <ul class='perm-list'>
                <li><b>Send Messages:</b> {self.tr.t('info_perm_send_messages')}</li>
                <li><b>Embed Links:</b> {self.tr.t('info_perm_embed_links')}</li>
                <li><b>Read Message History:</b> {self.tr.t('info_perm_read_history')}</li>
                <li><b>Use Slash Commands:</b> {self.tr.t('info_perm_slash')}</li>
            </ul>
            <p class='perm-col'><b>{self.tr.t('info_perms_col_voice')}</b></p>
            <ul class='perm-list'>
                <li><b>Connect:</b> {self.tr.t('info_perm_connect')}</li>
                <li><b>Speak:</b> {self.tr.t('info_perm_speak')}</li>
                <li><b>Use Voice Activity:</b> {self.tr.t('info_perm_voice_activity')}</li>
            </ul>
        </div>
        <h3>{self.tr.t('info_roles_title')}</h3>
        <div class='tips'><p>{self.tr.t('info_roles_body')}</p></div>
        <h3>{self.tr.t('how_to_use')}</h3>
        <div class='tips'>
            <p><b>1. {self.tr.t('first_step')}</b><br>{self.tr.t('first_step_desc')}</p>
            <p><b>2. {self.tr.t('second_step')}</b><br>{self.tr.t('second_step_desc')}</p>
            <p><b>3. {self.tr.t('third_step')}</b><br>{self.tr.t('third_step_desc')}</p>
            <p><b>4. {self.tr.t('fourth_step')}</b><br>{self.tr.t('fourth_step_desc')}</p>
        </div>
        <h3>{self.tr.t('formats_title')}</h3>
        <p><b>{self.tr.t('info_formats')}</b> MP3, FLAC, M4A, WAV, OGG, AAC, MP4</p>
        """

    def init_ui(self) -> None:
        self.setWindowTitle(self.tr.t("window_title"))
        self.setMinimumSize(1060, 720)
        self.resize(1160, 860)

        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QHBoxLayout(central_widget)
        main_layout.setContentsMargins(10, 10, 10, 10)
        main_layout.setSpacing(0)

        main_splitter = QSplitter(Qt.Orientation.Horizontal)
        main_splitter.setHandleWidth(8)
        main_splitter.setChildrenCollapsible(False)
        main_layout.addWidget(main_splitter)

        left_card_style = """
            QGroupBox {
                font-weight: 700;
                font-size: 12.5px;
                border: 1px solid #424242;
                border-radius: 8px;
                margin-top: 10px;
                padding: 12px 10px 10px 10px;
                color: #ececec;
                background-color: #313131;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                subcontrol-position: top left;
                left: 12px;
                top: 0px;
                padding: 0 6px;
                color: #90CAF9;
            }
        """

        # ═════════════════════════════════════════════════════════════
        #  ЛЕВАЯ ПАНЕЛЬ (Плеер, статус, кнопки, события)
        # ═════════════════════════════════════════════════════════════
        left_panel = QWidget()
        left_panel.setMinimumWidth(365)
        left_panel.setMaximumWidth(440)
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 6, 0)
        left_layout.setSpacing(8)

        # 1. Карточка «Сейчас играет» со встроенной иконочной панелью плеера
        self.now_playing_group = QGroupBox(self.tr.t("now_playing_group"))
        self.now_playing_group.setStyleSheet(left_card_style)

        now_playing_layout = QHBoxLayout()
        now_playing_layout.setSpacing(12)

        self.cover_label = QLabel()
        self.cover_label.setFixedSize(88, 88)
        self.cover_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cover_label.setStyleSheet(
            """
            QLabel {
                border: 1px solid #2196F3;
                border-radius: 10px;
                background-color: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1,
                                                stop: 0 #262626, stop: 1 #363636);
            }
            """
        )
        self.cover_label.setPixmap(vector_pixmap("music_disc", 40, "#5c8ec4"))
        self.cover_label.installEventFilter(self)
        now_playing_layout.addWidget(self.cover_label, 0, Qt.AlignmentFlag.AlignTop)

        track_info_layout = QVBoxLayout()
        track_info_layout.setSpacing(5)
        track_info_layout.setContentsMargins(0, 0, 0, 0)

        self.now_playing_label = QLabel(self._placeholder_not_playing_text())
        self.now_playing_label.setMinimumHeight(44)
        self.now_playing_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.now_playing_label.setStyleSheet(
            """
            QLabel {
                font-weight: 700;
                font-size: 13.5px;
                color: #42A5F5;
                padding: 5px 10px;
                background-color: rgba(33, 150, 243, 0.11);
                border-left: 3px solid #2196F3;
                border-radius: 5px;
            }
            """
        )
        self.now_playing_label.setWordWrap(True)
        self.now_playing_label.installEventFilter(self)
        track_info_layout.addWidget(self.now_playing_label)
        track_info_layout.addStretch(1)

        self.progress_bar = SeekProgressBar()
        self.progress_bar.seek_preview.connect(self._on_seek_preview)
        self.progress_bar.seek_requested.connect(self._on_seek_requested)
        track_info_layout.addWidget(self.progress_bar)

        time_display_layout = QHBoxLayout()
        time_display_layout.setContentsMargins(0, 0, 0, 0)
        time_display_layout.setSpacing(5)

        self.time_elapsed_label = QLabel(self.tr.t("time_elapsed"))
        self.time_elapsed_label.setStyleSheet("font-size: 11px; color: #9a9a9a;")
        time_display_layout.addWidget(self.time_elapsed_label)

        self.current_time_label = QLabel("0:00")
        self.current_time_label.setStyleSheet(
            "font-size: 12px; font-family: Consolas, monospace; color: #42A5F5; font-weight: 700;"
        )
        time_display_layout.addWidget(self.current_time_label)
        time_display_layout.addStretch()

        self.time_total_label = QLabel(self.tr.t("time_total"))
        self.time_total_label.setStyleSheet("font-size: 11px; color: #9a9a9a;")
        time_display_layout.addWidget(self.time_total_label)

        self.total_time_label = QLabel("0:00")
        self.total_time_label.setStyleSheet(
            "font-size: 12px; font-family: Consolas, monospace; color: #b8b8b8; font-weight: 600;"
        )
        time_display_layout.addWidget(self.total_time_label)
        track_info_layout.addLayout(time_display_layout)

        now_playing_layout.addLayout(track_info_layout, 1)

        player_sep = QFrame()
        player_sep.setFrameShape(QFrame.Shape.HLine)
        player_sep.setStyleSheet("background-color: #3f3f3f; max-height: 1px; margin: 2px 0;")

        transport_bar = QHBoxLayout()
        transport_bar.setContentsMargins(0, 2, 0, 0)
        transport_bar.setSpacing(5)

        self.bot_control_btn = IconTransportButton(
            "power", width=35, height=34, icon_px=16, color="#00802b", hover_color="#00a838"
        )
        self.bot_control_btn.setToolTip(self.tr.t("start"))
        self.bot_control_btn.clicked.connect(self.toggle_bot)
        transport_bar.addWidget(self.bot_control_btn)

        self.prev_btn = IconTransportButton(
            "prev", width=34, height=34, icon_px=16, color="#3c3c3c", hover_color="#0961aa"
        )
        self.prev_btn.setToolTip(self.tr.t("prev"))
        self.prev_btn.setEnabled(False)
        self.prev_btn.clicked.connect(self.prev_track)
        transport_bar.addWidget(self.prev_btn)

        self.playback_control_btn = IconTransportButton(
            "pause", width=40, height=34, icon_px=17, color="#0961aa", hover_color="#1e88e5"
        )
        self.playback_control_btn.setToolTip(self.tr.t("pause"))
        self.playback_control_btn.setEnabled(False)
        self.playback_control_btn.clicked.connect(self.toggle_playback)
        transport_bar.addWidget(self.playback_control_btn)

        self.skip_btn = IconTransportButton(
            "skip", width=34, height=34, icon_px=16, color="#3c3c3c", hover_color="#0961aa"
        )
        self.skip_btn.setToolTip(self.tr.t("skip"))
        self.skip_btn.setEnabled(False)
        self.skip_btn.clicked.connect(self.skip_track)
        transport_bar.addWidget(self.skip_btn)

        self.loop_btn = IconTransportButton(
            "repeat", width=34, height=34, icon_px=16, color="#3c3c3c", hover_color="#0961aa"
        )
        self.loop_btn.setEnabled(False)
        self.loop_btn.clicked.connect(self.cycle_loop_mode)
        self._sync_loop_button()
        transport_bar.addWidget(self.loop_btn)

        v_sep = QFrame()
        v_sep.setFrameShape(QFrame.Shape.VLine)
        v_sep.setFixedHeight(22)
        v_sep.setStyleSheet("background-color: #444444; max-width: 1px; margin: 0 3px;")
        transport_bar.addWidget(v_sep)

        self.mute_btn = QPushButton()
        self.mute_btn.setFixedSize(28, 28)
        self.mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mute_btn.setToolTip(self.tr.t("volume"))
        self.mute_btn.setStyleSheet(
            """
            QPushButton { background: transparent; border: none; border-radius: 6px; padding: 0; }
            QPushButton:hover { background-color: #3d3d3d; }
            QPushButton:pressed { background-color: #4c4c4c; }
            """
        )
        self.mute_btn.clicked.connect(self.toggle_mute)
        transport_bar.addWidget(self.mute_btn)

        self.volume_slider = VolumeSlider()
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(int(round(self.config.volume * 100)))
        self.volume_slider.valueChanged.connect(self.update_volume)
        transport_bar.addWidget(self.volume_slider, 1)

        self.volume_label = QLabel(f"{int(round(self.config.volume * 100))}%")
        self.volume_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.volume_label.setStyleSheet(
            "color: #42A5F5; font-size: 12px; font-weight: 700; font-family: Consolas, monospace; background: transparent;"
        )
        self.volume_label.setMinimumWidth(36)
        transport_bar.addWidget(self.volume_label)
        self._sync_volume_icon(int(round(self.config.volume * 100)))

        np_vbox = QVBoxLayout()
        np_vbox.setSpacing(8)
        np_vbox.setContentsMargins(2, 2, 2, 2)
        np_vbox.addLayout(now_playing_layout)
        np_vbox.addWidget(self.spectrum_widget)
        np_vbox.addWidget(player_sep)
        np_vbox.addLayout(transport_bar)
        self.now_playing_group.setLayout(np_vbox)
        left_layout.addWidget(self.now_playing_group)

        # 2. Строка статуса (векторный индикатор без рамок на вложенных виджетах)
        status_frame = QFrame()
        status_frame.setObjectName("statusFrame")
        status_frame.setFixedHeight(36)
        status_frame.setStyleSheet(
            """
            QFrame#statusFrame {
                background-color: #313131;
                border: 1px solid #424242;
                border-radius: 7px;
            }
            """
        )
        status_layout = QHBoxLayout(status_frame)
        status_layout.setContentsMargins(12, 4, 12, 4)
        status_layout.setSpacing(8)

        self.status_light = QLabel()
        self.status_light.setFixedSize(10, 10)
        self.status_light.setPixmap(_status_dot_pixmap("#ff6b6b"))
        self.status_light.setStyleSheet("border: none; background: transparent;")
        status_layout.addWidget(self.status_light)

        self.status_text = QLabel(self.tr.t("bot_stopped_status"))
        self.status_text.setStyleSheet(
            "font-weight: 700; font-size: 12.5px; color: #ececec; border: none; background: transparent;"
        )
        status_layout.addWidget(self.status_text)

        self.bot_name_label = QLabel("")
        self.bot_name_label.setStyleSheet(
            """
            QLabel {
                font-size: 11.5px;
                font-weight: 600;
                color: #90CAF9;
                background-color: rgba(33, 150, 243, 0.14);
                border: 1px solid rgba(33, 150, 243, 0.35);
                border-radius: 9px;
                padding: 1px 8px;
            }
            """
        )
        self.bot_name_label.setVisible(False)
        status_layout.addWidget(self.bot_name_label)

        status_layout.addStretch()

        self.autoplay_indicator = QLabel("")
        self.autoplay_indicator.setStyleSheet(
            """
            QLabel {
                color: #c8e6c9;
                background-color: rgba(76, 175, 80, 0.16);
                border: 1px solid rgba(76, 175, 80, 0.35);
                border-radius: 9px;
                font-size: 11px;
                font-weight: 700;
                padding: 1px 8px;
            }
            """
        )
        self.autoplay_indicator.setVisible(False)
        status_layout.addWidget(self.autoplay_indicator)
        left_layout.addWidget(status_frame)

        # 4. Карточка «События» (растягивается на всю оставшуюся высоту)
        self.logs_group = QGroupBox(self.tr.t("events"))
        self.logs_group.setStyleSheet(left_card_style)
        logs_layout = QVBoxLayout()
        logs_layout.setContentsMargins(2, 2, 2, 2)
        self.logs_text = QTextEdit()
        self.logs_text.setReadOnly(True)
        self.logs_text.document().setMaximumBlockCount(2000)
        self.logs_text.setMinimumHeight(140)
        self.logs_text.setFont(QFont("Consolas", 9))
        self.logs_text.setStyleSheet(
            """
            QTextEdit {
                background-color: #252525;
                color: #dddddd;
                border: 1px solid #3d3d3d;
                border-radius: 6px;
                padding: 6px;
            }
            """
        )
        logs_layout.addWidget(self.logs_text)
        self.logs_group.setLayout(logs_layout)
        left_layout.addWidget(self.logs_group, 1)

        # ═════════════════════════════════════════════════════════════
        #  ПРАВАЯ ПАНЕЛЬ (Вкладки Музыка, Настройки, Инфо, Ошибки)
        # ═════════════════════════════════════════════════════════════
        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(6, 0, 0, 0)
        right_layout.setSpacing(0)

        self.tabs = QTabWidget()
        self.tabs.setIconSize(icon_size(15))
        self.tabs.setStyleSheet(
            """
            QTabWidget::pane {
                border: 1px solid #424242;
                border-radius: 6px;
                border-top-left-radius: 0px;
                background-color: #2b2b2b;
            }
            QTabBar::tab {
                background-color: #353535;
                color: #bdbdbd;
                font-size: 13px;
                font-weight: 600;
                padding: 8px 14px;
                border: 1px solid #424242;
                border-bottom: none;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
                margin-right: 3px;
            }
            QTabBar::tab:selected {
                background-color: #2b2b2b;
                color: #ffffff;
                border-top: 2px solid #2196F3;
            }
            QTabBar::tab:hover:!selected {
                background-color: #3f3f3f;
                color: #ececec;
            }
            """
        )

        # ── Вкладка «Музыка» ─────────────────────────────────────────────
        music_tab = QWidget()
        music_layout = QVBoxLayout(music_tab)
        music_layout.setSpacing(8)
        music_layout.setContentsMargins(10, 10, 10, 8)

        search_layout = QHBoxLayout()
        search_layout.setSpacing(8)
        self.search_label = QLabel(self.tr.t("search"))
        self.search_label.setStyleSheet("color: #e0e0e0; font-size: 13px; font-weight: 600;")
        search_layout.addWidget(self.search_label)

        self.search_input = QLineEdit()
        self.search_input.addAction(
            vector_icon("search", 15, "#9e9e9e"), QLineEdit.ActionPosition.LeadingPosition
        )
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setFixedHeight(32)
        self.search_input.setPlaceholderText(self.tr.t("search_placeholder"))
        self.search_input.setStyleSheet(
            """
            QLineEdit {
                background-color: #383838;
                color: #f0f0f0;
                border: 1px solid #525252;
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 13px;
            }
            QLineEdit:focus { border: 1px solid #2196F3; background-color: #3d3d3d; }
            """
        )
        self.search_input.textChanged.connect(self.filter_music_list)
        search_layout.addWidget(self.search_input, 1)

        self.refresh_btn = SpinningRefreshButton(
            size=32, icon_px=16, color="#3c3c3c", hover_color="#4c4c4c", radius=6
        )
        self.refresh_btn.setToolTip(self.tr.t("refresh"))
        self.refresh_btn.clicked.connect(lambda: self.refresh_music_list(force=True))
        search_layout.addWidget(self.refresh_btn)
        music_layout.addLayout(search_layout)

        self.music_wallpaper_widget = MusicWallpaperWidget()
        self.music_list = QueueListWidget(self.music_wallpaper_widget)
        self.music_list.setUniformItemSizes(True)
        self.music_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.music_list.itemDoubleClicked.connect(self.play_selected)
        self.music_list.itemSelectionChanged.connect(self._update_music_stats_label)
        self.music_list.delete_pressed.connect(self.delete_selected_music_items)
        self.music_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.music_list.customContextMenuRequested.connect(self.show_context_menu)
        _mw_layout = QVBoxLayout(self.music_wallpaper_widget)
        _mw_layout.setContentsMargins(0, 0, 0, 0)
        _mw_layout.addWidget(self.music_list)
        music_layout.addWidget(self.music_wallpaper_widget, 1)
        self.update_music_wallpaper_appearance()

        self.music_stats = QLabel(self.tr.t("total_files").format(0))
        self.music_stats.setStyleSheet("color: #9e9e9e; font-size: 12px; padding: 2px 4px;")
        music_layout.addWidget(self.music_stats)
        self.tabs.addTab(music_tab, vector_icon("music", 15, "#64B5F6"), self.tr.t("music_tab"))

        # ── Вкладка «Очередь» ────────────────────────────────────────────
        queue_tab = QWidget()
        queue_layout = QVBoxLayout(queue_tab)
        queue_layout.setSpacing(8)
        queue_layout.setContentsMargins(10, 10, 10, 8)

        queue_toolbar = QHBoxLayout()
        queue_toolbar.setSpacing(8)

        self.queue_user_badge = QLabel(self.tr.t("queue_user_pill").format(0))
        self.queue_user_badge.setStyleSheet(
            """
            QLabel {
                color: #90CAF9;
                background-color: rgba(33, 150, 243, 0.14);
                border: 1px solid rgba(33, 150, 243, 0.35);
                border-radius: 10px;
                font-size: 12px;
                font-weight: 700;
                padding: 3px 10px;
            }
            """
        )
        queue_toolbar.addWidget(self.queue_user_badge)

        self.queue_auto_badge = QLabel(self.tr.t("queue_auto_off_pill"))
        self.queue_auto_badge.setStyleSheet(
            """
            QLabel {
                color: #b0b0b0;
                background-color: #363636;
                border: 1px solid #4c4c4c;
                border-radius: 10px;
                font-size: 12px;
                font-weight: 600;
                padding: 3px 10px;
            }
            """
        )
        queue_toolbar.addWidget(self.queue_auto_badge)
        queue_toolbar.addStretch(1)

        self.queue_next_btn = ModernButton(
            self.tr.t("queue_btn_next"), color="#0961aa", hover_color="#1e88e5", height=30, icon_name="play_next"
        )
        self.queue_next_btn.setEnabled(False)
        self.queue_next_btn.clicked.connect(self.move_selected_queue_item_next)
        queue_toolbar.addWidget(self.queue_next_btn)

        self.queue_remove_btn = ModernButton(
            self.tr.t("queue_btn_remove"), color="#3c3c3c", hover_color="#4c4c4c", height=30, icon_name="x"
        )
        self.queue_remove_btn.setEnabled(False)
        self.queue_remove_btn.clicked.connect(self.remove_selected_queue_item)
        queue_toolbar.addWidget(self.queue_remove_btn)

        self.queue_clear_btn = ModernButton(
            self.tr.t("queue_btn_clear"), color="#3c3c3c", hover_color="#4c4c4c", height=30, icon_name="trash"
        )
        self.queue_clear_btn.setEnabled(False)
        self.queue_clear_btn.clicked.connect(self.clear_queue)
        queue_toolbar.addWidget(self.queue_clear_btn)
        queue_layout.addLayout(queue_toolbar)

        self.queue_list = QueueListWidget()
        self.queue_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.queue_list.setStyleSheet(
            """
            QListWidget {
                background-color: #262626;
                color: #ececec;
                border: 1px solid #444444;
                border-radius: 6px;
                font-size: 13px;
                padding: 4px;
                outline: none;
            }
            QListWidget::item {
                padding: 6px 10px;
                border-radius: 4px;
            }
            QListWidget::item:selected {
                background-color: #0961aa;
                color: #ffffff;
            }
            QListWidget::item:hover:!selected {
                background-color: #343434;
            }
            """
        )
        self.queue_list.itemSelectionChanged.connect(self._on_queue_selection_changed)
        self.queue_list.itemDoubleClicked.connect(self.play_selected_queue_item_now)
        self.queue_list.delete_pressed.connect(self.remove_selected_queue_item)
        self.queue_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.queue_list.customContextMenuRequested.connect(self.show_queue_context_menu)
        queue_layout.addWidget(self.queue_list, 1)

        self.queue_footer_label = QLabel(self.tr.t("queue_footer_hint"))
        self.queue_footer_label.setStyleSheet("color: #9e9e9e; font-size: 12px; padding: 2px 4px;")
        queue_layout.addWidget(self.queue_footer_label)
        self.tabs.addTab(queue_tab, vector_icon("queue", 15, "#64B5F6"), self.tr.t("queue_tab"))
        self._render_queue_snapshot(None)

        # ── Вкладка «Настройки» ──────────────────────────────────────────
        settings_tab = QWidget()
        settings_layout = QVBoxLayout(settings_tab)
        settings_layout.setContentsMargins(0, 0, 0, 0)

        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll_area.setStyleSheet("QScrollArea { border: none; background-color: #2b2b2b; }")
        scroll_widget = QWidget()
        scroll_widget.setObjectName("settingsScrollContent")
        scroll_widget.setStyleSheet("QWidget#settingsScrollContent { background-color: #2b2b2b; }")
        scroll_layout = QVBoxLayout(scroll_widget)
        scroll_layout.setSpacing(6)
        scroll_layout.setContentsMargins(10, 6, 10, 8)

        _group_style = """
            QGroupBox {
                font-weight: 700;
                font-size: 12.5px;
                border: 1px solid #444444;
                border-radius: 8px;
                margin-top: 8px;
                padding: 9px 10px 8px 10px;
                color: #ececec;
                background-color: #313131;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                subcontrol-position: top left;
                left: 12px;
                top: 0px;
                padding: 0 6px;
                color: #64B5F6;
            }
        """
        _combo_style = """
            QComboBox {
                background-color: #3c3c3c;
                color: #f0f0f0;
                border: 1px solid #525252;
                border-radius: 5px;
                padding: 2px 24px 2px 8px;
                font-size: 12.5px;
            }
            QComboBox:hover { border-color: #6b6b6b; }
            QComboBox:focus { border-color: #2196F3; }
            QComboBox::drop-down { border: none; width: 22px; background: transparent; }
            QComboBox::down-arrow { image: none; width: 0px; height: 0px; border: none; }
            QComboBox:disabled { background-color: #2a2a2a; color: #686868; border-color: #3c3c3c; }
            QComboBox QAbstractItemView {
                background-color: #363636;
                color: #f0f0f0;
                border: 1px solid #555555;
                selection-background-color: #0961aa;
                selection-color: #ffffff;
                padding: 4px;
                outline: none;
            }
        """
        _path_lbl_style = """
            QLabel {
                background-color: #3a3a3a;
                color: #e6e6e6;
                border: 1px solid #525252;
                border-radius: 5px;
                padding: 2px 8px;
                font-size: 12px;
            }
            QLabel:hover {
                border-color: #2196F3;
                background-color: #404040;
            }
        """
        _input_style = """
            QLineEdit {
                background-color: #3c3c3c;
                color: #f2f2f2;
                border: 1px solid #525252;
                border-radius: 5px;
                padding: 2px 8px;
                font-size: 12.5px;
            }
            QLineEdit:hover { border-color: #6b6b6b; }
            QLineEdit:focus { border-color: #2196F3; background-color: #404040; }
            QLineEdit:disabled { background-color: #2a2a2a; color: #686868; border-color: #3c3c3c; }
        """
        _cb_set = """
            QCheckBox {
                color: #e6e6e6;
                font-size: 12.5px;
                spacing: 7px;
                background: transparent;
            }
            QCheckBox::indicator {
                width: 15px;
                height: 15px;
                border: 1px solid #606060;
                border-radius: 4px;
                background-color: #3a3a3a;
            }
            QCheckBox::indicator:hover {
                border-color: #2196F3;
            }
            QCheckBox::indicator:checked {
                background-color: #2196F3;
                border-color: #2196F3;
            }
        """
        _lbl_style = "color: #dcdcdc; font-size: 12.5px; background: transparent;"
        _set_la = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

        # --- 1) Группа: Интерфейс, оформление и Web ---
        self.settings_group_ui = QGroupBox(self.tr.t("settings_cat_ui_web"))
        self.settings_group_ui.setStyleSheet(_group_style)
        lay_ui = QVBoxLayout()
        lay_ui.setSpacing(5)
        lay_ui.setContentsMargins(2, 1, 2, 1)

        if_row = QHBoxLayout()
        if_row.setSpacing(8)
        self.language_label = QLabel(self.tr.t("language"))
        self.language_label.setStyleSheet(_lbl_style)
        self.language_label.setFixedWidth(LABEL_COL_W)
        self.language_label.setAlignment(_set_la)
        if_row.addWidget(self.language_label)
        self.language_combo = StyledComboBox()
        self.language_combo.addItems(["Русский", "English"])
        self.language_combo.setCurrentIndex(0 if self.config.language == "ru" else 1)
        self.language_combo.currentIndexChanged.connect(self.on_language_changed)
        self.language_combo.setStyleSheet(_combo_style)
        _compact_settings_combo(self.language_combo, min_w=120)
        if_row.addWidget(self.language_combo)
        if_row.addSpacing(14)
        self.autostart_check = StyledCheckBox(self.tr.t("autostart"))
        self.autostart_check.stateChanged.connect(self.on_setting_changed)
        self.autostart_check.setStyleSheet(_cb_set)
        if_row.addWidget(self.autostart_check)
        if_row.addStretch()
        self.settings_version_label = QLabel(f"{self.tr.t('version')} {APP_VERSION}")
        self.settings_version_label.setStyleSheet(
            "color: #90CAF9; font-size: 11.5px; font-weight: 600; "
            "background-color: rgba(33, 150, 243, 0.12); border: 1px solid rgba(33, 150, 243, 0.3); "
            "border-radius: 5px; padding: 3px 8px;"
        )
        if_row.addWidget(self.settings_version_label)
        lay_ui.addLayout(if_row)

        ui_chk_row = QHBoxLayout()
        ui_chk_row.setSpacing(18)
        self.show_album_art_check = StyledCheckBox(self.tr.t("show_album_art"))
        self.show_album_art_check.setChecked(self.config.show_album_art)
        self.show_album_art_check.stateChanged.connect(self.on_setting_changed)
        self.show_album_art_check.setStyleSheet(_cb_set)
        ui_chk_row.addWidget(self.show_album_art_check)
        self.wallpaper_enable_check = StyledCheckBox(self.tr.t("enable_wallpaper"))
        self.wallpaper_enable_check.setChecked(self.config.wallpaper_enabled)
        self.wallpaper_enable_check.stateChanged.connect(self.on_setting_changed)
        self.wallpaper_enable_check.stateChanged.connect(lambda *_: self.update_music_wallpaper_appearance())
        self.wallpaper_enable_check.setStyleSheet(_cb_set)
        ui_chk_row.addWidget(self.wallpaper_enable_check)
        self.web_wallpaper_enable_check = StyledCheckBox(self.tr.t("enable_web_wallpaper"))
        self.web_wallpaper_enable_check.setChecked(self.config.web_wallpaper_enabled)
        self.web_wallpaper_enable_check.stateChanged.connect(self.on_setting_changed)
        self.web_wallpaper_enable_check.setStyleSheet(_cb_set)
        ui_chk_row.addWidget(self.web_wallpaper_enable_check)
        ui_chk_row.addStretch(1)
        lay_ui.addLayout(ui_chk_row)

        wall_row = QHBoxLayout()
        wall_row.setSpacing(8)
        self.wallpaper_file_label = QLabel(self.tr.t("wallpaper_file"))
        self.wallpaper_file_label.setStyleSheet(_lbl_style)
        self.wallpaper_file_label.setFixedWidth(LABEL_COL_W)
        self.wallpaper_file_label.setAlignment(_set_la)
        wall_row.addWidget(self.wallpaper_file_label)
        self.wallpaper_path_display = ClickablePathLabel()
        self.wallpaper_path_display.setText(self.config.wallpaper_path or "")
        self.wallpaper_path_display.clicked.connect(self.open_wallpaper_path_from_settings)
        self.wallpaper_path_display.setStyleSheet(_path_lbl_style)
        wall_row.addWidget(self.wallpaper_path_display, 1)
        self.wallpaper_browse_btn = ModernButton(self.tr.t("browse"), icon_name="folder")
        self.wallpaper_browse_btn.setFixedWidth(ACTION_BTN_W)
        self.wallpaper_browse_btn.clicked.connect(self.browse_wallpaper)
        wall_row.addWidget(self.wallpaper_browse_btn)
        lay_ui.addLayout(wall_row)
        self.wallpaper_path_display.set_tooltip_hint(self.tr.t("wallpaper_open_tooltip"))

        web_row = QHBoxLayout()
        web_row.setSpacing(8)
        self.web_enable_check = StyledCheckBox(self.tr.t("web_enable"))
        self.web_enable_check.setChecked(self.config.web_enabled)
        self.web_enable_check.stateChanged.connect(self.on_setting_changed)
        self.web_enable_check.setStyleSheet(_cb_set)
        web_row.addWidget(self.web_enable_check)
        web_row.addStretch(1)
        self.web_pin_label = QLabel(self.tr.t("web_pin_lbl"))
        self.web_pin_label.setStyleSheet(_lbl_style)
        web_row.addWidget(self.web_pin_label)
        self.web_pin_input = QLineEdit(self.config.web_pin)
        self.web_pin_input.setFixedSize(84, CONTROL_H)
        self.web_pin_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.web_pin_input.setPlaceholderText(self.tr.t("web_pin_ph"))
        self.web_pin_input.setToolTip(self.tr.t("web_pin_tip"))
        self.web_pin_input.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        self.web_pin_input.textChanged.connect(self.on_setting_changed)
        self.web_pin_input.setStyleSheet(_input_style)
        web_row.addWidget(self.web_pin_input)
        self.web_port_label = QLabel(self.tr.t("web_port_lbl"))
        self.web_port_label.setStyleSheet(_lbl_style)
        web_row.addWidget(self.web_port_label)
        self.web_port_input = QLineEdit(str(self.config.web_port))
        self.web_port_input.setFixedSize(64, CONTROL_H)
        self.web_port_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.web_port_input.textChanged.connect(self.on_setting_changed)
        self.web_port_input.setStyleSheet(_input_style)
        web_row.addWidget(self.web_port_input)
        self.web_open_btn = ModernButton(self.tr.t("web_open_btn"), icon_name="external_link")
        self.web_open_btn.setFixedWidth(ACTION_BTN_W)
        self.web_open_btn.clicked.connect(self.open_web_interface)
        web_row.addWidget(self.web_open_btn)
        lay_ui.addLayout(web_row)

        web_wall_row = QHBoxLayout()
        web_wall_row.setSpacing(8)
        self.web_wallpaper_file_label = QLabel(self.tr.t("web_wallpaper_file"))
        self.web_wallpaper_file_label.setStyleSheet(_lbl_style)
        self.web_wallpaper_file_label.setFixedWidth(LABEL_COL_W)
        self.web_wallpaper_file_label.setAlignment(_set_la)
        web_wall_row.addWidget(self.web_wallpaper_file_label)
        self.web_wallpaper_path_display = ClickablePathLabel()
        self.web_wallpaper_path_display.setText(self.config.web_wallpaper_path or "")
        self.web_wallpaper_path_display.clicked.connect(self.open_web_wallpaper_path_from_settings)
        self.web_wallpaper_path_display.setStyleSheet(_path_lbl_style)
        web_wall_row.addWidget(self.web_wallpaper_path_display, 1)
        self.web_wallpaper_browse_btn = ModernButton(self.tr.t("browse"), icon_name="folder")
        self.web_wallpaper_browse_btn.setFixedWidth(ACTION_BTN_W)
        self.web_wallpaper_browse_btn.clicked.connect(self.browse_web_wallpaper)
        web_wall_row.addWidget(self.web_wallpaper_browse_btn)
        lay_ui.addLayout(web_wall_row)
        self.web_wallpaper_path_display.set_tooltip_hint(self.tr.t("web_wallpaper_open_tooltip"))

        self.settings_group_ui.setLayout(lay_ui)
        scroll_layout.addWidget(self.settings_group_ui)
        self.update_music_wallpaper_appearance()

        # --- 2) Группа: Плеер (папка, FFmpeg, автоплейлист, нормализация) ---
        self.settings_group_library = QGroupBox(self.tr.t("settings_cat_library"))
        self.settings_group_library.setStyleSheet(_group_style)
        lay_lib = QVBoxLayout()
        lay_lib.setSpacing(5)
        lay_lib.setContentsMargins(2, 1, 2, 1)

        mf_row = QHBoxLayout()
        mf_row.setSpacing(8)
        self.music_folder_label = QLabel(self.tr.t("music_folder"))
        self.music_folder_label.setStyleSheet(_lbl_style)
        self.music_folder_label.setFixedWidth(LABEL_COL_W)
        self.music_folder_label.setAlignment(_set_la)
        mf_row.addWidget(self.music_folder_label)
        self.music_folder_display = ClickablePathLabel()
        self.music_folder_display.clicked.connect(self.open_music_folder_from_settings)
        self.music_folder_display.setStyleSheet(_path_lbl_style)
        mf_row.addWidget(self.music_folder_display, 1)

        self.folder_status = QLabel(self.tr.t("folder_not_selected"))
        self.folder_status.setStyleSheet("color: #9e9e9e; font-size: 11.5px; background: transparent;")
        mf_row.addWidget(self.folder_status)

        self.browse_btn = ModernButton(self.tr.t("browse"), icon_name="folder")
        self.browse_btn.setFixedWidth(ACTION_BTN_W)
        self.browse_btn.clicked.connect(self.browse_music_folder)
        mf_row.addWidget(self.browse_btn)
        lay_lib.addLayout(mf_row)
        self.music_folder_display.set_tooltip_hint(self.tr.t("music_folder_open_tooltip"))

        ff_row = QHBoxLayout()
        ff_row.setSpacing(8)
        self.ffmpeg_label = QLabel(self.tr.t("ffmpeg"))
        self.ffmpeg_label.setStyleSheet(_lbl_style)
        self.ffmpeg_label.setFixedWidth(LABEL_COL_W)
        self.ffmpeg_label.setAlignment(_set_la)
        ff_row.addWidget(self.ffmpeg_label)
        self.ffmpeg_display = ClickablePathLabel()
        self.ffmpeg_display.setText(self.config.ffmpeg_path or "ffmpeg")
        self.ffmpeg_display.clicked.connect(self.open_ffmpeg_path_from_settings)
        self.ffmpeg_display.setStyleSheet(_path_lbl_style)
        ff_row.addWidget(self.ffmpeg_display, 1)

        self.ffmpeg_ok_badge = QLabel()
        self.ffmpeg_ok_badge.setPixmap(vector_pixmap("check", 16, "#66bb6a"))
        self.ffmpeg_ok_badge.setFixedSize(18, 18)
        self.ffmpeg_ok_badge.setStyleSheet("background: transparent; border: none;")
        self.ffmpeg_ok_badge.setVisible(False)
        ff_row.addWidget(self.ffmpeg_ok_badge)

        self.ffmpeg_auto_btn = ModernButton(self.tr.t("ffmpeg_auto_btn"), icon_name="wand")
        self.ffmpeg_auto_btn.setFixedWidth(72)
        self.ffmpeg_auto_btn.clicked.connect(self.autodetect_ffmpeg)
        ff_row.addWidget(self.ffmpeg_auto_btn)
        self.ffmpeg_browse_btn = ModernButton(self.tr.t("browse"), icon_name="folder")
        self.ffmpeg_browse_btn.setFixedWidth(ACTION_BTN_W)
        self.ffmpeg_browse_btn.clicked.connect(self.browse_ffmpeg)
        ff_row.addWidget(self.ffmpeg_browse_btn)
        lay_lib.addLayout(ff_row)
        self.ffmpeg_display.set_tooltip_hint(self.tr.t("ffmpeg_open_tooltip"))

        self.ffmpeg_status_label = QLabel("")
        self.ffmpeg_status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.ffmpeg_status_label.setStyleSheet(
            f"color: #ff7070; font-size: 11px; margin-left: {LABEL_COL_W + 8}px; background: transparent;"
        )
        self.ffmpeg_status_label.setVisible(False)
        lay_lib.addWidget(self.ffmpeg_status_label)
        self._update_ffmpeg_status_label()

        _sep_pb = QFrame()
        _sep_pb.setFrameShape(QFrame.Shape.HLine)
        _sep_pb.setStyleSheet("background-color: #424242; max-height: 1px; margin: 2px 0;")
        lay_lib.addWidget(_sep_pb)

        pb_chk = QHBoxLayout()
        pb_chk.setSpacing(16)
        self.autoplay_check = StyledCheckBox(self.tr.t("enable_autoplay"))
        self.autoplay_check.setChecked(self.config.autoplay_enabled)
        self.autoplay_check.stateChanged.connect(self.on_setting_changed)
        self.autoplay_check.setStyleSheet(_cb_set)
        pb_chk.addWidget(self.autoplay_check)

        self.exclude_repeats_check = StyledCheckBox(self.tr.t("exclude_repeats"))
        self.exclude_repeats_check.setChecked(self.config.exclude_repeats)
        self.exclude_repeats_check.stateChanged.connect(self.on_setting_changed)
        self.exclude_repeats_check.setStyleSheet(_cb_set)
        self.exclude_repeats_check.setToolTip(self.tr.t("exclude_repeats_desc"))
        pb_chk.addWidget(self.exclude_repeats_check)

        self.normalize_audio_check = StyledCheckBox(self.tr.t("normalize_audio"))
        self.normalize_audio_check.setChecked(self.config.normalize_audio)
        self.normalize_audio_check.setToolTip(self.tr.t("normalize_audio_tip"))
        self.normalize_audio_check.stateChanged.connect(self.on_setting_changed)
        self.normalize_audio_check.setStyleSheet(_cb_set)
        pb_chk.addWidget(self.normalize_audio_check)
        pb_chk.addStretch(1)
        lay_lib.addLayout(pb_chk)

        pb_chk2 = QHBoxLayout()
        pb_chk2.setSpacing(14)
        self.restore_session_check = StyledCheckBox(self.tr.t("restore_session"))
        self.restore_session_check.setChecked(self.config.restore_session)
        self.restore_session_check.setToolTip(self.tr.t("restore_session_tip"))
        self.restore_session_check.stateChanged.connect(self.on_setting_changed)
        self.restore_session_check.setStyleSheet(_cb_set)
        pb_chk2.addWidget(self.restore_session_check)
        pb_chk2.addStretch(1)
        lay_lib.addLayout(pb_chk2)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(8)
        self.autoplay_mode_label = QLabel(self.tr.t("autoplay_mode"))
        self.autoplay_mode_label.setStyleSheet(_lbl_style)
        self.autoplay_mode_label.setFixedWidth(LABEL_COL_W)
        self.autoplay_mode_label.setAlignment(_set_la)
        mode_row.addWidget(self.autoplay_mode_label)
        self.autoplay_mode = StyledComboBox()
        self.autoplay_mode.addItems([self.tr.t("shuffle"), self.tr.t("sequential")])
        self.autoplay_mode.currentTextChanged.connect(self.on_setting_changed)
        self.autoplay_mode.setStyleSheet(_combo_style)
        _compact_settings_combo(self.autoplay_mode, min_w=160)
        mode_row.addWidget(self.autoplay_mode)
        mode_row.addStretch(1)
        lay_lib.addLayout(mode_row)

        startup_row = QHBoxLayout()
        startup_row.setSpacing(8)
        self.startup_song_label = QLabel(self.tr.t("startup_song_label"))
        self.startup_song_label.setStyleSheet(_lbl_style)
        self.startup_song_label.setFixedWidth(LABEL_COL_W)
        self.startup_song_label.setAlignment(_set_la)
        startup_row.addWidget(self.startup_song_label)
        self.startup_song_path_display = ClickablePathLabel()
        self.startup_song_path_display.setText(self.config.startup_song_path or "")
        self.startup_song_path_display.clicked.connect(self.open_startup_song_path_from_settings)
        self.startup_song_path_display.setStyleSheet(_path_lbl_style)
        startup_row.addWidget(self.startup_song_path_display, 1)
        self.startup_song_browse_btn = ModernButton(self.tr.t("browse"), icon_name="folder")
        self.startup_song_browse_btn.setFixedWidth(ACTION_BTN_W)
        self.startup_song_browse_btn.clicked.connect(self.browse_startup_song)
        startup_row.addWidget(self.startup_song_browse_btn)
        lay_lib.addLayout(startup_row)
        self.startup_song_path_display.set_tooltip_hint(self.tr.t("startup_song_open_tooltip"))

        self.settings_group_library.setLayout(lay_lib)
        scroll_layout.addWidget(self.settings_group_library)

        # --- 3) Группа: Discord: токен, роли, каналы и поведение ---
        self.settings_group_discord = QGroupBox(self.tr.t("settings_cat_discord"))
        self.settings_group_discord.setStyleSheet(_group_style)
        lay_disc_outer = QVBoxLayout()
        lay_disc_outer.setSpacing(6)
        lay_disc_outer.setContentsMargins(2, 1, 2, 1)

        self.discord_enable_check = StyledCheckBox(self.tr.t("enable_discord"))
        self.discord_enable_check.setChecked(self.config.discord_enabled)
        self.discord_enable_check.stateChanged.connect(self._on_discord_enable_toggled)
        self.discord_enable_check.setStyleSheet(_cb_set)
        lay_disc_outer.addWidget(self.discord_enable_check)

        self.discord_body_widget = QWidget()
        lay_disc = QVBoxLayout(self.discord_body_widget)
        lay_disc.setSpacing(5)
        lay_disc.setContentsMargins(0, 0, 0, 0)

        tok_row = QHBoxLayout()
        tok_row.setSpacing(8)
        self.token_label = QLabel(self.tr.t("bot_token"))
        self.token_label.setStyleSheet(_lbl_style)
        self.token_label.setFixedWidth(LABEL_COL_W)
        self.token_label.setAlignment(_set_la)
        tok_row.addWidget(self.token_label)
        self.token_input = QLineEdit()
        self.token_input.setFixedHeight(CONTROL_H)
        self.token_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_input.textChanged.connect(self.on_setting_changed)
        self.token_input.setStyleSheet(_input_style)
        tok_row.addWidget(self.token_input, 1)
        lay_disc.addLayout(tok_row)

        self._active_access_dialog: Optional[AccessControlDialog] = None
        roles_row = QHBoxLayout()
        roles_row.setSpacing(8)
        self.enable_role_protection = StyledCheckBox(self.tr.t("enable_role_protection"))
        self.enable_role_protection.stateChanged.connect(self.on_setting_changed)
        self.enable_role_protection.stateChanged.connect(self.toggle_role_inputs)
        self.enable_role_protection.setStyleSheet(_cb_set)
        roles_row.addWidget(self.enable_role_protection)

        _access_pill_style = """
            QLabel {
                color: #d8d8d8;
                background-color: #363636;
                border: 1px solid #4c4c4c;
                border-radius: 10px;
                font-size: 11.5px;
                font-weight: 600;
                padding: 2px 9px;
            }
            QLabel:disabled { color: #757575; background-color: #2d2d2d; border-color: #3c3c3c; }
        """
        self.access_ctrl_summary_pill = QLabel("")
        self.access_ctrl_summary_pill.setStyleSheet(_access_pill_style)
        roles_row.addWidget(self.access_ctrl_summary_pill)

        self.access_adm_summary_pill = QLabel("")
        self.access_adm_summary_pill.setStyleSheet(_access_pill_style)
        roles_row.addWidget(self.access_adm_summary_pill)
        roles_row.addStretch(1)

        self.configure_access_btn = ModernButton(
            self.tr.t("access_configure_btn"), color="#3c3c3c", hover_color="#4c4c4c", height=CONTROL_H, icon_name="settings"
        )
        self.configure_access_btn.clicked.connect(self.open_access_control_dialog)
        roles_row.addWidget(self.configure_access_btn)
        lay_disc.addLayout(roles_row)
        self._update_access_summary_pills()

        _sep_dc = QFrame()
        _sep_dc.setFrameShape(QFrame.Shape.HLine)
        _sep_dc.setStyleSheet("background-color: #424242; max-height: 1px; margin: 2px 0;")
        lay_disc.addWidget(_sep_dc)

        ac_row = QHBoxLayout()
        ac_row.setSpacing(8)
        self.auto_connect_check = StyledCheckBox(self.tr.t("enable_auto_connect"))
        self.auto_connect_check.stateChanged.connect(self.on_setting_changed)
        self.auto_connect_check.setStyleSheet(_cb_set)
        ac_row.addWidget(self.auto_connect_check)

        self.channel_status_label = QLabel("")
        self.channel_status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.channel_status_label.setStyleSheet("color: #66bb6a; font-size: 11.5px; background: transparent;")
        self.channel_status_label.setAlignment(_set_la)
        ac_row.addWidget(self.channel_status_label, 1)

        self.refresh_channels_btn = SpinningRefreshButton(
            size=CONTROL_H, icon_px=15, color="#3c3c3c", hover_color="#4c4c4c", radius=6
        )
        self.refresh_channels_btn.setToolTip(self.tr.t("refresh_channels"))
        self.refresh_channels_btn.clicked.connect(self.refresh_channels_list)
        self.refresh_channels_btn.setEnabled(False)
        ac_row.addWidget(self.refresh_channels_btn)
        lay_disc.addLayout(ac_row)

        ch_grid = QGridLayout()
        ch_grid.setContentsMargins(0, 0, 0, 0)
        ch_grid.setHorizontalSpacing(8)
        ch_grid.setVerticalSpacing(5)
        ch_grid.setColumnStretch(1, 1)

        self.select_server_label = QLabel(self.tr.t("select_server"))
        self.select_server_label.setStyleSheet(_lbl_style)
        self.select_server_label.setFixedWidth(LABEL_COL_W)
        self.select_server_label.setAlignment(_set_la)
        ch_grid.addWidget(self.select_server_label, 0, 0)
        self.server_combo = StyledComboBox()
        self.server_combo.setEnabled(False)
        self.server_combo.setStyleSheet(_combo_style)
        self.server_combo.currentIndexChanged.connect(self.on_server_changed)
        _compact_settings_combo(self.server_combo, min_w=160, max_w=700)
        ch_grid.addWidget(self.server_combo, 0, 1)

        self.select_voice_channel_label = QLabel(self.tr.t("select_voice_channel"))
        self.select_voice_channel_label.setStyleSheet(_lbl_style)
        self.select_voice_channel_label.setFixedWidth(LABEL_COL_W)
        self.select_voice_channel_label.setAlignment(_set_la)
        ch_grid.addWidget(self.select_voice_channel_label, 1, 0)
        self.voice_channel_combo = StyledComboBox()
        self.voice_channel_combo.setEnabled(False)
        self.voice_channel_combo.setStyleSheet(_combo_style)
        self.voice_channel_combo.currentIndexChanged.connect(self.on_voice_channel_changed)
        _compact_settings_combo(self.voice_channel_combo, min_w=160, max_w=700)
        ch_grid.addWidget(self.voice_channel_combo, 1, 1)

        self.select_text_channel_label = QLabel(self.tr.t("select_text_channel"))
        self.select_text_channel_label.setStyleSheet(_lbl_style)
        self.select_text_channel_label.setFixedWidth(LABEL_COL_W)
        self.select_text_channel_label.setAlignment(_set_la)
        ch_grid.addWidget(self.select_text_channel_label, 2, 0)
        self.text_channel_combo = StyledComboBox()
        self.text_channel_combo.setEnabled(False)
        self.text_channel_combo.setStyleSheet(_combo_style)
        self.text_channel_combo.currentIndexChanged.connect(self.on_text_channel_changed)
        _compact_settings_combo(self.text_channel_combo, min_w=160, max_w=700)
        ch_grid.addWidget(self.text_channel_combo, 2, 1)
        lay_disc.addLayout(ch_grid)

        _sep_beh = QFrame()
        _sep_beh.setFrameShape(QFrame.Shape.HLine)
        _sep_beh.setStyleSheet("background-color: #424242; max-height: 1px; margin: 2px 0;")
        lay_disc.addWidget(_sep_beh)

        rc_row = QHBoxLayout()
        rc_row.setSpacing(8)
        self.reconnect_check = StyledCheckBox(self.tr.t("reconnect_check_lbl"))
        self.reconnect_check.setChecked(self.config.reconnect_enabled)
        self.reconnect_check.stateChanged.connect(self.on_setting_changed)
        self.reconnect_check.setStyleSheet(_cb_set)
        rc_row.addWidget(self.reconnect_check)
        rc_row.addSpacing(8)

        self.reconnect_delay_label = QLabel(self.tr.t("reconnect_delay_lbl"))
        self.reconnect_delay_label.setStyleSheet(_lbl_style)
        rc_row.addWidget(self.reconnect_delay_label)
        self.reconnect_delay_input = QLineEdit(str(self.config.reconnect_delay))
        self.reconnect_delay_input.setFixedSize(46, CONTROL_H)
        self.reconnect_delay_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.reconnect_delay_input.textChanged.connect(self.on_setting_changed)
        self.reconnect_delay_input.setStyleSheet(_input_style)
        rc_row.addWidget(self.reconnect_delay_input)

        self.reconnect_max_label = QLabel(self.tr.t("reconnect_max_lbl"))
        self.reconnect_max_label.setStyleSheet(_lbl_style)
        rc_row.addWidget(self.reconnect_max_label)
        self.reconnect_max_input = QLineEdit(str(self.config.reconnect_max))
        self.reconnect_max_input.setFixedSize(46, CONTROL_H)
        self.reconnect_max_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.reconnect_max_input.textChanged.connect(self.on_setting_changed)
        self.reconnect_max_input.setStyleSheet(_input_style)
        rc_row.addWidget(self.reconnect_max_input)

        self.reconnect_status_label = QLabel("")
        self.reconnect_status_label.setStyleSheet(
            "color: #ffb74d; font-size: 11.5px; font-weight: 600; background: transparent;"
        )
        rc_row.addWidget(self.reconnect_status_label)
        rc_row.addStretch()
        lay_disc.addLayout(rc_row)

        ec_action_row = QHBoxLayout()
        ec_action_row.setSpacing(8)
        self.empty_ch_action_label = QLabel(self.tr.t("empty_ch_action_lbl"))
        self.empty_ch_action_label.setStyleSheet(_lbl_style)
        self.empty_ch_action_label.setFixedWidth(LABEL_COL_W)
        self.empty_ch_action_label.setAlignment(_set_la)
        ec_action_row.addWidget(self.empty_ch_action_label)
        self.empty_ch_action_combo = StyledComboBox()
        self.empty_ch_action_combo.addItems(self._empty_channel_combo_labels())
        self.empty_ch_action_combo.setCurrentIndex(
            EMPTY_CH_ACTION_TO_INDEX.get(self.config.empty_channel_action, 2)
        )
        self.empty_ch_action_combo.currentIndexChanged.connect(self.on_empty_channel_ui_changed)
        self.empty_ch_action_combo.setStyleSheet(_combo_style)
        _compact_settings_combo(self.empty_ch_action_combo, min_w=245)
        ec_action_row.addWidget(self.empty_ch_action_combo)

        self.empty_ch_timeout_label = QLabel(self.tr.t("empty_ch_timeout_lbl"))
        self.empty_ch_timeout_label.setStyleSheet(_lbl_style)
        ec_action_row.addWidget(self.empty_ch_timeout_label)
        self.empty_ch_timeout_input = QLineEdit(str(self.config.empty_channel_timeout))
        self.empty_ch_timeout_input.setFixedSize(46, CONTROL_H)
        self.empty_ch_timeout_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_ch_timeout_input.textChanged.connect(self.on_empty_channel_ui_changed)
        self.empty_ch_timeout_input.setStyleSheet(_input_style)
        ec_action_row.addWidget(self.empty_ch_timeout_input)
        ec_action_row.addStretch()
        lay_disc.addLayout(ec_action_row)

        self.empty_ch_hint_label = QLabel(self.tr.t("empty_ch_hint"))
        self.empty_ch_hint_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.empty_ch_hint_label.setContentsMargins(LABEL_COL_W + 8, 0, 0, 0)
        self.empty_ch_hint_label.setStyleSheet(
            "color: #969696; font-size: 11px; background: transparent;"
        )
        self.empty_ch_hint_label.setWordWrap(True)
        lay_disc.addWidget(self.empty_ch_hint_label)

        follow_row = QHBoxLayout()
        follow_row.setSpacing(8)
        self.follow_mode_label = QLabel(self.tr.t("follow_mode_lbl"))
        self.follow_mode_label.setStyleSheet(_lbl_style)
        self.follow_mode_label.setFixedWidth(LABEL_COL_W)
        self.follow_mode_label.setAlignment(_set_la)
        follow_row.addWidget(self.follow_mode_label)

        self.follow_mode_combo = StyledComboBox()
        self.follow_mode_combo.addItems(
            [self.tr.t("follow_mode_0"), self.tr.t("follow_mode_1"), self.tr.t("follow_mode_2")]
        )
        self.follow_mode_combo.setCurrentIndex(self.config.follow_mode)
        self.follow_mode_combo.currentIndexChanged.connect(self.on_setting_changed)
        self.follow_mode_combo.setStyleSheet(_combo_style)
        self.follow_mode_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.follow_mode_combo.setFixedHeight(CONTROL_H)
        self.follow_mode_combo.setMinimumWidth(235)
        follow_row.addWidget(self.follow_mode_combo)

        self.follow_user_id_input = QLineEdit(self.config.follow_user_id)
        self.follow_user_id_input.setFixedHeight(CONTROL_H)
        self.follow_user_id_input.setPlaceholderText(self.tr.t("follow_user_id_ph"))
        self.follow_user_id_input.textChanged.connect(self.on_setting_changed)
        self.follow_user_id_input.setStyleSheet(_input_style)
        self.follow_user_id_input.setMinimumWidth(140)
        follow_row.addWidget(self.follow_user_id_input, 1)

        def _toggle_follow_id():
            self.follow_user_id_input.setVisible(self.follow_mode_combo.currentIndex() == 2)

        self.follow_mode_combo.currentIndexChanged.connect(_toggle_follow_id)
        _toggle_follow_id()

        follow_row.addStretch()
        lay_disc.addLayout(follow_row)

        lay_disc_outer.addWidget(self.discord_body_widget)
        self.discord_body_widget.setEnabled(self.config.discord_enabled)
        self.settings_group_discord.setLayout(lay_disc_outer)
        scroll_layout.addWidget(self.settings_group_discord)

        scroll_layout.addStretch()
        scroll_area.setWidget(scroll_widget)
        settings_layout.addWidget(scroll_area)
        self.tabs.addTab(settings_tab, vector_icon("settings", 15, "#64B5F6"), self.tr.t("settings_tab"))

        # ── Вкладка «Инфо» ───────────────────────────────────────────────
        info_tab = QWidget()
        info_layout = QVBoxLayout(info_tab)
        info_layout.setContentsMargins(10, 10, 10, 10)
        self.info_text = QTextBrowser()
        self.info_text.setReadOnly(True)
        self.info_text.setOpenExternalLinks(True)
        self.info_text.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.info_text.setHtml(self.get_info_html())
        self.info_text.setStyleSheet(
            """
            QTextBrowser {
                background-color: #262626;
                color: #e2e2e2;
                border: 1px solid #3f3f3f;
                border-radius: 6px;
                padding: 8px;
            }
            """
        )
        info_layout.addWidget(self.info_text)
        self.tabs.addTab(info_tab, vector_icon("info", 15, "#64B5F6"), self.tr.t("info_tab"))

        # ── Вкладка «Ошибки» ─────────────────────────────────────────────
        errors_tab = QWidget()
        errors_layout = QVBoxLayout(errors_tab)
        errors_layout.setContentsMargins(10, 10, 10, 10)
        errors_layout.setSpacing(8)
        self.errors_text = QTextEdit()
        self.errors_text.setReadOnly(True)
        self.errors_text.document().setMaximumBlockCount(2000)
        self.errors_text.setFont(QFont("Consolas", 9))
        self.errors_text.setStyleSheet(
            """
            QTextEdit {
                background-color: #252525;
                color: #ff8a8a;
                border: 1px solid #3f3f3f;
                border-radius: 6px;
                padding: 6px;
            }
            """
        )
        errors_layout.addWidget(self.errors_text, 1)
        self.clear_errors_btn = ModernButton(
            self.tr.t("clear_errors"), color="#3c3c3c", hover_color="#4c4c4c", height=34, icon_name="trash"
        )
        self.clear_errors_btn.clicked.connect(self.errors_text.clear)
        errors_layout.addWidget(self.clear_errors_btn)
        self.tabs.addTab(errors_tab, vector_icon("alert", 15, "#ff8a8a"), self.tr.t("errors_tab"))

        right_layout.addWidget(self.tabs)
        main_splitter.addWidget(left_panel)
        main_splitter.addWidget(right_panel)
        main_splitter.setStretchFactor(0, 0)
        main_splitter.setStretchFactor(1, 1)
        main_splitter.setSizes([375, 765])

    def _collect_available_access_choices(self) -> tuple[list[dict], list[dict]]:
        guilds = getattr(self, "guilds_data", []) or []
        selected_gid = self.server_combo.currentData() if hasattr(self, "server_combo") else None
        target_guilds = [g for g in guilds if g.get("id") == selected_gid] if selected_gid else guilds
        if not target_guilds:
            target_guilds = guilds
        multi = len(target_guilds) > 1
        roles: list[dict] = []
        members_by_id: dict[int, dict] = {}
        for g in target_guilds:
            g_name = g.get("name", "") if multi else ""
            for r in g.get("roles", []):
                roles.append({**r, "guild": g_name})
            for m in g.get("members", []):
                uid = int(m["id"])
                if uid not in members_by_id:
                    members_by_id[uid] = dict(m)
        members = sorted(members_by_id.values(), key=lambda x: str(x.get("name", "")).lower())
        return roles, members

    def _update_access_summary_pills(self) -> None:
        if not hasattr(self, "access_ctrl_summary_pill"):
            return
        ctrl_n = len(self.config.control_role_ids) + len(self.config.control_user_ids)
        adm_n = len(self.config.admin_role_ids) + len(self.config.admin_user_ids)
        self.access_ctrl_summary_pill.setText(self.tr.t("access_summary_control").format(ctrl_n))
        self.access_adm_summary_pill.setText(self.tr.t("access_summary_admin").format(adm_n))

    def _refresh_access_choices(self) -> None:
        dlg = getattr(self, "_active_access_dialog", None)
        if dlg is not None:
            roles, members = self._collect_available_access_choices()
            dlg.set_available_choices(roles, members)

    def open_access_control_dialog(self) -> None:
        roles, members = self._collect_available_access_choices()
        dlg = AccessControlDialog(
            self.tr,
            parent=self,
            on_refresh=self.refresh_channels_list if (self.bot_thread and self.bot_thread.is_running) else None,
        )
        dlg.set_available_choices(roles, members)
        dlg.control_card.set_entries(
            self.config.control_role_ids, self.config.control_user_ids, self.config.access_labels
        )
        dlg.admin_card.set_entries(
            self.config.admin_role_ids, self.config.admin_user_ids, self.config.access_labels
        )
        self._active_access_dialog = dlg
        try:
            if dlg.exec() == QDialog.DialogCode.Accepted:
                ctrl_roles, ctrl_users, ctrl_labels = dlg.control_card.get_entries()
                adm_roles, adm_users, adm_labels = dlg.admin_card.get_entries()
                self.config.control_role_ids = ctrl_roles
                self.config.control_user_ids = ctrl_users
                self.config.admin_role_ids = adm_roles
                self.config.admin_user_ids = adm_users
                merged_labels = dict(self.config.access_labels or {})
                merged_labels.update(ctrl_labels)
                merged_labels.update(adm_labels)
                active_ids = {str(x) for x in (ctrl_roles + ctrl_users + adm_roles + adm_users)}
                self.config.access_labels = {k: v for k, v in merged_labels.items() if k in active_ids}
                self._update_access_summary_pills()
                self.save_settings()
        finally:
            self._active_access_dialog = None

    def toggle_role_inputs(self) -> None:
        enabled = self.enable_role_protection.isChecked()
        self.configure_access_btn.setEnabled(enabled)
        self.access_ctrl_summary_pill.setEnabled(enabled)
        self.access_adm_summary_pill.setEnabled(enabled)

    def _item_track_path(self, item: QListWidgetItem) -> str:
        if not item:
            return ""
        stored = item.data(Qt.ItemDataRole.UserRole)
        if stored and isinstance(stored, str):
            return stored
        selected_display_name = item.text()
        for f in self.cached_music_files:
            if f["display_name"] == selected_display_name:
                return f["path"]
        return ""

    def _selected_music_items(self) -> list[QListWidgetItem]:
        selected = [it for it in self.music_list.selectedItems() if not it.isHidden()]
        selected.sort(key=lambda it: self.music_list.row(it))
        return selected

    def _update_music_stats_label(self) -> None:
        total = self.music_list.count()
        raw_query = self.search_input.text().strip() if hasattr(self, "search_input") else ""
        parts = [self.tr.t("total_files").format(total)]
        if raw_query:
            visible_count = sum(1 for i in range(total) if not self.music_list.item(i).isHidden())
            parts.append(self.tr.t("found_files").format(visible_count))
        sel_count = len(self._selected_music_items())
        if sel_count > 1:
            parts.append(self.tr.t("selected_count").format(sel_count))
        self.music_stats.setText("  ·  ".join(parts))

    def show_context_menu(self, position) -> None:
        item = self.music_list.itemAt(position)
        if not item:
            return

        if not item.isSelected():
            self.music_list.clearSelection()
            item.setSelected(True)
            self.music_list.setCurrentItem(item)

        selected_items = self._selected_music_items()
        if not selected_items:
            selected_items = [item]

        menu = QMenu()
        menu.setStyleSheet(
            """
            QMenu {
                background-color: #343434;
                color: #ececec;
                border: 1px solid #525252;
                border-radius: 6px;
                padding: 5px;
            }
            QMenu::item { padding: 5px 20px; border: none; border-radius: 4px; }
            QMenu::item:selected { background-color: #4a4a4a; }
            QMenu::separator { height: 1px; background-color: #4c4c4c; margin: 5px 6px; }
            """
        )

        if len(selected_items) > 1:
            n = len(selected_items)
            add_to_queue_action = CustomAction(
                self.tr.t("add_selected_to_queue").format(n), self, icon_name="plus", icon_color="#64B5F6"
            )
            add_to_queue_action.triggered.connect(lambda: self.play_selected_many(selected_items, mode="queue"))
            menu.addAction(add_to_queue_action)

            add_next_action = CustomAction(
                self.tr.t("add_selected_next").format(n), self, icon_name="play_next", icon_color="#64B5F6"
            )
            add_next_action.triggered.connect(lambda: self.play_selected_many(selected_items, mode="next"))
            menu.addAction(add_next_action)
            menu.addSeparator()

            delete_files_action = CustomAction(
                self.tr.t("delete_selected_files").format(n), self, icon_name="trash", icon_color="#ff7878"
            )
            delete_files_action.triggered.connect(lambda: self.delete_files_from_disk(selected_items))
            menu.addAction(delete_files_action)

            menu.exec(self.music_list.mapToGlobal(position))
            return

        item = selected_items[0]
        selected_display_name = item.text()
        found_path = self._item_track_path(item)
        album_art = get_album_art(found_path) if (found_path and self.config.show_album_art) else None

        if album_art and not album_art.isNull():
            cover_widget = QWidget()
            cover_layout = QHBoxLayout(cover_widget)
            cover_layout.setContentsMargins(6, 6, 6, 6)
            cover_layout.setSpacing(10)

            cover_label = QLabel()
            cover_label.setPixmap(_rounded_pixmap(album_art, 84, radius=7))
            cover_label.setFixedSize(84, 84)
            cover_layout.addWidget(cover_label)

            text_label = QLabel(selected_display_name)
            text_label.setStyleSheet("color: #42A5F5; font-weight: 700; font-size: 13px;")
            text_label.setWordWrap(True)
            cover_layout.addWidget(text_label, 1)

            cover_widget.setStyleSheet("QWidget { background-color: #2b2b2b; border-bottom: 1px solid #484848; }")
            cover_action = QWidgetAction(menu)
            cover_action.setDefaultWidget(cover_widget)
            menu.addAction(cover_action)

        add_to_queue_action = CustomAction(self.tr.t("add_to_queue"), self, icon_name="plus", icon_color="#64B5F6")
        add_to_queue_action.triggered.connect(lambda: self.play_selected(item))
        menu.addAction(add_to_queue_action)

        add_next_action = CustomAction(self.tr.t("add_next"), self, icon_name="play_next", icon_color="#64B5F6")
        add_next_action.triggered.connect(lambda: self.play_selected_next(item))
        menu.addAction(add_next_action)

        play_now_action = CustomAction(self.tr.t("play_now"), self, icon_name="play", icon_color="#81c784")
        play_now_action.triggered.connect(lambda: self.play_selected_now(item))
        menu.addAction(play_now_action)
        menu.addSeparator()

        if found_path:
            show_in_folder_action = CustomAction(self.tr.t("show_in_folder"), self, icon_name="folder")
            show_in_folder_action.triggered.connect(lambda: self.show_in_folder(found_path))
            menu.addAction(show_in_folder_action)

        delete_file_action = CustomAction(
            self.tr.t("delete_file"), self, icon_name="trash", icon_color="#ff7878"
        )
        delete_file_action.triggered.connect(lambda: self.delete_file_from_disk(item, found_path))
        menu.addAction(delete_file_action)

        menu.exec(self.music_list.mapToGlobal(position))

    def eventFilter(self, obj, event) -> bool:
        if obj in (getattr(self, "now_playing_label", None), getattr(self, "cover_label", None)):
            if event.type() == event.Type.MouseButtonRelease and self.current_track_path:
                if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
                    self.show_now_playing_menu(event.globalPosition().toPoint())
                    return True
        return super().eventFilter(obj, event)

    def show_now_playing_menu(self, global_pos) -> None:
        found_path = self.current_track_path
        if not found_path:
            return
        display_name = self.now_playing_label.text() or os.path.basename(found_path)
        album_art = get_album_art(found_path) if (os.path.isfile(found_path) and self.config.show_album_art) else None

        menu = QMenu()
        menu.setStyleSheet(
            """
            QMenu {
                background-color: #343434;
                color: #ececec;
                border: 1px solid #525252;
                border-radius: 6px;
                padding: 5px;
            }
            QMenu::item { padding: 5px 20px; border: none; border-radius: 4px; }
            QMenu::item:selected { background-color: #4a4a4a; }
            QMenu::separator { height: 1px; background-color: #4c4c4c; margin: 5px 6px; }
            """
        )

        if album_art and not album_art.isNull():
            cover_widget = QWidget()
            cover_layout = QHBoxLayout(cover_widget)
            cover_layout.setContentsMargins(6, 6, 6, 6)
            cover_layout.setSpacing(10)

            cover_lbl = QLabel()
            cover_lbl.setPixmap(_rounded_pixmap(album_art, 76, radius=7))
            cover_lbl.setFixedSize(76, 76)
            cover_layout.addWidget(cover_lbl)

            text_lbl = QLabel(display_name)
            text_lbl.setStyleSheet("color: #42A5F5; font-weight: 700; font-size: 13px;")
            text_lbl.setWordWrap(True)
            cover_layout.addWidget(text_lbl, 1)

            cover_widget.setStyleSheet("QWidget { background-color: #2b2b2b; border-bottom: 1px solid #484848; }")
            cover_action = QWidgetAction(menu)
            cover_action.setDefaultWidget(cover_widget)
            menu.addAction(cover_action)

        if self.bot_thread and self.bot_thread.is_running:
            restart_act = CustomAction(self.tr.t("restart_track"), self, icon_name="prev", icon_color="#81c784")
            restart_act.triggered.connect(lambda: self._on_seek_requested(0.0))
            menu.addAction(restart_act)

            if os.path.isfile(found_path):
                next_act = CustomAction(self.tr.t("add_next"), self, icon_name="play_next", icon_color="#64B5F6")
                next_act.triggered.connect(
                    lambda: self.bot_thread.add_track_next_from_gui.emit(found_path, display_name)
                )
                menu.addAction(next_act)

                queue_act = CustomAction(self.tr.t("add_to_queue"), self, icon_name="plus", icon_color="#64B5F6")
                queue_act.triggered.connect(
                    lambda: self.bot_thread.add_track_from_gui.emit(found_path, display_name)
                )
                menu.addAction(queue_act)

        if os.path.exists(found_path):
            if menu.actions():
                menu.addSeparator()
            folder_act = CustomAction(self.tr.t("show_in_folder"), self, icon_name="folder")
            folder_act.triggered.connect(lambda: self.show_in_folder(found_path))
            menu.addAction(folder_act)

            del_act = CustomAction(self.tr.t("delete_file"), self, icon_name="trash", icon_color="#ff7878")
            del_act.triggered.connect(lambda: self.delete_file_from_disk(None, found_path, display_name))
            menu.addAction(del_act)

        if menu.actions():
            menu.exec(global_pos)

    def show_in_folder(self, file_path: str) -> None:
        try:
            _reveal_file_in_explorer(file_path)
        except Exception as err:
            self.log_message(f"{self.tr.t('error')}: {str(err)}", is_error=True)

    def delete_file_from_disk(
        self, item: Optional[QListWidgetItem], file_path: str, display_name: str = ""
    ) -> None:
        if not file_path or not os.path.exists(file_path):
            QMessageBox.warning(self, self.tr.t("error"), self.tr.t("delete_file_not_found"))
            return

        selected_display_name = display_name or (item.text() if item else os.path.basename(file_path))
        reply = QMessageBox.question(
            self,
            self.tr.t("delete_file"),
            self.tr.t("delete_confirm_gui").format(selected_display_name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        if reply == QMessageBox.StandardButton.Yes:
            try:
                if self.bot_thread and self.bot_thread.is_running and self.bot_thread.loop:
                    import asyncio

                    asyncio.run_coroutine_threadsafe(
                        self.bot_thread.delete_file_from_disk(file_path), self.bot_thread.loop
                    )
                else:
                    os.remove(file_path)
                    self.log_message(self.tr.t("delete_success").format(selected_display_name))
                    self.refresh_music_list(force=False)
            except Exception as err:
                QMessageBox.critical(self, self.tr.t("error"), self.tr.t("delete_error").format(str(err)))
                self.log_message(self.tr.t("delete_error").format(str(err)), is_error=True)

    def delete_files_from_disk(self, items: list[QListWidgetItem]) -> None:
        targets: list[tuple[str, str]] = []
        for it in items:
            p = self._item_track_path(it)
            if p and os.path.exists(p):
                targets.append((p, it.text()))
        if not targets:
            QMessageBox.warning(self, self.tr.t("error"), self.tr.t("delete_file_not_found"))
            return
        if len(targets) == 1:
            self.delete_file_from_disk(items[0], targets[0][0], targets[0][1])
            return

        reply = QMessageBox.question(
            self,
            self.tr.t("delete_file"),
            self.tr.t("delete_confirm_multi_gui").format(len(targets)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        if self.bot_thread and self.bot_thread.is_running and self.bot_thread.loop:
            import asyncio

            async def _delete_all():
                for p, _name in targets:
                    await self.bot_thread.delete_file_from_disk(p)

            asyncio.run_coroutine_threadsafe(_delete_all(), self.bot_thread.loop)
        else:
            deleted = 0
            for p, name in targets:
                try:
                    os.remove(p)
                    deleted += 1
                except Exception as err:
                    self.log_message(self.tr.t("delete_error").format(f"{name}: {err}"), is_error=True)
            if deleted:
                self.log_message(self.tr.t("tracks_deleted_bulk").format(deleted))
                self.refresh_music_list(force=False)

    def delete_selected_music_items(self) -> None:
        selected = self._selected_music_items()
        if selected:
            self.delete_files_from_disk(selected)

    def play_selected_many(self, items: list[QListWidgetItem], mode: str = "queue") -> None:
        if not self.bot_thread or not self.bot_thread.is_running:
            QMessageBox.warning(self, self.tr.t("error"), self.tr.t("bot_not_running"))
            return
        tracks: list[tuple[str, str]] = []
        for it in items:
            found_path = self._item_track_path(it)
            if found_path and os.path.isfile(found_path):
                tracks.append((found_path, it.text()))
        if not tracks:
            QMessageBox.warning(self, self.tr.t("error"), self.tr.t("track_not_found"))
            return
        if len(tracks) == 1:
            if mode == "next":
                self.bot_thread.add_track_next_from_gui.emit(tracks[0][0], tracks[0][1])
            else:
                self.bot_thread.add_track_from_gui.emit(tracks[0][0], tracks[0][1])
            return
        self.bot_thread.bulk_tracks_from_gui.emit(mode, tracks)

    def play_selected(self, item: QListWidgetItem) -> None:
        if not self.bot_thread or not self.bot_thread.is_running:
            QMessageBox.warning(self, self.tr.t("error"), self.tr.t("bot_not_running"))
            return
        found_path = self._item_track_path(item)
        if not found_path or not os.path.isfile(found_path):
            QMessageBox.warning(self, self.tr.t("error"), self.tr.t("track_not_found"))
            return
        self.bot_thread.add_track_from_gui.emit(found_path, item.text())

    def play_selected_next(self, item: QListWidgetItem) -> None:
        if not self.bot_thread or not self.bot_thread.is_running:
            QMessageBox.warning(self, self.tr.t("error"), self.tr.t("bot_not_running"))
            return
        found_path = self._item_track_path(item)
        if not found_path or not os.path.isfile(found_path):
            QMessageBox.warning(self, self.tr.t("error"), self.tr.t("track_not_found"))
            return
        self.bot_thread.add_track_next_from_gui.emit(found_path, item.text())

    def play_selected_now(self, item: QListWidgetItem) -> None:
        if not self.bot_thread or not self.bot_thread.is_running:
            QMessageBox.warning(self, self.tr.t("error"), self.tr.t("bot_not_running"))
            return
        found_path = self._item_track_path(item)
        if not found_path or not os.path.isfile(found_path):
            QMessageBox.warning(self, self.tr.t("error"), self.tr.t("track_not_found"))
            return
        self.bot_thread.play_track_now_from_gui.emit(found_path, item.text())

    def update_bot_info(self, bot_name: str, autoplay_enabled: bool) -> None:
        self.bot_name = bot_name
        self.bot_name_label.setText(bot_name)
        self.bot_name_label.setVisible(bool(bot_name))
        if autoplay_enabled:
            self.autoplay_indicator.setText(self.tr.t("autoplay_status"))
            self.autoplay_indicator.setVisible(True)
        else:
            self.autoplay_indicator.setText("")
            self.autoplay_indicator.setVisible(False)

    def update_guilds_list(self, guilds_data: list[dict]) -> None:
        self.server_combo.blockSignals(True)
        self.voice_channel_combo.blockSignals(True)
        self.text_channel_combo.blockSignals(True)

        self.server_combo.clear()
        self.server_combo.addItem(self.tr.t("select_server"), None)
        for guild in guilds_data:
            self.server_combo.addItem(f"{guild['name']}", guild["id"])

        self.guilds_data = guilds_data
        if self.loaded_guild_id:
            for i in range(self.server_combo.count()):
                if self.server_combo.itemData(i) == self.loaded_guild_id:
                    self.server_combo.setCurrentIndex(i)
                    self.update_channel_combos()
                    break

        self.server_combo.blockSignals(False)
        self.voice_channel_combo.blockSignals(False)
        self.text_channel_combo.blockSignals(False)
        self.refresh_channels_btn.setEnabled(True)
        self._refresh_access_choices()

    def update_channel_combos(self) -> None:
        guild_id = self.server_combo.currentData()
        self.voice_channel_combo.blockSignals(True)
        self.text_channel_combo.blockSignals(True)

        self.voice_channel_combo.clear()
        self.text_channel_combo.clear()
        self.voice_channel_combo.addItem(self.tr.t("select_voice_channel"), None)
        self.text_channel_combo.addItem(self.tr.t("select_text_channel"), None)

        if guild_id and hasattr(self, "guilds_data"):
            for guild in self.guilds_data:
                if guild["id"] == guild_id:
                    for channel in guild.get("voice_channels", []):
                        user_text = f" ({channel['user_count']})" if channel["user_count"] > 0 else ""
                        self.voice_channel_combo.addItem(f"{channel['name']}{user_text}", channel["id"])
                    for channel in guild.get("text_channels", []):
                        suffix = f" {self.tr.t('same_as_voice')}" if channel.get("voice_channel") else ""
                        self.text_channel_combo.addItem(f"{channel['name']}{suffix}", channel["id"])
                    break

        if self.loaded_voice_channel_id and guild_id == self.loaded_guild_id:
            for i in range(self.voice_channel_combo.count()):
                if self.voice_channel_combo.itemData(i) == self.loaded_voice_channel_id:
                    self.voice_channel_combo.setCurrentIndex(i)
                    break

        if self.loaded_text_channel_id and guild_id == self.loaded_guild_id:
            for i in range(self.text_channel_combo.count()):
                if self.text_channel_combo.itemData(i) == self.loaded_text_channel_id:
                    self.text_channel_combo.setCurrentIndex(i)
                    break

        self.voice_channel_combo.blockSignals(False)
        self.text_channel_combo.blockSignals(False)
        self.update_channel_status()
        self._refresh_access_choices()

    def on_server_changed(self, _index: int) -> None:
        if not self.settings_loaded:
            return
        self.loaded_voice_channel_id = None
        self.loaded_text_channel_id = None
        self.config.default_voice_channel_id = None
        self.config.default_text_channel_id = None
        self.update_channel_combos()
        self.on_setting_changed()

    def on_voice_channel_changed(self, _index: int) -> None:
        if not self.settings_loaded:
            return
        voice_channel_id = self.voice_channel_combo.currentData()
        guild_id = self.server_combo.currentData()
        if voice_channel_id and guild_id:
            self.config.default_voice_channel_id = voice_channel_id
            self.config.default_guild_id = guild_id
            self.loaded_voice_channel_id = voice_channel_id
            self.loaded_guild_id = guild_id
        else:
            self.config.default_voice_channel_id = None
            self.loaded_voice_channel_id = None
        self.update_channel_status()
        self.on_setting_changed()

    def on_text_channel_changed(self, _index: int) -> None:
        if not self.settings_loaded:
            return
        text_channel_id = self.text_channel_combo.currentData()
        guild_id = self.server_combo.currentData()
        if text_channel_id and guild_id:
            self.config.default_text_channel_id = text_channel_id
            self.config.default_guild_id = guild_id
            self.loaded_text_channel_id = text_channel_id
            self.loaded_guild_id = guild_id
        else:
            self.config.default_text_channel_id = None
            self.loaded_text_channel_id = None
        self.update_channel_status()
        self.on_setting_changed()

    def refresh_channels_list(self) -> None:
        self.refresh_channels_btn.spin_once()
        if self.bot_thread and self.bot_thread.is_running:
            guilds_data = self.bot_thread.get_guilds_and_channels()
            self.update_guilds_list(guilds_data)

    def update_channel_status(self) -> None:
        if (
            self.config.default_guild_id
            and self.config.default_voice_channel_id
            and self.config.default_text_channel_id
            and hasattr(self, "guilds_data")
        ):
            for guild in self.guilds_data:
                if guild["id"] == self.config.default_guild_id:
                    vc_name = next(
                        (c["name"] for c in guild.get("voice_channels", []) if c["id"] == self.config.default_voice_channel_id),
                        None,
                    )
                    tc_name = next(
                        (c["name"] for c in guild.get("text_channels", []) if c["id"] == self.config.default_text_channel_id),
                        None,
                    )
                    if vc_name and tc_name:
                        self.channel_status_label.setText(f"{vc_name}  ·  {tc_name}")
                        self.channel_status_label.setStyleSheet(
                            "color: #66bb6a; font-size: 11.5px; font-weight: 600; background: transparent;"
                        )
                        return
            self.channel_status_label.setText(self.tr.t("selected_channel_not_found"))
            self.channel_status_label.setStyleSheet("color: #ff7070; font-size: 11.5px; background: transparent;")
        else:
            self.channel_status_label.setText("")

    def on_language_changed(self, index: int) -> None:
        new_language = "ru" if index == 0 else "en"
        if self.language_combo.currentIndex() != index:
            self.language_combo.blockSignals(True)
            self.language_combo.setCurrentIndex(index)
            self.language_combo.blockSignals(False)
        if new_language != self.config.language:
            self.config.language = new_language
            self.tr.set_language(new_language)
            self.update_ui_language()
            self.save_settings()

    def on_empty_channel_ui_changed(self, *_args) -> None:
        if not self.settings_loaded:
            return
        self.save_settings()
        if self.bot_thread and self.bot_thread.is_running:
            self.bot_thread.on_empty_channel_settings_changed()

    def _set_default_cover_icon(self) -> None:
        if self._np_state == "sleeping":
            self.cover_label.setPixmap(vector_pixmap("moon", 38, "#64B5F6"))
        else:
            self.cover_label.setPixmap(vector_pixmap("music_disc", 40, "#5c8ec4"))

    def update_album_art(self, file_path: str) -> None:
        if not self.config.show_album_art or not file_path:
            self._set_default_cover_icon()
            return
        pixmap = get_album_art(file_path)
        if pixmap and not pixmap.isNull():
            self.cover_label.setPixmap(_rounded_pixmap(pixmap, 84, radius=8))
        else:
            self._set_default_cover_icon()

    def format_time(self, seconds: int) -> str:
        if seconds <= 0:
            return "0:00"
        return f"{seconds // 60}:{seconds % 60:02d}"

    def _render_progress_widgets(self) -> None:
        if self.total_duration > 0:
            ratio = min(1.0, max(0.0, self.current_position / self.total_duration))
            self.progress_bar.set_ratio(ratio)
            self.total_time_label.setText(self.format_time(self.total_duration))
        else:
            self.progress_bar.set_ratio(0.0)
            self.total_time_label.setText("0:00")
        if not self.progress_bar.is_dragging:
            self.current_time_label.setText(self.format_time(self.current_position))

    def _on_seek_preview(self, ratio: float) -> None:
        if self.total_duration > 0:
            preview_sec = int(round(ratio * self.total_duration))
            self.current_time_label.setText(self.format_time(preview_sec))

    def _on_seek_requested(self, ratio: float) -> None:
        if self.total_duration <= 0 or not self.is_playing:
            return
        target_sec = max(0, min(self.total_duration - 1, int(round(ratio * self.total_duration))))
        self.current_position = target_sec
        self._render_progress_widgets()
        if self.bot_thread and self.bot_thread.is_running:
            self.bot_thread.seek_signal.emit(target_sec)

    def _sync_loop_button(self) -> None:
        if not hasattr(self, "loop_btn"):
            return
        mode = self.loop_mode if self.loop_mode in ("off", "track", "queue") else "off"
        icon_name = "repeat_1" if mode == "track" else "repeat"
        if mode == "off":
            self.loop_btn.default_color = "#3c3c3c"
            self.loop_btn.hover_color = "#0961aa"
        else:
            self.loop_btn.default_color = "#0961aa"
            self.loop_btn.hover_color = "#1e88e5"
        self.loop_btn.set_vector_icon(icon_name, 16)
        self.loop_btn.update_style()
        self.loop_btn.setToolTip(self.tr.t(f"loop_tooltip_{mode}"))

    def on_loop_mode_synced(self, mode: str) -> None:
        self.loop_mode = mode if mode in ("off", "track", "queue") else "off"
        self._sync_loop_button()

    def update_progress_display(self) -> None:
        if self.total_duration > 0 and self.is_playing and not self.is_paused:
            self.current_position = min(self.current_position + 1, self.total_duration)
            self._render_progress_widgets()

    def on_bot_progress_updated(self, pos_seconds: int, total_seconds: int) -> None:
        self.current_position = max(0, int(pos_seconds))
        self.total_duration = max(0, int(total_seconds))
        self._render_progress_widgets()

    def update_now_playing(self, name: str, file_path: str, duration: int) -> None:
        is_stopped_or_sleeping = not file_path
        if is_stopped_or_sleeping:
            if name and name == self.tr.t("sleeping_status"):
                self._np_state = "sleeping"
            elif name:
                self._np_state = "stopped"
            else:
                self._np_state = "idle"
            self.now_playing_label.setText(name or self._placeholder_not_playing_text())
        else:
            self._np_state = "playing"
            prefix = self.tr.t("now_playing")
            self.now_playing_label.setText(f"{prefix} {name}".strip())

        self.current_track_path = file_path
        cur_shape = Qt.CursorShape.PointingHandCursor if file_path else Qt.CursorShape.ArrowCursor
        self.now_playing_label.setCursor(cur_shape)
        self.cover_label.setCursor(cur_shape)
        self.total_duration = max(0, int(duration))
        self.current_position = 0
        self.update_album_art(file_path)
        self._render_progress_widgets()

        if not is_stopped_or_sleeping:
            self.is_playing = True
            self.is_paused = False
            self.playback_control_btn.setEnabled(True)
            self.prev_btn.setEnabled(True)
            self.skip_btn.setEnabled(True)
            self.loop_btn.setEnabled(True)
            self.progress_bar.set_seekable(duration > 0)
            self.playback_control_btn.set_vector_icon("pause", 17)
            self.playback_control_btn.setToolTip(self.tr.t("pause"))
            if duration > 0:
                self.progress_timer.start()
            self._tray_update_playback_actions()
            self.spectrum_widget.set_active(True)
        else:
            self.is_playing = False
            self.is_paused = False
            self.playback_control_btn.setEnabled(False)
            online = bool(self.bot_thread and self.bot_thread.is_running)
            self.prev_btn.setEnabled(online)
            self.skip_btn.setEnabled(False)
            self.loop_btn.setEnabled(online)
            self.progress_bar.set_seekable(False)
            self.playback_control_btn.set_vector_icon("pause", 17)
            self.playback_control_btn.setToolTip(self.tr.t("pause"))
            self.progress_timer.stop()
            self._tray_update_playback_actions()
            self.spectrum_widget.set_active(False)

    def update_playback_button_from_discord(self, is_paused: bool) -> None:
        self.is_paused = is_paused
        if is_paused:
            self.playback_control_btn.set_vector_icon("play", 18)
            self.playback_control_btn.setToolTip(self.tr.t("resume"))
            self.progress_timer.stop()
            self.spectrum_widget.set_active(False)
        else:
            self.playback_control_btn.set_vector_icon("pause", 18)
            self.playback_control_btn.setToolTip(self.tr.t("pause"))
            if self.is_playing:
                self.progress_timer.start()
                self.spectrum_widget.set_active(True)
        self._tray_update_playback_actions()

    def _sync_volume_icon(self, vol_pct: int) -> None:
        if vol_pct <= 0:
            ic_name = "volume_x"
            col = "#ff7878"
        elif vol_pct < 50:
            ic_name = "volume_1"
            col = "#dcdcdc"
        else:
            ic_name = "volume_2"
            col = "#dcdcdc"
        self.mute_btn.setIcon(vector_icon(ic_name, 17, col))
        self.mute_btn.setIconSize(icon_size(17))

    def toggle_mute(self) -> None:
        cur = self.volume_slider.value()
        if cur > 0:
            self._pre_mute_volume = cur
            self.volume_slider.setValue(0)
        else:
            self.volume_slider.setValue(max(5, self._pre_mute_volume or 50))

    def on_volume_synced_from_bot(self, vol_pct: int) -> None:
        vol_pct = max(0, min(100, int(vol_pct)))
        if vol_pct > 0:
            self._pre_mute_volume = vol_pct
        self.volume_slider.blockSignals(True)
        self.volume_slider.setValue(vol_pct)
        self.volume_slider.blockSignals(False)
        self.volume_label.setText(f"{vol_pct}%")
        self._sync_volume_icon(vol_pct)
        self.config.volume = vol_pct / 100.0
        if self.settings_loaded:
            self.config.save_to_file()

    def on_playback_settings_synced(self, autoplay_enabled: bool, autoplay_mode: str) -> None:
        self.autoplay_check.blockSignals(True)
        self.autoplay_mode.blockSignals(True)
        self.autoplay_check.setChecked(autoplay_enabled)
        self.autoplay_mode.setCurrentIndex(0 if autoplay_mode == "shuffle" else 1)
        self.autoplay_check.blockSignals(False)
        self.autoplay_mode.blockSignals(False)
        if self.settings_loaded:
            self.config.save_to_file()

    def toggle_bot(self) -> None:
        if self.bot_thread and self.bot_thread.is_running:
            self.stop_bot(wait_blocking=False)
        else:
            self.start_bot()

    def toggle_playback(self) -> None:
        if not self.bot_thread or not self.bot_thread.is_running:
            return
        if self.is_paused:
            self.resume_playback()
        else:
            self.pause_playback()

    def pause_playback(self) -> None:
        if self.bot_thread and self.bot_thread.is_running:
            self.bot_thread.pause_signal.emit()

    def resume_playback(self) -> None:
        if self.bot_thread and self.bot_thread.is_running:
            self.bot_thread.resume_signal.emit()

    def skip_track(self) -> None:
        if self.bot_thread and self.bot_thread.is_running:
            self.bot_thread.skip_signal.emit()

    def prev_track(self) -> None:
        if self.bot_thread and self.bot_thread.is_running:
            self.bot_thread.prev_signal.emit()

    def cycle_loop_mode(self) -> None:
        if self.bot_thread and self.bot_thread.is_running:
            self.bot_thread.cycle_loop_signal.emit()

    def clear_queue(self) -> None:
        if self.bot_thread and self.bot_thread.is_running:
            self.bot_thread.clear_queue_signal.emit()

    def on_setting_changed(self, *_args) -> None:
        if self.settings_loaded:
            self.save_settings()

    def open_music_folder_from_settings(self) -> None:
        folder = self.music_folder_display.text().strip()
        if not folder or not os.path.isdir(folder):
            QMessageBox.warning(self, self.tr.t("error"), self.tr.t("folder_not_found"))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.normpath(folder)))

    def open_ffmpeg_path_from_settings(self) -> None:
        p = self.ffmpeg_display.text().strip()
        if not p:
            QMessageBox.warning(self, self.tr.t("error"), self.tr.t("folder_not_found"))
            return
        p_norm = os.path.normpath(p.replace("/", os.sep))
        if os.path.isfile(p_norm):
            self.show_in_folder(p_norm)
            return
        if os.path.isdir(p_norm):
            QDesktopServices.openUrl(QUrl.fromLocalFile(p_norm))
            return
        name = os.path.basename(p_norm)
        resolved = shutil.which(name) if name else None
        if resolved and os.path.isfile(resolved):
            self.show_in_folder(resolved)
            return
        QMessageBox.warning(self, self.tr.t("error"), self.tr.t("ffmpeg_open_failed"))

    def open_wallpaper_path_from_settings(self) -> None:
        p = self.wallpaper_path_display.text().strip()
        if p:
            p_norm = os.path.normpath(p.replace("/", os.sep))
            if os.path.isfile(p_norm):
                self.show_in_folder(p_norm)
                return
        QMessageBox.warning(self, self.tr.t("error"), self.tr.t("folder_not_found"))

    def open_web_wallpaper_path_from_settings(self) -> None:
        p = self.web_wallpaper_path_display.text().strip()
        if p:
            p_norm = os.path.normpath(p.replace("/", os.sep))
            if os.path.isfile(p_norm):
                self.show_in_folder(p_norm)
                return
        QMessageBox.warning(self, self.tr.t("error"), self.tr.t("folder_not_found"))

    def open_startup_song_path_from_settings(self) -> None:
        p = self.startup_song_path_display.text().strip()
        if p:
            p_norm = os.path.normpath(p.replace("/", os.sep))
            if os.path.isfile(p_norm):
                self.show_in_folder(p_norm)
                return
        QMessageBox.warning(self, self.tr.t("error"), self.tr.t("folder_not_found"))

    def browse_startup_song(self) -> None:
        start_dir = ""
        p = self.startup_song_path_display.text().strip()
        if p and os.path.isfile(p):
            start_dir = os.path.dirname(p)
        elif self.config.music_folder and os.path.isdir(self.config.music_folder):
            start_dir = self.config.music_folder
        patterns = " ".join("*" + ext for ext in self.config.supported_formats)
        file, _ = QFileDialog.getOpenFileName(
            self,
            self.tr.t("startup_song_file"),
            start_dir,
            f"Audio ({patterns});;All files (*.*)",
        )
        if file:
            self.startup_song_path_display.setText(file.replace("\\", "/"))
            self.save_settings()

    def browse_music_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, self.tr.t("music_folder"))
        if folder:
            folder = folder.replace("\\", "/")
            self.music_folder_display.setText(folder)
            self.config.music_folder = folder
            self.save_settings()
            self.refresh_music_list(force=False)

    def _update_ffmpeg_status_label(self) -> None:
        path = self.ffmpeg_display.text().strip()
        err_style = f"color: #ff7070; margin-left: {LABEL_COL_W + 8}px; font-size: 11px; background: transparent;"
        if not path or path == "ffmpeg":
            found = shutil.which("ffmpeg")
            if found:
                self.ffmpeg_ok_badge.setToolTip(found)
                self.ffmpeg_ok_badge.setVisible(True)
                self.ffmpeg_status_label.setVisible(False)
            else:
                self.ffmpeg_ok_badge.setVisible(False)
                self.ffmpeg_status_label.setText(self.tr.t("ffmpeg_not_found"))
                self.ffmpeg_status_label.setToolTip("")
                self.ffmpeg_status_label.setStyleSheet(err_style)
                self.ffmpeg_status_label.setVisible(True)
        elif os.path.isfile(path):
            self.ffmpeg_ok_badge.setToolTip(path)
            self.ffmpeg_ok_badge.setVisible(True)
            self.ffmpeg_status_label.setVisible(False)
        else:
            self.ffmpeg_ok_badge.setVisible(False)
            short = _shorten_path_for_status(path, 56)
            self.ffmpeg_status_label.setText(self.tr.t("ffmpeg_file_not_found").format(short))
            self.ffmpeg_status_label.setToolTip(path)
            self.ffmpeg_status_label.setStyleSheet(err_style)
            self.ffmpeg_status_label.setVisible(True)

    def autodetect_ffmpeg(self) -> None:
        detected = find_ffmpeg()
        self.ffmpeg_display.setText(detected)
        self.config.ffmpeg_path = detected
        self._update_ffmpeg_status_label()
        self.save_settings()

    def browse_ffmpeg(self) -> None:
        file, _ = QFileDialog.getOpenFileName(
            self, self.tr.t("ffmpeg"), "", "Executable (*.exe);;All files (*.*)"
        )
        if file:
            self.ffmpeg_display.setText(file.replace("\\", "/"))
            self._update_ffmpeg_status_label()
            self.save_settings()

    def update_music_wallpaper_appearance(self) -> None:
        if not hasattr(self, "music_wallpaper_widget") or not hasattr(self, "music_list"):
            return
        if hasattr(self, "wallpaper_enable_check"):
            enabled = self.wallpaper_enable_check.isChecked()
            path = self.wallpaper_path_display.text().strip()
        else:
            enabled = self.config.wallpaper_enabled
            path = (self.config.wallpaper_path or "").strip()
        active = bool(enabled and path and os.path.isfile(path))
        if active:
            self.music_wallpaper_widget.set_wallpaper(True, path)
            self.music_list.viewport().setAutoFillBackground(False)
            self.music_list.setStyleSheet(
                """
                QListWidget {
                    background-color: transparent;
                    color: #f0f0f0;
                    border: 1px solid #484848;
                    border-radius: 6px;
                    font-size: 13px;
                    padding: 3px;
                    outline: none;
                }
                QListWidget::item {
                    padding: 5px 8px;
                    border-radius: 4px;
                    margin-bottom: 1px;
                    background-color: rgba(45, 45, 45, 195);
                }
                QListWidget::item:selected {
                    background-color: rgba(9, 97, 170, 225);
                    color: #ffffff;
                }
                QListWidget::item:hover:!selected {
                    background-color: rgba(68, 68, 68, 220);
                }
                """
            )
        else:
            self.music_wallpaper_widget.set_wallpaper(False, "")
            self.music_list.viewport().setAutoFillBackground(True)
            self.music_list.setStyleSheet(
                """
                QListWidget {
                    background-color: #262626;
                    color: #ececec;
                    border: 1px solid #444444;
                    border-radius: 6px;
                    font-size: 13px;
                    padding: 3px;
                    outline: none;
                }
                QListWidget::item {
                    padding: 5px 8px;
                    border-radius: 4px;
                }
                QListWidget::item:selected {
                    background-color: #0961aa;
                    color: #ffffff;
                }
                QListWidget::item:hover:!selected {
                    background-color: #383838;
                }
                """
            )

    def browse_wallpaper(self) -> None:
        start_dir = ""
        p = self.wallpaper_path_display.text().strip()
        if p and os.path.isfile(p):
            start_dir = os.path.dirname(p)
        elif p and os.path.isdir(p):
            start_dir = p
        file, _ = QFileDialog.getOpenFileName(
            self,
            self.tr.t("wallpaper_file"),
            start_dir,
            "Images (*.png *.jpg *.jpeg *.bmp *.webp *.gif *.tif *.tiff);;All files (*.*)",
        )
        if file:
            self.wallpaper_path_display.setText(file.replace("\\", "/"))
            self.update_music_wallpaper_appearance()
            self.save_settings()

    def browse_web_wallpaper(self) -> None:
        start_dir = ""
        p = self.web_wallpaper_path_display.text().strip()
        if p and os.path.isfile(p):
            start_dir = os.path.dirname(p)
        elif p and os.path.isdir(p):
            start_dir = p
        file, _ = QFileDialog.getOpenFileName(
            self,
            self.tr.t("web_wallpaper_file"),
            start_dir,
            "Images (*.png *.jpg *.jpeg *.bmp *.webp *.gif *.tif *.tiff);;All files (*.*)",
        )
        if file:
            self.web_wallpaper_path_display.setText(file.replace("\\", "/"))
            self.save_settings()

    def _update_folder_status_from_cache(self) -> None:
        folder = self.music_folder_display.text().strip()
        base = "font-size: 11.5px; font-weight: 600; padding: 2px 8px; border-radius: 8px;"
        if not folder:
            self.folder_status.setText(self.tr.t("folder_not_selected"))
            self.folder_status.setStyleSheet(f"color: #9e9e9e; background: transparent; font-size: 11.5px;")
        elif not os.path.isdir(folder):
            self.folder_status.setText(self.tr.t("folder_not_found"))
            self.folder_status.setStyleSheet(f"color: #ff7070; background: rgba(255, 112, 112, 0.12); {base}")
        else:
            count = len(self.cached_music_files)
            self.folder_status.setText(self.tr.t("found_files").format(count))
            self.folder_status.setStyleSheet(
                f"color: #81c784; background: rgba(76, 175, 80, 0.14); border: 1px solid rgba(76, 175, 80, 0.3); {base}"
                if count > 0
                else "color: #9e9e9e; background: transparent; font-size: 11.5px;"
            )

    def update_volume(self, value: int) -> None:
        if value > 0:
            self._pre_mute_volume = value
        self.volume_label.setText(f"{value}%")
        self._sync_volume_icon(value)
        self.config.volume = value / 100.0
        if self.bot_thread and self.bot_thread.is_running:
            self.bot_thread.update_volume_signal.emit(self.config.volume)
        self.on_setting_changed()

    def save_settings(self) -> None:
        prev_autoplay = self.config.autoplay_enabled
        prev_mode = self.config.autoplay_mode
        prev_exclude = self.config.exclude_repeats

        self.config.token = self.token_input.text().strip()
        self.config.discord_enabled = self.discord_enable_check.isChecked()
        self.config.music_folder = self.music_folder_display.text().strip()
        self.config.ffmpeg_path = self.ffmpeg_display.text().strip() or "ffmpeg"
        self.config.autoplay_enabled = self.autoplay_check.isChecked()
        self.config.autoplay_mode = "shuffle" if self.autoplay_mode.currentIndex() == 0 else "sequential"
        self.config.language = "ru" if self.language_combo.currentIndex() == 0 else "en"
        self.config.autostart = self.autostart_check.isChecked()
        self.config.show_album_art = self.show_album_art_check.isChecked()
        self.config.exclude_repeats = self.exclude_repeats_check.isChecked()
        self.config.normalize_audio = self.normalize_audio_check.isChecked()
        self.config.restore_session = self.restore_session_check.isChecked()
        self.config.wallpaper_enabled = self.wallpaper_enable_check.isChecked()
        self.config.wallpaper_path = self.wallpaper_path_display.text().strip()
        self.config.web_wallpaper_enabled = self.web_wallpaper_enable_check.isChecked()
        self.config.web_wallpaper_path = self.web_wallpaper_path_display.text().strip()
        self.config.startup_song_path = self.startup_song_path_display.text().strip()
        self.update_music_wallpaper_appearance()

        if self.settings_loaded and self.bot_thread and self.bot_thread.is_running:
            mode_or_exclude_changed = (
                prev_mode != self.config.autoplay_mode or prev_exclude != self.config.exclude_repeats
            )
            if mode_or_exclude_changed or prev_autoplay != self.config.autoplay_enabled:
                self.bot_thread.on_autoplay_settings_changed_from_gui(reset_temp=mode_or_exclude_changed)

        self.config.role_control_enabled = self.enable_role_protection.isChecked()
        self._update_access_summary_pills()

        self.config.auto_connect_enabled = self.auto_connect_check.isChecked()
        self.config.web_enabled = self.web_enable_check.isChecked()
        self.config.web_pin = self.web_pin_input.text().strip()
        try:
            self.config.web_port = max(1, min(65535, int(self.web_port_input.text().strip())))
        except ValueError:
            self.config.web_port = 8080

        self.config.reconnect_enabled = self.reconnect_check.isChecked()
        try:
            self.config.reconnect_delay = max(1, int(self.reconnect_delay_input.text().strip()))
        except ValueError:
            self.config.reconnect_delay = 5
        try:
            self.config.reconnect_max = max(0, int(self.reconnect_max_input.text().strip()))
        except ValueError:
            self.config.reconnect_max = 0

        self.config.empty_channel_action = EMPTY_CH_INDEX_TO_ACTION.get(
            self.empty_ch_action_combo.currentIndex(), "sleep"
        )
        try:
            self.config.empty_channel_timeout = max(1, int(self.empty_ch_timeout_input.text().strip()))
        except ValueError:
            self.config.empty_channel_timeout = 1

        self.config.follow_mode = self.follow_mode_combo.currentIndex()
        self.config.follow_user_id = self.follow_user_id_input.text().strip()

        if self.loaded_guild_id and self.loaded_voice_channel_id and self.loaded_text_channel_id:
            self.config.default_guild_id = self.loaded_guild_id
            self.config.default_voice_channel_id = self.loaded_voice_channel_id
            self.config.default_text_channel_id = self.loaded_text_channel_id
        else:
            guild_id = self.server_combo.currentData()
            voice_channel_id = self.voice_channel_combo.currentData()
            text_channel_id = self.text_channel_combo.currentData()
            if guild_id and voice_channel_id and text_channel_id and self.settings_loaded:
                self.config.default_guild_id = guild_id
                self.config.default_voice_channel_id = voice_channel_id
                self.config.default_text_channel_id = text_channel_id
                self.loaded_guild_id = guild_id
                self.loaded_voice_channel_id = voice_channel_id
                self.loaded_text_channel_id = text_channel_id

        self.config.save_to_file()

    def load_settings(self) -> None:
        loaded_from_disk = self.config.load_from_file()
        widgets_to_block = [
            self.discord_enable_check,
            self.token_input,
            self.volume_slider,
            self.autoplay_check,
            self.autoplay_mode,
            self.language_combo,
            self.autostart_check,
            self.show_album_art_check,
            self.wallpaper_enable_check,
            self.web_wallpaper_enable_check,
            self.exclude_repeats_check,
            self.normalize_audio_check,
            self.restore_session_check,
            self.enable_role_protection,
            self.auto_connect_check,
            self.server_combo,
            self.voice_channel_combo,
            self.text_channel_combo,
            self.web_enable_check,
            self.web_pin_input,
            self.web_port_input,
            self.reconnect_check,
            self.reconnect_delay_input,
            self.reconnect_max_input,
            self.empty_ch_action_combo,
            self.empty_ch_timeout_input,
            self.follow_mode_combo,
            self.follow_user_id_input,
        ]
        for w in widgets_to_block:
            w.blockSignals(True)

        self.discord_enable_check.setChecked(self.config.discord_enabled)
        self.discord_body_widget.setEnabled(self.config.discord_enabled)
        self.token_input.setText(self.config.token)
        self.music_folder_display.setText(self.config.music_folder)
        _ffmpeg = self.config.ffmpeg_path or "ffmpeg"
        if _ffmpeg == "ffmpeg" or not os.path.isfile(_ffmpeg):
            _ffmpeg = find_ffmpeg()
            self.config.ffmpeg_path = _ffmpeg
        self.ffmpeg_display.setText(_ffmpeg)
        vol_int = int(round(self.config.volume * 100))
        if vol_int > 0:
            self._pre_mute_volume = vol_int
        self.volume_slider.setValue(vol_int)
        self.volume_label.setText(f"{vol_int}%")
        self._sync_volume_icon(vol_int)
        self.autoplay_check.setChecked(self.config.autoplay_enabled)
        self.language_combo.setCurrentIndex(0 if self.config.language == "ru" else 1)
        self.autostart_check.setChecked(self.config.autostart)
        self.show_album_art_check.setChecked(self.config.show_album_art)
        self.wallpaper_enable_check.setChecked(self.config.wallpaper_enabled)
        self.wallpaper_path_display.setText(self.config.wallpaper_path or "")
        self.web_wallpaper_enable_check.setChecked(self.config.web_wallpaper_enabled)
        self.web_wallpaper_path_display.setText(self.config.web_wallpaper_path or "")
        self.startup_song_path_display.setText(self.config.startup_song_path or "")
        self.exclude_repeats_check.setChecked(self.config.exclude_repeats)
        self.normalize_audio_check.setChecked(self.config.normalize_audio)
        self.restore_session_check.setChecked(self.config.restore_session)

        self.enable_role_protection.setChecked(self.config.role_control_enabled)
        self._update_access_summary_pills()
        self.toggle_role_inputs()

        self.web_enable_check.setChecked(self.config.web_enabled)
        self.web_pin_input.setText(self.config.web_pin)
        self.web_port_input.setText(str(self.config.web_port))

        self.reconnect_check.setChecked(self.config.reconnect_enabled)
        self.reconnect_delay_input.setText(str(self.config.reconnect_delay))
        self.reconnect_max_input.setText(str(self.config.reconnect_max))

        self.empty_ch_action_combo.setCurrentIndex(
            EMPTY_CH_ACTION_TO_INDEX.get(self.config.empty_channel_action, 2)
        )
        self.empty_ch_timeout_input.setText(str(self.config.empty_channel_timeout))
        self.follow_mode_combo.setCurrentIndex(self.config.follow_mode)
        self.follow_user_id_input.setText(self.config.follow_user_id)
        self.follow_user_id_input.setVisible(self.config.follow_mode == 2)

        self.loaded_auto_connect = self.config.auto_connect_enabled
        self.loaded_guild_id = self.config.default_guild_id
        self.loaded_voice_channel_id = self.config.default_voice_channel_id
        self.loaded_text_channel_id = self.config.default_text_channel_id
        self.auto_connect_check.setChecked(self.loaded_auto_connect)

        self.tr.set_language(self.config.language)

        for w in widgets_to_block:
            w.blockSignals(False)

        self.update_ui_language()
        self.update_music_wallpaper_appearance()
        self._update_ffmpeg_status_label()
        self.settings_loaded = True
        if loaded_from_disk and self.config.music_folder:
            self.refresh_music_list(force=False)

    def refresh_music_list(self, force: bool = False) -> None:
        folder = self.config.music_folder
        if not folder or not os.path.isdir(folder):
            self.update_music_list([])
            return
        if self._scan_worker is not None and self._scan_worker.isRunning():
            return
        self.refresh_btn.setEnabled(False)
        self.refresh_btn.start_spin()
        self._scan_worker = LibraryScanWorker(self.config, force=force, parent=self)
        self._scan_worker.scanned.connect(self._on_background_scan_finished)
        self._scan_worker.start()

    def _on_background_scan_finished(self, files: list[dict]) -> None:
        self.refresh_btn.stop_spin()
        self.refresh_btn.setEnabled(True)
        self.update_music_list(files)
        if self.bot_thread and self.bot_thread.is_running:
            self.bot_thread.apply_scanned_files(files, reset_playlists=True)

    def update_music_list(self, files: list[dict]) -> None:
        self.music_list.setUpdatesEnabled(False)
        self.music_list.clear()
        self.cached_music_files = files
        for f in files:
            item = QListWidgetItem(f["display_name"])
            item.setData(Qt.ItemDataRole.UserRole, f["path"])
            self.music_list.addItem(item)
        self.music_list.setUpdatesEnabled(True)
        self._update_folder_status_from_cache()
        self.filter_music_list()

    def filter_music_list(self) -> None:
        raw_query = self.search_input.text().strip().lower()
        tokens = [tok for tok in raw_query.split() if tok]
        visible_count = 0
        total = self.music_list.count()

        for i in range(total):
            item = self.music_list.item(i)
            if not tokens:
                match = True
            elif i < len(self.cached_music_files):
                f = self.cached_music_files[i]
                haystack = f"{f['display_name']} {f['relative']}".lower()
                match = all(tok in haystack for tok in tokens)
            else:
                haystack = item.text().lower()
                match = all(tok in haystack for tok in tokens)
            item.setHidden(not match)
            if not match and item.isSelected():
                item.setSelected(False)
            if match:
                visible_count += 1

        self._update_music_stats_label()

    def log_message(self, message: str, is_error: bool = False) -> None:
        try:
            lg = logging.getLogger("LocalMusicBot")
            (lg.error if is_error else lg.info)(message)
        except Exception:
            pass
        self.logs_text.append(message)
        cursor = self.logs_text.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.logs_text.setTextCursor(cursor)

    def python_output(self, text: str) -> None:
        line = text.rstrip()
        if not line:
            return
        try:
            logging.getLogger("LocalMusicBot").error(line)
        except Exception:
            pass
        self.errors_text.append(line)
        cursor = self.errors_text.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.errors_text.setTextCursor(cursor)

    def _bot_ui_considered_online(self) -> bool:
        return (
            self.bot_thread is not None
            and not self._starting_bot
            and not self._stopping_bot
            and self.bot_thread.is_running
        )

    def update_bot_status(self, is_running: bool) -> None:
        if is_running:
            self._starting_bot = False
            self.status_light.setPixmap(_status_dot_pixmap("#4CAF50"))
            self.status_text.setText(self.tr.t("bot_running"))
            self.bot_control_btn.setToolTip(self.tr.t("stop"))
            self.bot_control_btn.default_color = "#c2160a"
            self.bot_control_btn.hover_color = "#e02416"
            self.bot_control_btn.set_vector_icon("stop", 17)
            self.bot_control_btn.update_style()
            self.bot_control_btn.setEnabled(True)
            self.prev_btn.setEnabled(True)
            self.loop_btn.setEnabled(True)
            self.queue_clear_btn.setEnabled(True)
            self.server_combo.setEnabled(True)
            self.voice_channel_combo.setEnabled(True)
            self.text_channel_combo.setEnabled(True)
            self.refresh_channels_btn.setEnabled(True)
        else:
            self._starting_bot = False
            self._np_state = "idle"
            self.status_light.setPixmap(_status_dot_pixmap("#ff6b6b"))
            self.status_text.setText(self.tr.t("bot_stopped_status"))
            self.bot_control_btn.setToolTip(self.tr.t("start"))
            self.bot_control_btn.default_color = "#00802b"
            self.bot_control_btn.hover_color = "#00a838"
            self.bot_control_btn.set_vector_icon("power", 17)
            self.bot_control_btn.update_style()
            if not self._stopping_bot:
                self.bot_control_btn.setEnabled(True)
            self.playback_control_btn.setEnabled(False)
            self.playback_control_btn.set_vector_icon("pause", 17)
            self.prev_btn.setEnabled(False)
            self.skip_btn.setEnabled(False)
            self.loop_btn.setEnabled(False)
            self.loop_mode = "off"
            self._sync_loop_button()
            self.progress_bar.set_seekable(False)
            self.queue_clear_btn.setEnabled(False)
            self._render_queue_snapshot(None)
            self.now_playing_label.setText(self._placeholder_not_playing_text())
            self.is_playing = False
            self.is_paused = False
            self.progress_timer.stop()
            self.progress_bar.setValue(0)
            self.current_time_label.setText("0:00")
            self.total_time_label.setText("0:00")
            self._set_default_cover_icon()
            self.bot_name_label.setVisible(False)
            self.bot_name_label.setText("")
            self.autoplay_indicator.setText("")
            self.autoplay_indicator.setVisible(False)
            self.server_combo.setEnabled(False)
            self.voice_channel_combo.setEnabled(False)
            self.text_channel_combo.setEnabled(False)
            self.refresh_channels_btn.setEnabled(False)
            self._tray_update_playback_actions()
            self.spectrum_widget.set_active(False)
            self.reconnect_status_label.setText("")

    def _on_discord_enable_toggled(self) -> None:
        enabled = self.discord_enable_check.isChecked()
        self.discord_body_widget.setEnabled(enabled)
        if not enabled and not self.web_enable_check.isChecked():
            self.web_enable_check.setChecked(True)
        self.on_setting_changed()

    def start_bot(self) -> None:
        discord_on = self.discord_enable_check.isChecked()
        if discord_on and not self.token_input.text().strip():
            QMessageBox.warning(self, self.tr.t("error"), self.tr.t("enter_token"))
            return
        folder = self.music_folder_display.text().strip()
        if not folder or not os.path.isdir(folder):
            QMessageBox.warning(self, self.tr.t("error"), self.tr.t("select_folder"))
            return
        if not discord_on and not self.web_enable_check.isChecked():
            self.web_enable_check.setChecked(True)

        self._starting_bot = True
        self.bot_control_btn.setEnabled(False)
        self.save_settings()
        self.bot_thread = DiscordBotThread(
            self.config, self.tr, initial_files=self.cached_music_files
        )
        self.bot_thread.log_signal.connect(self.log_message)
        self.bot_thread.error_signal.connect(self.python_output)
        self.bot_thread.music_list_updated.connect(self.update_music_list)
        self.bot_thread.status_changed.connect(self.update_bot_status)
        self.bot_thread.now_playing.connect(self.update_now_playing)
        self.bot_thread.update_progress_signal.connect(self.on_bot_progress_updated)
        self.bot_thread.volume_synced_signal.connect(self.on_volume_synced_from_bot)
        self.bot_thread.playback_settings_synced_signal.connect(self.on_playback_settings_synced)
        self.bot_thread.loop_mode_changed_signal.connect(self.on_loop_mode_synced)
        self.bot_thread.bot_info_signal.connect(self.update_bot_info)
        self.bot_thread.guilds_updated.connect(self.update_guilds_list)
        self.bot_thread.pause_state_signal.connect(self.update_playback_button_from_discord)
        self.bot_thread.reconnect_signal.connect(self.on_reconnect_signal)
        self.bot_thread.queue_updated.connect(self._render_queue_snapshot)
        self.bot_thread.web_stop_requested.connect(
            lambda: self.stop_bot(wait_blocking=False), Qt.ConnectionType.QueuedConnection
        )
        self.bot_thread.finished.connect(self._on_bot_thread_finished)
        self.bot_thread.start()
        self.log_message(self.tr.t("initializing"))

    def on_reconnect_signal(self, attempt: int, max_attempts: int) -> None:
        if attempt <= 0:
            self.reconnect_status_label.setText("")
            return
        if max_attempts > 0:
            msg = self.tr.t("reconnect_status").format(attempt, max_attempts)
        else:
            msg = self.tr.t("reconnect_status_inf").format(attempt)
        self.reconnect_status_label.setText(msg)

    # ─────────────────────────────────────────────────────────────
    #  Вкладка «Очередь» (отображение и управление элементами)
    # ─────────────────────────────────────────────────────────────
    def _selected_queue_payloads(self) -> list[dict]:
        selected = sorted(self.queue_list.selectedItems(), key=lambda it: self.queue_list.row(it))
        result: list[dict] = []
        for item in selected:
            data = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(data, dict) and data.get("path"):
                result.append(data)
        return result

    def _selected_queue_payload(self) -> Optional[dict]:
        payloads = self._selected_queue_payloads()
        if payloads:
            return payloads[0]
        item = self.queue_list.currentItem()
        if not item:
            return None
        data = item.data(Qt.ItemDataRole.UserRole)
        return data if isinstance(data, dict) and data.get("path") else None

    def _on_queue_selection_changed(self) -> None:
        payloads = self._selected_queue_payloads()
        online = bool(self.bot_thread and self.bot_thread.is_running)
        can_act = bool(online and payloads)
        can_remove = bool(
            can_act and any(p.get("source") in ("user", "auto", "temp_playlist") for p in payloads)
        )
        self.queue_next_btn.setEnabled(can_act)
        self.queue_remove_btn.setEnabled(can_remove)

    def _add_queue_header_item(self, text: str, color: str) -> None:
        hdr = QListWidgetItem(text)
        hdr.setFlags(Qt.ItemFlag.NoItemFlags)
        fnt = QFont("Segoe UI", 9, QFont.Weight.Bold)
        hdr.setFont(fnt)
        hdr.setForeground(QBrush(QColor(color)))
        hdr.setBackground(QBrush(QColor("#2c2c2c")))
        self.queue_list.addItem(hdr)

    def _render_queue_snapshot(self, snapshot: Optional[dict]) -> None:
        online = bool(self.bot_thread and self.bot_thread.is_running)
        if not online:
            snapshot = None
        self._last_queue_snapshot = snapshot

        user_items = (snapshot or {}).get("user_items", [])
        user_total = int((snapshot or {}).get("user_total", len(user_items)))
        auto_items = (snapshot or {}).get("auto_items", [])
        auto_total = int((snapshot or {}).get("auto_total", len(auto_items)))
        autoplay_on = bool((snapshot or {}).get("autoplay_enabled", self.config.autoplay_enabled))
        auto_random_live = bool((snapshot or {}).get("auto_random_live", False))

        if self.tabs.count() >= 2:
            self.tabs.setTabText(
                1,
                self.tr.t("queue_tab_count").format(user_total)
                if user_total > 0
                else self.tr.t("queue_tab"),
            )

        self.queue_user_badge.setText(self.tr.t("queue_user_pill").format(user_total))
        if not autoplay_on:
            self.queue_auto_badge.setText(self.tr.t("queue_auto_off_pill"))
            self.queue_auto_badge.setStyleSheet(
                """
                QLabel {
                    color: #9e9e9e; background-color: #353535; border: 1px solid #4a4a4a;
                    border-radius: 10px; font-size: 12px; font-weight: 600; padding: 3px 10px;
                }
                """
            )
        elif auto_random_live and not auto_items:
            self.queue_auto_badge.setText(self.tr.t("queue_auto_random_pill"))
            self.queue_auto_badge.setStyleSheet(
                """
                QLabel {
                    color: #81c784; background-color: rgba(76, 175, 80, 0.14);
                    border: 1px solid rgba(76, 175, 80, 0.32);
                    border-radius: 10px; font-size: 12px; font-weight: 600; padding: 3px 10px;
                }
                """
            )
        else:
            self.queue_auto_badge.setText(self.tr.t("queue_auto_pill").format(auto_total))
            self.queue_auto_badge.setStyleSheet(
                """
                QLabel {
                    color: #81c784; background-color: rgba(76, 175, 80, 0.14);
                    border: 1px solid rgba(76, 175, 80, 0.32);
                    border-radius: 10px; font-size: 12px; font-weight: 600; padding: 3px 10px;
                }
                """
            )

        prev_payloads = self._selected_queue_payloads()
        prev_keys = {(p.get("source"), p.get("path")) for p in prev_payloads}

        self.queue_list.setUpdatesEnabled(False)
        self.queue_list.clear()

        if not online:
            ph = QListWidgetItem(self.tr.t("queue_bot_offline_placeholder"))
            ph.setFlags(Qt.ItemFlag.NoItemFlags)
            ph.setForeground(QBrush(QColor("#888888")))
            self.queue_list.addItem(ph)
        elif not user_items and not auto_items:
            msg = (
                self.tr.t("queue_auto_random_pill")
                if (autoplay_on and auto_random_live)
                else self.tr.t("queue_empty_placeholder")
            )
            ph = QListWidgetItem(msg)
            ph.setFlags(Qt.ItemFlag.NoItemFlags)
            ph.setForeground(QBrush(QColor("#888888")))
            self.queue_list.addItem(ph)
        else:
            if user_items:
                self._add_queue_header_item(
                    self.tr.t("queue_section_user").format(user_total), "#64B5F6"
                )
                for pos, entry in enumerate(user_items, 1):
                    dur = entry.get("duration", 0)
                    dur_suffix = f"   [{self.format_time(dur)}]" if dur > 0 else ""
                    txt = f"{pos}.  {entry['name']}{dur_suffix}"
                    it = QListWidgetItem(txt)
                    it.setData(Qt.ItemDataRole.UserRole, entry)
                    it.setForeground(QBrush(QColor("#f5f5f5")))
                    self.queue_list.addItem(it)

            if auto_items:
                shown_lbl = (
                    f"{len(auto_items)} / {auto_total}"
                    if auto_total > len(auto_items)
                    else str(auto_total)
                )
                self._add_queue_header_item(
                    self.tr.t("queue_section_auto").format(shown_lbl), "#81c784"
                )
                for pos, entry in enumerate(auto_items, 1):
                    dur = entry.get("duration", 0)
                    dur_suffix = f"   [{self.format_time(dur)}]" if dur > 0 else ""
                    txt = f"{pos}.  {entry['name']}{dur_suffix}"
                    it = QListWidgetItem(txt)
                    it.setData(Qt.ItemDataRole.UserRole, entry)
                    it.setForeground(QBrush(QColor("#c4c4c4")))
                    self.queue_list.addItem(it)

            if prev_keys:
                first_row = None
                for row in range(self.queue_list.count()):
                    it = self.queue_list.item(row)
                    d = it.data(Qt.ItemDataRole.UserRole)
                    if isinstance(d, dict) and (d.get("source"), d.get("path")) in prev_keys:
                        it.setSelected(True)
                        if first_row is None:
                            first_row = row
                if first_row is not None:
                    self.queue_list.setCurrentRow(first_row)

        self.queue_list.setUpdatesEnabled(True)
        self._on_queue_selection_changed()

    def _dispatch_queue_item_action(self, action: str, payload: Optional[dict] = None) -> None:
        if not self.bot_thread or not self.bot_thread.is_running:
            return
        data = payload or self._selected_queue_payload()
        if not data:
            return
        self.bot_thread.queue_item_action_signal.emit(
            action,
            str(data.get("source") or "user"),
            int(data.get("index") or 0),
            str(data.get("path") or ""),
        )

    def play_selected_queue_item_now(self, _item: Optional[QListWidgetItem] = None) -> None:
        self._dispatch_queue_item_action("play_now")

    def move_selected_queue_item_next(self) -> None:
        if not self.bot_thread or not self.bot_thread.is_running:
            return
        payloads = self._selected_queue_payloads()
        if len(payloads) > 1:
            self.bot_thread.bulk_queue_action_signal.emit("move_next", payloads)
        elif len(payloads) == 1:
            self._dispatch_queue_item_action("move_next", payloads[0])

    def remove_selected_queue_item(self) -> None:
        if not self.bot_thread or not self.bot_thread.is_running:
            return
        payloads = [
            p for p in self._selected_queue_payloads() if p.get("source") in ("user", "auto", "temp_playlist")
        ]
        if len(payloads) > 1:
            self.bot_thread.bulk_queue_action_signal.emit("remove", payloads)
        elif len(payloads) == 1:
            self._dispatch_queue_item_action("remove", payloads[0])

    def show_queue_context_menu(self, position) -> None:
        item = self.queue_list.itemAt(position)
        if not item:
            return
        payload = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(payload, dict) or not payload.get("path"):
            return
        if not self.bot_thread or not self.bot_thread.is_running:
            return

        if not item.isSelected():
            self.queue_list.clearSelection()
            item.setSelected(True)
            self.queue_list.setCurrentItem(item)

        payloads = self._selected_queue_payloads()
        if not payloads:
            payloads = [payload]

        menu = QMenu()
        menu.setStyleSheet(
            """
            QMenu {
                background-color: #343434;
                color: #ececec;
                border: 1px solid #525252;
                border-radius: 6px;
                padding: 5px;
            }
            QMenu::item { padding: 5px 20px; border: none; border-radius: 4px; }
            QMenu::item:selected { background-color: #4a4a4a; }
            QMenu::separator { height: 1px; background-color: #4c4c4c; margin: 5px 6px; }
            """
        )

        if len(payloads) > 1:
            n = len(payloads)
            move_next_act = CustomAction(
                self.tr.t("queue_ctx_move_next_multi").format(n), self, icon_name="play_next", icon_color="#64B5F6"
            )
            move_next_act.triggered.connect(
                lambda: self.bot_thread.bulk_queue_action_signal.emit("move_next", payloads)
            )
            menu.addAction(move_next_act)

            removable = [p for p in payloads if p.get("source") in ("user", "auto", "temp_playlist")]
            if removable:
                remove_act = CustomAction(
                    self.tr.t("queue_ctx_remove_multi").format(len(removable)),
                    self,
                    icon_name="x",
                    icon_color="#ff7878",
                )
                remove_act.triggered.connect(
                    lambda: self.bot_thread.bulk_queue_action_signal.emit("remove", removable)
                )
                menu.addAction(remove_act)

            menu.exec(self.queue_list.mapToGlobal(position))
            return

        payload = payloads[0]
        found_path = payload["path"]
        display_name = payload.get("name") or os.path.basename(found_path)
        album_art = get_album_art(found_path) if (found_path and self.config.show_album_art) else None

        if album_art and not album_art.isNull():
            cover_widget = QWidget()
            cover_layout = QHBoxLayout(cover_widget)
            cover_layout.setContentsMargins(6, 6, 6, 6)
            cover_layout.setSpacing(10)

            cover_label = QLabel()
            cover_label.setPixmap(_rounded_pixmap(album_art, 76, radius=7))
            cover_label.setFixedSize(76, 76)
            cover_layout.addWidget(cover_label)

            text_label = QLabel(display_name)
            text_label.setStyleSheet("color: #42A5F5; font-weight: 700; font-size: 13px;")
            text_label.setWordWrap(True)
            cover_layout.addWidget(text_label, 1)

            cover_widget.setStyleSheet("QWidget { background-color: #2b2b2b; border-bottom: 1px solid #484848; }")
            cover_action = QWidgetAction(menu)
            cover_action.setDefaultWidget(cover_widget)
            menu.addAction(cover_action)

        play_now_act = CustomAction(self.tr.t("play_now"), self, icon_name="play", icon_color="#81c784")
        play_now_act.triggered.connect(lambda: self._dispatch_queue_item_action("play_now", payload))
        menu.addAction(play_now_act)

        move_next_act = CustomAction(self.tr.t("queue_ctx_move_next"), self, icon_name="play_next", icon_color="#64B5F6")
        move_next_act.triggered.connect(lambda: self._dispatch_queue_item_action("move_next", payload))
        menu.addAction(move_next_act)

        if payload.get("source") in ("user", "auto", "temp_playlist"):
            remove_act = CustomAction(self.tr.t("queue_ctx_remove"), self, icon_name="x", icon_color="#ff7878")
            remove_act.triggered.connect(lambda: self._dispatch_queue_item_action("remove", payload))
            menu.addAction(remove_act)

        if os.path.exists(found_path):
            menu.addSeparator()
            folder_act = CustomAction(self.tr.t("show_in_folder"), self, icon_name="folder")
            folder_act.triggered.connect(lambda: self.show_in_folder(found_path))
            menu.addAction(folder_act)

        menu.exec(self.queue_list.mapToGlobal(position))

    def open_web_interface(self) -> None:
        try:
            port = int(self.web_port_input.text().strip())
        except ValueError:
            port = 8080
        QDesktopServices.openUrl(QUrl(f"http://localhost:{port}"))

    def stop_bot(self, wait_blocking: bool = False) -> None:
        if not self.bot_thread:
            self.update_bot_status(False)
            return

        self._stopping_bot = True
        self.bot_control_btn.setEnabled(False)
        thread = self.bot_thread
        thread.stop()

        if wait_blocking:
            if not thread.wait(5000) and thread.loop and thread.loop.is_running():
                try:
                    thread.loop.call_soon_threadsafe(thread.loop.stop)
                except Exception:
                    pass
                thread.wait(1500)
            self._finalize_stopped_thread(thread)
        else:
            QTimer.singleShot(4000, lambda t=thread: self._finalize_stopped_thread(t))

    def _on_bot_thread_finished(self) -> None:
        sender_thread = self.sender()
        self._finalize_stopped_thread(sender_thread or self.bot_thread)

    def _finalize_stopped_thread(self, thread) -> None:
        if thread is not None and thread is self.bot_thread:
            if thread.isRunning():
                return
            self.bot_thread = None
            was_stopping = self._stopping_bot
            self._stopping_bot = False
            self.update_bot_status(False)
            if was_stopping:
                self.log_message(self.tr.t("bot_stopped"))

    def _tray_toggle_playback(self) -> None:
        if self.is_paused:
            self.resume_playback()
        else:
            self.pause_playback()

    def _tray_update_playback_actions(self) -> None:
        if not self._tray_icon:
            return
        playing = self.is_playing
        self._tray_pause_action.setEnabled(playing)
        self._tray_skip_action.setEnabled(playing)
        self._tray_pause_action.setIcon(vector_icon("play" if self.is_paused else "pause", 15))
        self._tray_pause_action.setText(
            self.tr.t("tray_resume") if self.is_paused else self.tr.t("tray_pause")
        )

    def _tray_show_window(self) -> None:
        self.showNormal()
        self.activateWindow()
        self.raise_()
        QTimer.singleShot(100, self._apply_taskbar_icon)

    def _on_tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._tray_show_window()

    def _tray_quit(self) -> None:
        self._force_quit = True
        self.close()

    def _should_minimize_to_tray(self) -> bool:
        return bool(
            self._tray_icon
            and self._tray_icon.isVisible()
            and not getattr(self, "_force_quit", False)
            and self.bot_thread
            and self.bot_thread.is_running
            and (
                not self.config.discord_enabled
                or self.is_playing
                or self.is_paused
                or self._np_state in ("playing", "sleeping")
            )
        )

    def closeEvent(self, event) -> None:
        if self._should_minimize_to_tray():
            event.ignore()
            self.hide()
            self._tray_icon.showMessage(
                "Local Music Bot",
                self.tr.t("tray_minimized"),
                QSystemTrayIcon.MessageIcon.Information,
                2000,
            )
            return

        if self.bot_thread and self.bot_thread.is_running:
            msg_parent = self if self.isVisible() else None
            msg_box = QMessageBox(msg_parent)
            if msg_parent is None:
                msg_box.setWindowFlags(msg_box.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
                msg_box.setWindowIcon(self.windowIcon())
            msg_box.setWindowTitle(self.tr.t("confirm_close_title"))
            msg_box.setText(self.tr.t("confirm_close_message"))
            msg_box.setIcon(QMessageBox.Icon.Question)
            msg_box.addButton(self.tr.t("yes"), QMessageBox.ButtonRole.YesRole)
            no_button = msg_box.addButton(self.tr.t("no"), QMessageBox.ButtonRole.NoRole)
            msg_box.setDefaultButton(no_button)
            msg_box.exec()
            if msg_box.clickedButton() == no_button:
                self._force_quit = False
                event.ignore()
                return

        self.save_settings()
        self.stop_bot(wait_blocking=True)
        ipc_server = getattr(self, "_ipc_server", None)
        if ipc_server is not None:
            try:
                ipc_server.close()
            except Exception:
                pass
            QLocalServer.removeServer(SINGLE_INSTANCE_KEY)
        if self._tray_icon:
            self._tray_icon.hide()
            self._tray_icon.deleteLater()
            self._tray_icon = None
        sys.stderr = sys.__stderr__
        event.accept()
        QApplication.quit()


def main() -> None:
    ensure_app_file_logging()
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setFont(QFont("Segoe UI", 10))

    probe = QLocalSocket()
    probe.connectToServer(SINGLE_INSTANCE_KEY)
    if probe.waitForConnected(250):
        probe.write(b"SHOW")
        probe.waitForBytesWritten(250)
        probe.disconnectFromServer()
        return

    QLocalServer.removeServer(SINGLE_INSTANCE_KEY)
    ipc_server = QLocalServer(app)

    app.setStyle("Fusion")
    _icon_path = resolve_icon_path()
    if os.path.isfile(_icon_path):
        app.setWindowIcon(QIcon(_icon_path))
    app.setStyleSheet(
        """
        QMainWindow { background-color: #2b2b2b; }
        QSplitter::handle {
            background-color: transparent;
            margin: 4px 3px;
            border-left: 1px solid #3f3f3f;
        }
        QSplitter::handle:hover {
            border-left: 1px solid #2196F3;
        }
        QScrollBar:vertical {
            border: none;
            background: #2f2f2f;
            width: 8px;
            border-radius: 4px;
        }
        QScrollBar::handle:vertical {
            background: #5a5a5a;
            border-radius: 4px;
            min-height: 24px;
        }
        QScrollBar::handle:vertical:hover { background: #2196F3; }
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
        QScrollBar:horizontal {
            border: none;
            background: #2f2f2f;
            height: 8px;
            border-radius: 4px;
        }
        QScrollBar::handle:horizontal {
            background: #5a5a5a;
            border-radius: 4px;
            min-width: 24px;
        }
        QScrollBar::handle:horizontal:hover { background: #2196F3; }
        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0px; }
        QAbstractScrollArea::corner { background: transparent; }
        QToolTip {
            background-color: #363636;
            color: #f0f0f0;
            border: 1px solid #585858;
            padding: 4px 6px;
            border-radius: 4px;
        }
        QMessageBox { background-color: #2b2b2b; color: #ececec; }
        QMessageBox QLabel { color: #ececec; font-size: 13px; }
        QMessageBox QPushButton {
            background-color: #3c3c3c;
            color: #f0f0f0;
            border: 1px solid #555;
            border-radius: 5px;
            padding: 6px 14px;
            min-width: 72px;
            font-weight: 600;
        }
        QMessageBox QPushButton:hover { background-color: #0961aa; border-color: #2196F3; }
        """
    )

    window = MainWindow()
    screen = app.primaryScreen()
    if screen is not None:
        avail = screen.availableGeometry()
        w = min(window.width(), max(1060, avail.width() - 60))
        h = min(window.height(), max(720, avail.height() - 60))
        window.resize(w, h)
        window.move(
            avail.x() + (avail.width() - w) // 2,
            avail.y() + (avail.height() - h) // 2,
        )

    if ipc_server.listen(SINGLE_INSTANCE_KEY):
        window._ipc_server = ipc_server

        def _on_ipc_connection() -> None:
            conn = ipc_server.nextPendingConnection()
            if conn is not None:
                conn.waitForReadyRead(200)
                conn.close()
            window._tray_show_window()

        def _cleanup_ipc() -> None:
            try:
                ipc_server.close()
            except Exception:
                pass
            QLocalServer.removeServer(SINGLE_INSTANCE_KEY)

        ipc_server.newConnection.connect(_on_ipc_connection)
        app.aboutToQuit.connect(_cleanup_ipc)

    window.show()
    window.raise_()
    window.activateWindow()
    sys.exit(app.exec())
