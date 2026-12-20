"""Small line icons drawn from inline SVG, tinted to match the theme."""
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from .theme import C

ASSETS = Path(__file__).resolve().parent / "assets"

F = 'fill="{c}" stroke="none"'
PATHS = {
    "run": f'<path d="M7 4.5v15l12-7.5z" {F}/>',
    "debug": '<rect x="8" y="7" width="8" height="12.5" rx="4"/><path d="M9.6 7.4 8 4.8M14.4 7.4 16 4.8M8 11H4M8 15.5H4.5M16 11h4M16 15.5h3.5M12 10.5v9"/>',
    "stop": f'<rect x="6" y="6" width="12" height="12" rx="2" {F}/>',
    "pause": f'<rect x="6.5" y="5" width="3.8" height="14" rx="1.2" {F}/><rect x="13.7" y="5" width="3.8" height="14" rx="1.2" {F}/>',
    "continue": f'<path d="M6 5v14" stroke-width="2.4"/><path d="M10 5v14l10-7z" {F}/>',
    "step_over": '<path d="M4 14a8 8 0 0 1 15-4"/><path d="M20 4.5v5.5h-5.5"/><circle cx="12" cy="18.5" r="2" fill="{c}"/>',
    "step_into": '<path d="M12 3v10"/><path d="m8 9 4 4 4-4"/><circle cx="12" cy="19" r="2" fill="{c}"/>',
    "step_out": '<path d="M12 14.5V4"/><path d="m8 8 4-4 4 4"/><circle cx="12" cy="19" r="2" fill="{c}"/>',
    "restart": '<path d="M4.5 12a7.5 7.5 0 1 0 2.4-5.5"/><path d="M4.5 3.5v5h5"/>',
    "file": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/>',
    "pyfile": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><path d="M9 13h6M9 16.5h4"/>',
    "new_file": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><path d="M12 11.5v6M9 14.5h6"/>',
    "folder": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "new_folder": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M12 10v6M9 13h6"/>',
    "open": '<path d="M4 18V6a1.5 1.5 0 0 1 1.5-1.5h3.6l2 2h6.4A1.5 1.5 0 0 1 19 8v2"/><path d="M4 18l2.6-6.6A1.5 1.5 0 0 1 8 10.5h12.4a1 1 0 0 1 .9 1.4L19 18a1.5 1.5 0 0 1-1.4 1H5a1 1 0 0 1-1-1z"/>',
    "save": '<path d="M5 3.5h10.5l4 4V19a1.5 1.5 0 0 1-1.5 1.5H6A1.5 1.5 0 0 1 4.5 19V5A1.5 1.5 0 0 1 6 3.5z"/><path d="M8 3.5v4.5h7V3.5"/><rect x="7.5" y="13" width="9" height="7.5" rx="1"/>',
    "package": '<path d="M12 3 20 7.2v9.6L12 21l-8-4.2V7.2z"/><path d="M4 7.2l8 4.3 8-4.3M12 11.5V21M8 5.1l8 4.2"/>',
    "sparkle": f'<path d="M11 3c.7 4.8 2.6 6.8 7.4 7.5-4.8.7-6.7 2.6-7.4 7.5-.7-4.9-2.6-6.8-7.4-7.5C8.4 9.8 10.3 7.8 11 3z" {F}/><path d="M18.5 14.5c.25 1.7.9 2.4 2.6 2.6-1.7.25-2.35.9-2.6 2.6-.25-1.7-.9-2.35-2.6-2.6 1.7-.2 2.35-.9 2.6-2.6z" {F}/>',
    "settings": '<path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>',
    "search": '<circle cx="11" cy="11" r="6"/><path d="m20 20-4.5-4.5"/>',
    "refresh": '<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3"/><path d="M19.5 4v5h-5"/>',
    "terminal": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="m7 9 3 3-3 3M13 15h4"/>',
    "trash": '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3"/>',
    "send": '<path d="M4 12 20 4l-6 16-3-7z"/><path d="m11 13 9-9"/>',
    "copy": '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
    "close": '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
    "up": '<path d="m6 15 6-6 6 6"/>',
    "down": '<path d="m6 9 6 6 6-6"/>',
    "clear": '<circle cx="12" cy="12" r="8"/><path d="m6.5 6.5 11 11"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "eye": '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/>',
    "check": '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    "download": '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
    "upgrade": '<path d="M12 20V9M7 14l5-5 5 5M5 4h14"/>',
    "key": '<circle cx="8" cy="15" r="4"/><path d="m11 12 8.5-8.5M16.5 6.5l3 3M14.5 8.5l2 2"/>',
    "files": '<path d="M15 3H8.5A1.5 1.5 0 0 0 7 4.5v11A1.5 1.5 0 0 0 8.5 17h9a1.5 1.5 0 0 0 1.5-1.5V7z"/><path d="M15 3v4h4"/><path d="M4 8v11.5A1.5 1.5 0 0 0 5.5 21H14"/>',
    "image": '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><circle cx="9" cy="10" r="1.8"/><path d="m20.5 16-5-5L6 19.5"/>',
    "game": '<path d="M7 8h10a4 4 0 0 1 4 4l-.5 4a2.5 2.5 0 0 1-4.3 1.3L14.5 15h-5l-1.7 2.3A2.5 2.5 0 0 1 3.5 16L3 12a4 4 0 0 1 4-4z"/><path d="M8 10.5v3M6.5 12h3"/><circle cx="16" cy="11" r=".9" fill="{c}"/><circle cx="17.5" cy="13" r=".9" fill="{c}"/>',
    "cube": '<path d="M12 3 20 7.5v9L12 21l-8-4.5v-9z"/><path d="M4 7.5 12 12l8-4.5M12 12v9"/>',
    "comment": '<path d="M5 5h14a1.5 1.5 0 0 1 1.5 1.5v9A1.5 1.5 0 0 1 19 17h-8l-4.5 3.5V17H5a1.5 1.5 0 0 1-1.5-1.5v-9A1.5 1.5 0 0 1 5 5z"/>',
    "wand": '<path d="m4 20 11-11M14 4v2M14 10v2M18 8h2M10 8h2M17 5l1.2-1.2M17 11l1.2 1.2"/>',
    "bug_off": '<rect x="8" y="7" width="8" height="12.5" rx="4"/><path d="M4 4l16 16"/>',
    "list": '<path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4.5" cy="6" r="1" fill="{c}"/><circle cx="4.5" cy="12" r="1" fill="{c}"/><circle cx="4.5" cy="18" r="1" fill="{c}"/>',
    "history": '<path d="M4 12a8 8 0 1 0 2.4-5.7"/><path d="M4 4.5V8h3.5"/><path d="M12 8v4.5l3 2"/>',
    "volume": '<path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/><path d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11"/>',
    "export": '<path d="M12 15V4M7.5 8.5 12 4l4.5 4.5"/><path d="M5 13v5.5A1.5 1.5 0 0 0 6.5 20h11a1.5 1.5 0 0 0 1.5-1.5V13"/>',
    "insert": '<path d="M5 5h14M5 19h14"/><path d="M12 8.5v7M8.5 12h7"/>',
    "layers": '<path d="M12 3 21 8l-9 5-9-5z"/><path d="m3 13 9 5 9-5"/>',
    "circle": '<circle cx="12" cy="12" r="5.5"/>',
    "target": '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4.5"/><circle cx="12" cy="12" r="1" fill="{c}"/>',
    "grid": '<rect x="4" y="4" width="16" height="16" rx="1"/><path d="M9.3 4v16M14.7 4v16M4 9.3h16M4 14.7h16"/>',
    "brush": '<path d="M14.5 4.5 19.5 9.5 11 18l-5-5z"/><path d="M6 13c-2 0-3 1.5-3 3.5 0 1.5-.5 2.5-1 3 3 0 7-.5 7-3.5"/>',
    "palette": '<path d="M12 3.5a8.5 8.5 0 1 0 0 17c1.4 0 1.9-1 1.4-2.1-.6-1.2.2-2.4 1.5-2.4H17a3.5 3.5 0 0 0 3.5-3.5C20.5 7.3 16.7 3.5 12 3.5z"/><circle cx="7.5" cy="11" r="1" fill="{c}"/><circle cx="10" cy="7.3" r="1" fill="{c}"/><circle cx="14.5" cy="7.3" r="1" fill="{c}"/>',
    "rename": '<path d="M4 7h10M4 12h7M4 17h5"/><path d="m14 19 1-3.5 5.5-5.5 2.5 2.5-5.5 5.5z"/>',
    "tidy": '<path d="M4 6h16M8 10h12M8 14h12M4 18h16"/>',
    "fill": '<path d="m5 11 6-6 8 8-6 6z"/><path d="M19 15.5s1.5 2 1.5 3a1.5 1.5 0 0 1-3 0c0-1 1.5-3 1.5-3z" fill="{c}"/>',
    "eraser": '<path d="m4 15 9-9 7 7-7 7H8z"/><path d="M9 10l7 7M8 20h12"/>',
    "picker": '<path d="m14 4 6 6-2 2-6-6z"/><path d="m13 7-8.5 8.5L4 20l4.5-.5L17 11"/>',
    "line": '<path d="M6 18 18 6"/><circle cx="5.5" cy="18.5" r="1.6" fill="{c}"/><circle cx="18.5" cy="5.5" r="1.6" fill="{c}"/>',
    "rect": '<rect x="4.5" y="6" width="15" height="12" rx="1"/>',
    "mirror": '<path d="M12 3v18" stroke-dasharray="2 2.5"/><path d="M8.5 7.5a4.5 4.5 0 0 0 0 9z"/><path d="M15.5 7.5a4.5 4.5 0 0 1 0 9z"/>',
    "flip_h": '<path d="M12 3v18" stroke-dasharray="2 2.5"/><path d="M9 7 4 12l5 5z"/><path d="m15 7 5 5-5 5z"/>',
    "flip_v": '<path d="M3 12h18" stroke-dasharray="2 2.5"/><path d="M7 9l5-5 5 5z"/><path d="m7 15 5 5 5-5z"/>',
    "undo": '<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>',
    "redo": '<path d="m15 14 5-5-5-5"/><path d="M20 9H9.5a5.5 5.5 0 0 0 0 11H13"/>',
}


def _svg(name: str, color: str) -> bytes:
    body = PATHS[name].replace("{c}", color)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
        f'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
    ).encode()


def _pixmap(name: str, color: str, size: int) -> QPixmap:
    renderer = QSvgRenderer(QByteArray(_svg(name, color)))
    scale = 2
    pm = QPixmap(size * scale, size * scale)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(p, QRectF(0, 0, size * scale, size * scale))
    p.end()
    pm.setDevicePixelRatio(scale)
    return pm


@lru_cache(maxsize=None)
def icon(name: str, color: str | None = None) -> QIcon:
    color = C.get(color, color) if color else C["text_dim"]
    ic = QIcon()
    for size in (16, 20, 24, 32):
        ic.addPixmap(_pixmap(name, color, size), QIcon.Mode.Normal)
        ic.addPixmap(_pixmap(name, C["icon_active"], size), QIcon.Mode.Active)
        ic.addPixmap(_pixmap(name, C["muted"] if color != C["muted"] else C["icon_disabled"], size), QIcon.Mode.Disabled)
    return ic


def app_icon() -> QIcon:
    ic = QIcon()
    ico = ASSETS / "logo.ico"
    png = ASSETS / "logo.png"
    if ico.exists():
        ic.addFile(str(ico))
    if png.exists():
        ic.addFile(str(png))
    return ic


def logo_pixmap(size: int) -> QPixmap:
    pm = QPixmap(str(ASSETS / "logo.png"))
    if pm.isNull():
        return pm
    scale = 2
    pm = pm.scaled(size * scale, size * scale, Qt.AspectRatioMode.KeepAspectRatio,
                   Qt.TransformationMode.SmoothTransformation)
    pm.setDevicePixelRatio(scale)
    return pm
