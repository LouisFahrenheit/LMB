import atexit

from PyQt6.QtCore import QByteArray, QRectF, QSize, Qt
from PyQt6.QtGui import QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer

# 24x24 vector icon primitives (stroke-based, rounded caps & joins)
_SVG_PATHS: dict[str, str] = {
    "power": (
        '<path d="M12 2v10"/>'
        '<path d="M18.4 6.6a9 9 0 1 1-12.77.04"/>'
    ),
    "stop": (
        '<rect x="6" y="6" width="12" height="12" rx="2" fill="{color}" stroke="{color}"/>'
    ),
    "play": (
        '<polygon points="7 4 20 12 7 20 7 4" fill="{color}" stroke="{color}"/>'
    ),
    "pause": (
        '<rect x="6" y="4" width="4" height="16" rx="1" fill="{color}" stroke="{color}"/>'
        '<rect x="14" y="4" width="4" height="16" rx="1" fill="{color}" stroke="{color}"/>'
    ),
    "skip": (
        '<polygon points="5 4 15 12 5 20 5 4" fill="{color}" stroke="{color}"/>'
        '<line x1="19" y1="5" x2="19" y2="19" stroke-width="2.4"/>'
    ),
    "prev": (
        '<polygon points="19 4 9 12 19 20 19 4" fill="{color}" stroke="{color}"/>'
        '<line x1="5" y1="5" x2="5" y2="19" stroke-width="2.4"/>'
    ),
    "repeat": (
        '<polyline points="17 1 21 5 17 9"/>'
        '<path d="M3 11V9a4 4 0 0 1 4-4h14"/>'
        '<polyline points="7 23 3 19 7 15"/>'
        '<path d="M21 13v2a4 4 0 0 1-4 4H3"/>'
    ),
    "repeat_1": (
        '<polyline points="17 1 21 5 17 9"/>'
        '<path d="M3 11V9a4 4 0 0 1 4-4h14"/>'
        '<polyline points="7 23 3 19 7 15"/>'
        '<path d="M21 13v2a4 4 0 0 1-4 4H3"/>'
        '<path d="M11 9.5h1.5v5.5" stroke-width="2.1"/>'
    ),
    "volume_2": (
        '<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" fill="{color}"/>'
        '<path d="M15.54 8.46a5 5 0 0 1 0 7.07"/>'
        '<path d="M19.07 4.93a10 10 0 0 1 0 14.14"/>'
    ),
    "volume_1": (
        '<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" fill="{color}"/>'
        '<path d="M15.54 8.46a5 5 0 0 1 0 7.07"/>'
    ),
    "volume_x": (
        '<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" fill="{color}"/>'
        '<line x1="22" y1="9" x2="16" y2="15"/>'
        '<line x1="16" y1="9" x2="22" y2="15"/>'
    ),
    "music": (
        '<path d="M9 18V5l12-2v13"/>'
        '<circle cx="6" cy="18" r="3"/>'
        '<circle cx="18" cy="16" r="3"/>'
    ),
    "music_disc": (
        '<circle cx="12" cy="12" r="9.5" stroke-width="1.6"/>'
        '<circle cx="12" cy="12" r="3" stroke-width="1.6"/>'
        '<path d="M6.5 12a5.5 5.5 0 0 1 5.5-5.5" stroke-width="1.4"/>'
        '<path d="M17.5 12a5.5 5.5 0 0 1-5.5 5.5" stroke-width="1.4"/>'
    ),
    "moon": (
        '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>'
    ),
    "queue": (
        '<line x1="8" y1="6" x2="21" y2="6"/>'
        '<line x1="8" y1="12" x2="21" y2="12"/>'
        '<line x1="8" y1="18" x2="16" y2="18"/>'
        '<polygon points="3 5 6 7 3 9 3 5" fill="{color}"/>'
        '<circle cx="4" cy="12" r="1" fill="{color}"/>'
        '<circle cx="4" cy="18" r="1" fill="{color}"/>'
    ),
    "settings": (
        '<line x1="4" y1="21" x2="4" y2="14"/>'
        '<line x1="4" y1="10" x2="4" y2="3"/>'
        '<line x1="12" y1="21" x2="12" y2="12"/>'
        '<line x1="12" y1="8" x2="12" y2="3"/>'
        '<line x1="20" y1="21" x2="20" y2="16"/>'
        '<line x1="20" y1="12" x2="20" y2="3"/>'
        '<line x1="2" y1="14" x2="6" y2="14"/>'
        '<line x1="10" y1="8" x2="14" y2="8"/>'
        '<line x1="18" y1="16" x2="22" y2="16"/>'
    ),
    "info": (
        '<circle cx="12" cy="12" r="9.5"/>'
        '<line x1="12" y1="16" x2="12" y2="11.5"/>'
        '<circle cx="12" cy="8" r="0.8" fill="{color}"/>'
    ),
    "alert": (
        '<path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/>'
        '<line x1="12" y1="9" x2="12" y2="13"/>'
        '<circle cx="12" cy="17" r="0.8" fill="{color}"/>'
    ),
    "search": (
        '<circle cx="11" cy="11" r="7.5"/>'
        '<line x1="20.5" y1="20.5" x2="16.3" y2="16.3"/>'
    ),
    "refresh": (
        '<polyline points="23 4 23 10 17 10"/>'
        '<polyline points="1 20 1 14 7 14"/>'
        '<path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/>'
    ),
    "folder": (
        '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>'
    ),
    "trash": (
        '<polyline points="3 6 5 6 21 6"/>'
        '<path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>'
        '<line x1="10" y1="11" x2="10" y2="17"/>'
        '<line x1="14" y1="11" x2="14" y2="17"/>'
    ),
    "plus": (
        '<line x1="12" y1="5" x2="12" y2="19"/>'
        '<line x1="5" y1="12" x2="19" y2="12"/>'
    ),
    "play_next": (
        '<polyline points="9 10 4 15 9 20"/>'
        '<path d="M20 4v7a4 4 0 0 1-4 4H4"/>'
    ),
    "x": (
        '<line x1="18" y1="6" x2="6" y2="18"/>'
        '<line x1="6" y1="6" x2="18" y2="18"/>'
    ),
    "check": (
        '<polyline points="20 6 9 17 4 12" stroke-width="2.5"/>'
    ),
    "external_link": (
        '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>'
        '<polyline points="15 3 21 3 21 9"/>'
        '<line x1="10" y1="14" x2="21" y2="3"/>'
    ),
    "wand": (
        '<path d="M15 4V2"/>'
        '<path d="M15 16v-2"/>'
        '<path d="M8 9h2"/>'
        '<path d="M20 9h2"/>'
        '<path d="M17.8 11.8L19 13"/>'
        '<path d="M17.8 6.2L19 5"/>'
        '<path d="M3 21l9-9"/>'
        '<path d="M12.2 6.2L11 5"/>'
    ),
    "window": (
        '<rect x="3" y="4" width="18" height="16" rx="2"/>'
        '<line x1="3" y1="9" x2="21" y2="9"/>'
    ),
    "logout": (
        '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/>'
        '<polyline points="16 17 21 12 16 7"/>'
        '<line x1="21" y1="12" x2="9" y2="12"/>'
    ),
}

_PIXMAP_CACHE: dict[tuple[str, int, str, float], QPixmap] = {}
_ICON_CACHE: dict[tuple[str, int, str, str], QIcon] = {}


def _clear_caches() -> None:
    _ICON_CACHE.clear()
    _PIXMAP_CACHE.clear()


atexit.register(_clear_caches)


def vector_pixmap(
    name: str,
    size: int = 16,
    color: str = "#ececec",
    stroke_width: float = 2.0,
) -> QPixmap:
    key = (name, size, color, stroke_width)
    cached = _PIXMAP_CACHE.get(key)
    if cached is not None:
        return cached

    body = _SVG_PATHS.get(name, _SVG_PATHS["music"]).format(color=color)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        f'fill="none" stroke="{color}" stroke-width="{stroke_width}" '
        f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
    )
    dpr = 2.0
    px_size = int(size * dpr)
    pm = QPixmap(px_size, px_size)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)

    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    renderer.render(painter, QRectF(0.0, 0.0, float(size), float(size)))
    painter.end()

    _PIXMAP_CACHE[key] = pm
    return pm


def vector_icon(
    name: str,
    size: int = 16,
    color: str = "#ececec",
    disabled_color: str = "#686868",
) -> QIcon:
    key = (name, size, color, disabled_color)
    cached = _ICON_CACHE.get(key)
    if cached is not None:
        return cached

    icon = QIcon()
    normal_pm = vector_pixmap(name, size=size, color=color)
    disabled_pm = vector_pixmap(name, size=size, color=disabled_color)
    icon.addPixmap(normal_pm, QIcon.Mode.Normal, QIcon.State.Off)
    icon.addPixmap(normal_pm, QIcon.Mode.Active, QIcon.State.Off)
    icon.addPixmap(normal_pm, QIcon.Mode.Selected, QIcon.State.Off)
    icon.addPixmap(disabled_pm, QIcon.Mode.Disabled, QIcon.State.Off)
    _ICON_CACHE[key] = icon
    return icon


def icon_size(px: int) -> QSize:
    return QSize(px, px)
