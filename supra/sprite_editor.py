"""Pixel Sprite Editor: draw small pixel-art pictures (with animation frames) for your games."""
import os
import re

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QBrush, QColor, QImage, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QColorDialog, QFileDialog, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QListView,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QSizePolicy, QSpinBox, QToolBar,
                               QToolButton, QVBoxLayout, QWidget)

from .asset_preview import _var_name
from .icons import icon
from .theme import C

MAX_SIDE = 256
FRAMES_KEY = "SupraFrames"          # PNG text field: how many frames sit side by side in the picture
FMT = QImage.Format.Format_ARGB32
CLEAR = QColor(0, 0, 0, 0)
SIZES = [("16 × 16  (classic sprite)", 16, 16), ("8 × 8  (tiny)", 8, 8), ("24 × 24", 24, 24),
         ("32 × 32  (detailed)", 32, 32), ("48 × 48", 48, 48), ("64 × 64  (big)", 64, 64),
         ("16 × 32  (tall character)", 16, 32), ("32 × 16  (wide)", 32, 16), ("128 × 128  (background tile)", 128, 128)]
PALETTE = ["#000000", "#3b3f46", "#7a808a", "#c3c8d0", "#ffffff", "#5b3a29", "#9a6440", "#f1c19a",
           "#7a1f2b", "#d8323c", "#ff7a45", "#ffc93c", "#fff27a", "#a3e048", "#3fae49", "#1e6f50",
           "#1b2a5c", "#2f5fd0", "#4fa8ff", "#7fe3ff", "#8c4fd6", "#d46bd8", "#ff9ec7", "#e8d7b0"]
TOOLS = [("pencil", "Pencil", "B", "brush", "Click or drag to draw. Right-click erases."),
         ("eraser", "Eraser", "E", "eraser", "Click or drag to rub out pixels."),
         ("fill", "Fill", "G", "fill", "Click to fill an area of the same color."),
         ("picker", "Color Picker", "I", "picker", "Click a pixel to pick up its color."),
         ("line", "Line", "L", "line", "Drag to draw a straight line."),
         ("rect", "Rectangle", "R", "rect", "Drag to draw a box. Hold Shift for a filled box.")]
HINTS = {t[0]: t[4] for t in TOOLS}


# ---------------------------------------------------------------------- pixel helpers
def blank(w, h):
    img = QImage(w, h, FMT)
    img.fill(0)
    return img


def line_points(a, b):
    """Every pixel on a straight line from a to b (Bresenham)."""
    (x0, y0), (x1, y1) = a, b
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    err = dx + dy
    pts = []
    while True:
        pts.append((x0, y0))
        if x0 == x1 and y0 == y1:
            return pts
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy


def rect_points(a, b, filled=False):
    x0, x1 = sorted((a[0], b[0]))
    y0, y1 = sorted((a[1], b[1]))
    if filled:
        return [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]
    pts = [(x, y0) for x in range(x0, x1 + 1)]
    if y1 != y0:
        pts += [(x, y1) for x in range(x0, x1 + 1)]
    pts += [(x0, y) for y in range(y0 + 1, y1)]
    if x1 != x0:
        pts += [(x1, y) for y in range(y0 + 1, y1)]
    return pts


def _key(v):
    return v if v >> 24 else 0          # every see-through pixel counts as the same color


def flood_fill(img, start, color):
    """Fill the patch of same-colored pixels around start. Returns how many pixels changed."""
    w, h = img.width(), img.height()
    target = _key(img.pixel(*start))
    new = color.rgba() if color.alpha() else 0
    if target == _key(new):
        return 0
    stack, n = [start], 0
    while stack:
        x, y = stack.pop()
        if not (0 <= x < w and 0 <= y < h) or _key(img.pixel(x, y)) != target:
            continue
        img.setPixel(x, y, new)
        n += 1
        stack.extend(((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)))
    return n


def flip(img, horizontal):
    if hasattr(img, "flipped"):
        out = img.flipped(Qt.Orientation.Horizontal if horizontal else Qt.Orientation.Vertical)
    else:
        out = img.mirrored(horizontal, not horizontal)
    return out.convertToFormat(FMT)


def _checker(cell):
    pm = QPixmap(cell * 2, cell * 2)
    pm.fill(QColor(C["checker_a"]))
    p = QPainter(pm)
    p.fillRect(0, 0, cell, cell, QColor(C["checker_b"]))
    p.fillRect(cell, cell, cell, cell, QColor(C["checker_b"]))
    p.end()
    return pm


def picture(img, box):
    """The image drawn big and sharp on a see-through checkerboard, in a box × box pixmap."""
    pm = QPixmap(box, box)
    pm.fill(QColor(C["bg1"]))
    scale = max(1, min(box // img.width(), box // img.height()))
    w, h = img.width() * scale, img.height() * scale
    r = QRect((box - w) // 2, (box - h) // 2, w, h)
    p = QPainter(pm)
    p.setBrushOrigin(r.topLeft())
    p.fillRect(r, QBrush(_checker(max(2, min(6, scale * 2)))))
    p.drawImage(r, img)
    p.end()
    return pm, scale


def sprite_code(path, code_text, base_dir, frames, w, h):
    """Code that loads a sprite made here: bigger but still sharp, cut into frames if it has several."""
    try:
        rel = os.path.relpath(path, base_dir) if base_dir else path
    except ValueError:          # different drive
        rel = path
    rel = rel.replace("\\", "/")
    var = _var_name(path)
    scale = 4 if max(w, h) <= 32 else 2 if max(w, h) <= 64 else 1
    big = f"({w * scale}, {h * scale})"
    if re.search(r"^[ \t]*(from|import)[ \t]+pygame\b", code_text or "", re.M):
        if frames <= 1:
            lines = [f'{var}_image = pygame.image.load("{rel}")']
            if scale > 1:
                lines.append(f"{var}_image = pygame.transform.scale({var}_image, {big})  # {scale}x bigger, still sharp")
            return "\n".join(lines)
        frame = f"{var}_sheet.subsurface((i * {w}, 0, {w}, {h}))"
        if scale > 1:
            frame = f"pygame.transform.scale({frame}, {big})"
        return (f'{var}_sheet = pygame.image.load("{rel}")\n'
                f"{var}_frames = [{frame} for i in range({frames})]  # {frames} animation frames")
    if re.search(r"^[ \t]*(from|import)[ \t]+ursina\b", code_text or "", re.M):
        if frames <= 1:
            return (f'{var} = Entity(model="quad", texture="{rel}")\n'
                    f"{var}.texture.filtering = None  # keep the pixels sharp")
        return (f'{var} = Entity(model="quad", texture="{rel}", texture_scale=(1 / {frames}, 1))\n'
                f"{var}.texture.filtering = None  # keep the pixels sharp\n"
                f"# {frames} frames side by side: show frame i with  {var}.texture_offset = (i / {frames}, 0)")
    return f'"{rel}"'


# ---------------------------------------------------------------------- the drawing area
class PixelCanvas(QWidget):
    hovered = Signal(int, int)          # pixel under the mouse, or -1, -1

    def __init__(self, editor):
        super().__init__()
        self.ed = editor
        self.hover = None
        self._button = None
        self.setMouseTracking(True)
        self.setMinimumSize(260, 260)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def layout_info(self):
        img = self.ed.image
        w, h = img.width(), img.height()
        scale = max(1, min((self.width() - 24) // w, (self.height() - 24) // h))
        return scale, (self.width() - w * scale) // 2, (self.height() - h * scale) // 2

    def pixel_at(self, pos, clamp=False):
        scale, ox, oy = self.layout_info()
        w, h = self.ed.image.width(), self.ed.image.height()
        x, y = (int(pos.x()) - ox) // scale, (int(pos.y()) - oy) // scale
        if clamp:
            return min(max(x, 0), w - 1), min(max(y, 0), h - 1)
        return (x, y) if 0 <= x < w and 0 <= y < h else None

    def widget_pos(self, x, y):
        """Centre of a pixel, in widget coordinates."""
        scale, ox, oy = self.layout_info()
        return QPoint(ox + x * scale + scale // 2, oy + y * scale + scale // 2)

    def paintEvent(self, _e):
        ed = self.ed
        img = ed.image
        w, h = img.width(), img.height()
        scale, ox, oy = self.layout_info()
        area = QRect(ox, oy, w * scale, h * scale)
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(C["bg2"]))
        p.setBrushOrigin(area.topLeft())
        p.fillRect(area, QBrush(_checker(max(4, scale // 2))))
        if ed.onion and ed.index > 0:
            p.setOpacity(0.28)
            p.drawImage(area, ed.frames[ed.index - 1])
            p.setOpacity(1.0)
        p.drawImage(area, img)
        if ed.preview_pixels:
            c = QColor(C["red"]) if ed.erasing else QColor(ed.color)
            if ed.erasing:
                c.setAlpha(140)
            for x, y in ed.preview_pixels:
                p.fillRect(ox + x * scale, oy + y * scale, scale, scale, c)
        if ed.show_grid and scale >= 6:
            thin, thick = QColor(C["text"]), QColor(C["text"])
            thin.setAlpha(26)
            thick.setAlpha(60)
            for x in range(1, w):
                p.setPen(thick if x % 8 == 0 else thin)
                p.drawLine(ox + x * scale, oy, ox + x * scale, oy + h * scale - 1)
            for y in range(1, h):
                p.setPen(thick if y % 8 == 0 else thin)
                p.drawLine(ox, oy + y * scale, ox + w * scale - 1, oy + y * scale)
        if ed.mirror:
            pen = QPen(QColor(C["accent"]))
            pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            mx = ox + (w * scale) // 2
            p.drawLine(mx, oy - 8, mx, oy + h * scale + 8)
        if self.hover:
            x, y = self.hover
            hover = QColor(C["text"])
            hover.setAlpha(170)
            p.setPen(QPen(hover))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(ox + x * scale, oy + y * scale, scale - 1, scale - 1)
        p.setPen(QColor(C["border"]))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(area.adjusted(-1, -1, 0, 0))
        p.end()

    def mousePressEvent(self, e):
        if e.button() not in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton) or self._button:
            return
        pt = self.pixel_at(e.position())
        if pt is None:
            return
        self._button = e.button()
        self.ed.stroke_start(pt, e.button() == Qt.MouseButton.RightButton, e.modifiers())

    def mouseMoveEvent(self, e):
        pt = self.pixel_at(e.position())
        if pt != self.hover:
            self.hover = pt
            self.hovered.emit(*(pt or (-1, -1)))
            self.update()
        if self._button:
            self.ed.stroke_move(self.pixel_at(e.position(), clamp=True), e.modifiers())

    def mouseReleaseEvent(self, e):
        if self._button and e.button() == self._button:
            self._button = None
            self.ed.stroke_end(e.modifiers())

    def leaveEvent(self, _e):
        self.hover = None
        self.hovered.emit(-1, -1)
        self.update()


# ---------------------------------------------------------------------- the window
class SpriteEditor(QMainWindow):
    saved = Signal(str)
    insertRequested = Signal(str, int, int, int)     # path, frames, frame width, frame height

    def __init__(self, parent=None, folder=None):
        super().__init__(parent)
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowIcon(icon("brush", "purple"))
        self.folder = folder
        self.path = None
        self.frames = [blank(16, 16)]
        self.index = 0
        self.tool = "pencil"
        self._draw_tool = "pencil"
        self.color = QColor("#000000")
        self.mirror = False
        self.show_grid = True
        self.onion = False
        self.dirty = False
        self.erasing = False
        self.preview_pixels = []
        self._undo, self._redo = [], []
        self._last = None
        self._shape_start = None
        self._before = None
        self._hover = None
        self._anim_i = 0
        self._build()
        self.resize(1060, 720)
        self.set_tool("pencil")
        self.set_color(self.color)
        self._refresh_all()

    # ------------------------------------------------------------------ building the window
    def _act(self, text, slot, key=None, ic=None, color=None, tip=None, checkable=False):
        a = QAction(text, self)
        if ic:
            a.setIcon(icon(ic, color))
        if key:
            a.setShortcut(QKeySequence(key))
        a.setToolTip(f"{tip or text}  ({key})" if key else (tip or text))
        a.setCheckable(checkable)
        a.triggered.connect(slot)
        self.addAction(a)
        return a

    def _build(self):
        tb = QToolBar("Sprite")
        tb.setMovable(False)
        tb.setIconSize(QSize(18, 18))
        self.addToolBar(tb)
        self.a_new = self._act("New Sprite…", self.new_sprite, "Ctrl+N", "new_file", tip="New sprite")
        self.a_open = self._act("Open…", self.open_dialog, "Ctrl+O", "open", "yellow", "Open a picture")
        self.a_save = self._act("Save", self.save, "Ctrl+S", "save")
        self.a_save_as = self._act("Save As…", self.save_as, "Ctrl+Shift+S")
        self.a_undo = self._act("Undo", self.undo, "Ctrl+Z", "undo")
        self.a_redo = self._act("Redo", self.redo, "Ctrl+Y", "redo")
        self.a_redo.setShortcuts([QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])
        self.a_flip_h = self._act("Flip Left/Right", lambda: self.flip_frame(True), "Shift+H", "flip_h")
        self.a_flip_v = self._act("Flip Upside Down", lambda: self.flip_frame(False), "Shift+V", "flip_v")
        self.a_clear = self._act("Clear Frame", self.clear_frame, "Delete", "trash", tip="Rub out the whole frame")
        self.a_insert = self._act("Insert Code", self.insert_code, "Ctrl+I", "insert", "accent",
                                  "Save, then put the code that loads this sprite into your program")
        for a in (self.a_new, self.a_open, self.a_save, None, self.a_undo, self.a_redo, None,
                  self.a_flip_h, self.a_flip_v, self.a_clear, None):
            tb.addSeparator() if a is None else tb.addAction(a)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        tb.addWidget(spacer)
        tb.addAction(self.a_insert)
        tb.widgetForAction(self.a_insert).setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)

        tools = QToolBar("Tools")
        tools.setMovable(False)
        tools.setOrientation(Qt.Orientation.Vertical)
        tools.setIconSize(QSize(22, 22))
        self.addToolBar(Qt.ToolBarArea.LeftToolBarArea, tools)
        group = QActionGroup(self)
        self.tool_actions = {}
        for name, label, key, ic, hint in TOOLS:
            a = self._act(label, lambda _c=False, n=name: self.set_tool(n), key, ic, None, f"{label}: {hint}", True)
            group.addAction(a)
            tools.addAction(a)
            self.tool_actions[name] = a
        tools.addSeparator()
        self.a_mirror = self._act("Mirror Drawing", self.set_mirror, "M", "mirror", None,
                                  "Mirror drawing: whatever you draw on one half appears on the other", True)
        self.a_grid = self._act("Grid", self.set_grid, "Ctrl+G", "grid", None, "Show the pixel grid", True)
        self.a_grid.setChecked(True)
        self.a_onion = self._act("Onion Skin", self.set_onion, "O", "layers", None,
                                 "Onion skin: see the previous frame faintly while you draw", True)
        for a in (self.a_mirror, self.a_grid, self.a_onion):
            tools.addAction(a)
        self.a_prev = self._act("Previous Frame", lambda: self.select_frame(self.index - 1), ",")
        self.a_next = self._act("Next Frame", lambda: self.select_frame(self.index + 1), ".")

        central = QWidget()
        row = QHBoxLayout(central)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.canvas = PixelCanvas(self)
        self.canvas.hovered.connect(self._hovered)
        row.addWidget(self.canvas, 1)
        side = QWidget()
        side.setFixedWidth(268)
        side.setObjectName("spriteSide")
        side.setStyleSheet(f"#spriteSide {{ background: {C['bg1']}; border-left: 1px solid {C['border']}; }}")
        row.addWidget(side)
        self.setCentralWidget(central)

        lay = QVBoxLayout(side)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)
        lay.addWidget(self._title("COLOR"))
        crow = QHBoxLayout()
        self.swatch = QToolButton()
        self.swatch.setFixedSize(44, 44)
        self.swatch.setToolTip("Click to choose any color")
        self.swatch.clicked.connect(self.choose_color)
        crow.addWidget(self.swatch)
        self.color_label = QLabel()
        self.color_label.setObjectName("muted")
        crow.addWidget(self.color_label, 1)
        lay.addLayout(crow)
        grid = QGridLayout()
        grid.setSpacing(4)
        self.palette_buttons = []
        for i, hexc in enumerate(PALETTE):
            b = QToolButton()
            b.setFixedSize(26, 26)
            b.setToolTip(hexc)
            b.setStyleSheet(f"QToolButton {{ background: {hexc}; border: 1px solid {C['border']}; border-radius: 4px; }}"
                            f"QToolButton:hover {{ border: 2px solid {C['text']}; }}")
            b.clicked.connect(lambda _c=False, h=hexc: self.set_color(QColor(h)))
            grid.addWidget(b, i // 8, i % 8)
            self.palette_buttons.append(b)
        lay.addLayout(grid)

        lay.addSpacing(4)
        lay.addWidget(self._title("PREVIEW"))
        prow = QHBoxLayout()
        self.preview_big = QLabel()
        self.preview_big.setFixedSize(112, 112)
        prow.addWidget(self.preview_big)
        small = QVBoxLayout()
        self.preview_small = QLabel()
        self.preview_small.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        small.addWidget(self.preview_small)
        self.preview_note = QLabel()
        self.preview_note.setObjectName("muted")
        self.preview_note.setWordWrap(True)
        small.addWidget(self.preview_note, 1)
        prow.addLayout(small, 1)
        lay.addLayout(prow)

        lay.addSpacing(4)
        lay.addWidget(self._title("FRAMES"))
        self.frame_list = QListWidget()
        self.frame_list.setViewMode(QListView.ViewMode.IconMode)
        self.frame_list.setFlow(QListView.Flow.LeftToRight)
        self.frame_list.setWrapping(True)
        self.frame_list.setResizeMode(QListView.ResizeMode.Adjust)
        self.frame_list.setMovement(QListView.Movement.Static)
        self.frame_list.setIconSize(QSize(44, 44))
        self.frame_list.setSpacing(3)
        self.frame_list.setMinimumHeight(130)
        self.frame_list.currentRowChanged.connect(self._frame_clicked)
        lay.addWidget(self.frame_list, 1)
        frow = QHBoxLayout()
        frow.setSpacing(2)
        self.a_add_frame = self._act("Add Frame", self.add_frame, "Ctrl+Shift+N", "plus", None, "Add an empty frame")
        self.a_dup_frame = self._act("Duplicate Frame", self.duplicate_frame, "Ctrl+D", "copy", None,
                                     "Copy this frame (great for animations: change a few pixels each frame)")
        self.a_del_frame = self._act("Delete Frame", self.delete_frame, None, "trash", None, "Delete this frame")
        self.a_play = self._act("Play", self.toggle_play, "Space", "run", "green", "Play the animation", True)
        for a in (self.a_add_frame, self.a_dup_frame, self.a_del_frame, self.a_play):
            b = QToolButton()
            b.setDefaultAction(a)
            frow.addWidget(b)
        frow.addStretch(1)
        self.fps = QSpinBox()
        self.fps.setRange(1, 30)
        self.fps.setValue(6)
        self.fps.setSuffix(" fps")
        self.fps.setToolTip("Frames per second when playing")
        self.fps.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.fps.valueChanged.connect(lambda v: self.anim.setInterval(1000 // v))
        frow.addWidget(self.fps)
        lay.addLayout(frow)
        self.hint = QLabel()
        self.hint.setObjectName("muted")
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)

        self.anim = QTimer(self)
        self.anim.setInterval(1000 // 6)
        self.anim.timeout.connect(self._anim_step)
        self.pos_label = QLabel()
        self.statusBar().addPermanentWidget(self.pos_label)

    @staticmethod
    def _title(text):
        lab = QLabel(text)
        lab.setObjectName("sectionTitle")
        return lab

    # ------------------------------------------------------------------ state
    @property
    def image(self):
        return self.frames[self.index]

    @property
    def size_wh(self):
        return self.frames[0].width(), self.frames[0].height()

    def set_tool(self, name):
        self.tool = name
        if name != "picker":
            self._draw_tool = name
        self.tool_actions[name].setChecked(True)
        self.hint.setText(HINTS[name] + ("\nMirror is on: drawing appears on both halves." if self.mirror else ""))

    def set_color(self, color):
        if not color.isValid():
            return
        self.color = QColor(color)
        pm = QPixmap(40, 40)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.fillRect(pm.rect(), QBrush(_checker(5)))
        p.fillRect(pm.rect(), self.color)
        p.end()
        self.swatch.setIcon(pm)
        self.swatch.setIconSize(QSize(40, 40))
        name = self.color.name().upper()
        self.color_label.setText(name if self.color.alpha() == 255 else f"{name}  ({round(self.color.alpha() / 2.55)}%)")

    def choose_color(self):
        c = QColorDialog.getColor(self.color, self, "Pick a color", QColorDialog.ColorDialogOption.ShowAlphaChannel)
        if c.isValid():
            self.set_color(c)

    def set_mirror(self, on):
        self.mirror = bool(on)
        self.a_mirror.setChecked(self.mirror)
        self.set_tool(self.tool)
        self.canvas.update()

    def set_grid(self, on):
        self.show_grid = bool(on)
        self.canvas.update()

    def set_onion(self, on):
        self.onion = bool(on)
        self.canvas.update()

    # ------------------------------------------------------------------ drawing
    def _snapshot(self):
        return [f.copy() for f in self.frames], self.index

    def push_undo(self):
        self._undo.append(self._snapshot())
        del self._undo[:-200]
        self._redo.clear()

    def _restore(self, snap):
        frames, index = snap
        self.frames = [f.copy() for f in frames]
        self.index = min(index, len(self.frames) - 1)
        self._mark_dirty()
        self._refresh_all()

    def undo(self):
        if self._undo:
            self._redo.append(self._snapshot())
            self._restore(self._undo.pop())

    def redo(self):
        if self._redo:
            self._undo.append(self._snapshot())
            self._restore(self._redo.pop())

    def _plot(self, pts, color):
        img = self.image
        w = img.width()
        for x, y in pts:
            img.setPixelColor(x, y, color)
            if self.mirror:
                img.setPixelColor(w - 1 - x, y, color)

    def _mirrored(self, pts):
        if not self.mirror:
            return pts
        w = self.image.width()
        return pts + [(w - 1 - x, y) for x, y in pts]

    def stroke_start(self, pt, right_button, mods):
        if self.tool == "picker":
            c = self.image.pixelColor(*pt)
            if c.alpha() == 0:
                self.statusBar().showMessage("That pixel is see-through: use the Eraser to draw see-through pixels.", 4000)
            else:
                self.set_color(c)
            self.set_tool(self._draw_tool if self._draw_tool != "eraser" else "pencil")
            return
        self.erasing = right_button or self.tool == "eraser"
        color = CLEAR if self.erasing else self.color
        self._before = self.image.copy()
        self.push_undo()
        if self.tool == "fill":
            flood_fill(self.image, pt, color)
            if self.mirror:
                mx = (self.image.width() - 1 - pt[0], pt[1])
                flood_fill(self.image, mx, color)
            self._finish_stroke()
            return
        if self.tool in ("line", "rect"):
            self._shape_start = pt
            self.stroke_move(pt, mods)
            return
        self._last = pt
        self._plot([pt], color)
        self._changed_live()

    def stroke_move(self, pt, mods):
        if self._shape_start is not None:
            self._shape_end = pt
            filled = bool(mods & Qt.KeyboardModifier.ShiftModifier)
            pts = line_points(self._shape_start, pt) if self.tool == "line" else rect_points(self._shape_start, pt, filled)
            self.preview_pixels = self._mirrored(pts)
            self.canvas.update()
        elif self._last is not None and pt != self._last:
            self._plot(line_points(self._last, pt), CLEAR if self.erasing else self.color)
            self._last = pt
            self._changed_live()

    def stroke_end(self, mods):
        if self._shape_start is not None:
            self.stroke_move(self._shape_end, mods)      # Shift can be pressed right before letting go
            color = CLEAR if self.erasing else self.color
            img = self.image
            for x, y in self.preview_pixels:
                img.setPixelColor(x, y, color)
            self.preview_pixels = []
            self._shape_start = None
        self._last = None
        self._finish_stroke()

    def _finish_stroke(self):
        if self._before is not None and self.image == self._before and self._undo:
            self._undo.pop()            # nothing changed: no empty undo step
        else:
            self._mark_dirty()
        self._before = None
        self.erasing = False
        self.canvas.update()
        self._refresh_thumb(self.index)
        self._refresh_preview()

    def _changed_live(self):
        self.canvas.update()
        self._refresh_preview()

    def flip_frame(self, horizontal):
        self.push_undo()
        self.frames[self.index] = flip(self.image, horizontal)
        self._mark_dirty()
        self._refresh_all()

    def clear_frame(self):
        if self.image == blank(*self.size_wh):
            return
        self.push_undo()
        self.image.fill(0)
        self._mark_dirty()
        self._refresh_all()

    # ------------------------------------------------------------------ frames
    def select_frame(self, i):
        if 0 <= i < len(self.frames):
            self.index = i
            self._refresh_all()

    def _frame_clicked(self, row):
        if 0 <= row < len(self.frames) and row != self.index:
            self.index = row
            self.canvas.update()
            self._refresh_preview()
            self._refresh_status()

    def add_frame(self):
        self.push_undo()
        self.frames.insert(self.index + 1, blank(*self.size_wh))
        self.index += 1
        self._mark_dirty()
        self._refresh_all()

    def duplicate_frame(self):
        self.push_undo()
        self.frames.insert(self.index + 1, self.image.copy())
        self.index += 1
        self._mark_dirty()
        self._refresh_all()

    def delete_frame(self):
        if len(self.frames) == 1:
            self.clear_frame()
            return
        self.push_undo()
        del self.frames[self.index]
        self.index = min(self.index, len(self.frames) - 1)
        self._mark_dirty()
        self._refresh_all()

    def toggle_play(self, on=None):
        on = self.a_play.isChecked() if on is None else on
        if on and len(self.frames) > 1:
            self._anim_i = self.index
            self.anim.start()
            self.a_play.setChecked(True)
        else:
            self.anim.stop()
            self.a_play.setChecked(False)
            if on:
                self.statusBar().showMessage("Add more frames to make an animation (Duplicate Frame is a good start).",
                                             4000)
        self._refresh_preview()

    def _anim_step(self):
        self._anim_i = (self._anim_i + 1) % len(self.frames)
        self._refresh_preview()

    # ------------------------------------------------------------------ refreshing
    def _mark_dirty(self):
        if not self.dirty:
            self.dirty = True
            self._refresh_title()

    def _refresh_all(self):
        self._refresh_title()
        self.frame_list.blockSignals(True)
        self.frame_list.clear()
        for i in range(len(self.frames)):
            it = QListWidgetItem(str(i + 1))
            it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.frame_list.addItem(it)
            self._refresh_thumb(i)
        self.frame_list.setCurrentRow(self.index)
        self.frame_list.blockSignals(False)
        if len(self.frames) < 2 and self.anim.isActive():
            self.toggle_play(False)
        self.canvas.update()
        self._refresh_preview()
        self._refresh_status()

    def _refresh_thumb(self, i):
        it = self.frame_list.item(i)
        if it is not None:
            it.setIcon(picture(self.frames[i], 44)[0])

    def _refresh_preview(self):
        img = self.frames[self._anim_i % len(self.frames)] if self.anim.isActive() else self.image
        pm, scale = picture(img, 112)
        self.preview_big.setPixmap(pm)
        self.preview_small.setPixmap(QPixmap.fromImage(img))
        self.preview_note.setText(f"Real size, and ×{scale}" + (" (playing)" if self.anim.isActive() else ""))

    def _refresh_title(self):
        name = os.path.basename(self.path) if self.path else "Untitled sprite"
        self.setWindowTitle(f"{name}{' •' if self.dirty else ''} — Pixel Sprite Editor")

    def _hovered(self, x, y):
        self._hover = (x, y) if x >= 0 else None
        self._refresh_status()

    def _refresh_status(self):
        w, h = self.size_wh
        n = len(self.frames)
        parts = [f"{w} × {h}", f"frame {self.index + 1} of {n}"]
        if self._hover:
            parts.append(f"x {self._hover[0]}, y {self._hover[1]}")
        self.pos_label.setText("   ·   ".join(parts) + "  ")

    # ------------------------------------------------------------------ files
    def _start_new(self, w, h):
        self.frames = [blank(w, h)]
        self.index = 0
        self.path = None
        self.dirty = False
        self._undo.clear()
        self._redo.clear()
        self.toggle_play(False)
        self._refresh_all()

    def new_sprite(self):
        if not self.maybe_save():
            return
        labels = [s[0] for s in SIZES]
        choice, ok = QInputDialog.getItem(self, "New sprite", "How big (in pixels)?", labels, 0, False)
        if ok:
            _label, w, h = SIZES[labels.index(choice)]
            self._start_new(w, h)

    def open_dialog(self):
        if not self.maybe_save():
            return
        start = os.path.dirname(self.path) if self.path else (self.folder or os.path.expanduser("~"))
        path, _ = QFileDialog.getOpenFileName(self, "Open picture", start, "Pictures (*.png *.bmp *.gif *.jpg *.jpeg)")
        if path:
            self.load(path)

    def load(self, path):
        img = QImage(path)
        if img.isNull():
            QMessageBox.warning(self, "Open picture", f"Couldn't open {os.path.basename(path)} as a picture.")
            return False
        try:
            n = int(img.text(FRAMES_KEY) or 1)
        except ValueError:
            n = 1
        img = img.convertToFormat(FMT)
        if n < 1 or img.width() % n:
            n = 1
        fw, fh = img.width() // n, img.height()
        if fw > MAX_SIDE or fh > MAX_SIDE:
            QMessageBox.information(self, "Open picture",
                                    f"{os.path.basename(path)} is {img.width()} × {img.height()} pixels: too big for the "
                                    f"pixel editor (up to {MAX_SIDE} × {MAX_SIDE}). It's made for small sprites.")
            return False
        self.frames = [img.copy(i * fw, 0, fw, fh).convertToFormat(FMT) for i in range(n)]
        self.index = 0
        self.path = os.path.abspath(path)
        self.folder = os.path.dirname(self.path)
        self.dirty = False
        self._undo.clear()
        self._redo.clear()
        self.toggle_play(False)
        self._refresh_all()
        return True

    def sheet(self):
        """The picture that gets saved: one frame, or all frames side by side."""
        w, h = self.size_wh
        n = len(self.frames)
        if n == 1:
            return self.frames[0].copy()
        img = blank(w * n, h)
        p = QPainter(img)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        for i, f in enumerate(self.frames):
            p.drawImage(i * w, 0, f)
        p.end()
        img.setText(FRAMES_KEY, str(n))
        return img

    def save(self):
        if not self.path:
            return self.save_as()
        return self._write(self.path)

    def save_as(self):
        folder = self.folder or os.path.expanduser("~")
        start = self.path or os.path.join(folder, _free_name(folder, "sprite"))
        path, _ = QFileDialog.getSaveFileName(self, "Save sprite", start, "PNG picture (*.png)")
        if not path:
            return False
        if not path.lower().endswith(".png"):
            path += ".png"
        return self._write(path)

    def _write(self, path):
        try:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        except OSError as e:
            QMessageBox.warning(self, "Save sprite", f"Couldn't make the folder:\n{e}")
            return False
        if not self.sheet().save(path, "PNG"):
            QMessageBox.warning(self, "Save sprite", f"Couldn't save {os.path.basename(path)}.")
            return False
        self.path = os.path.abspath(path)
        self.folder = os.path.dirname(self.path)
        self.dirty = False
        self._refresh_title()
        n = len(self.frames)
        self.statusBar().showMessage(f"Saved {os.path.basename(path)}"
                                     + (f" ({n} frames side by side)" if n > 1 else ""), 5000)
        self.saved.emit(self.path)
        return True

    def maybe_save(self):
        if not self.dirty:
            return True
        name = os.path.basename(self.path) if self.path else "this sprite"
        ans = QMessageBox.question(self, "Pixel Sprite Editor", f"Save the changes to {name}?",
                                   QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
                                   | QMessageBox.StandardButton.Cancel)
        if ans == QMessageBox.StandardButton.Save:
            return self.save()
        return ans == QMessageBox.StandardButton.Discard

    def insert_code(self):
        if (self.dirty or not self.path) and not self.save():
            return
        w, h = self.size_wh
        self.insertRequested.emit(self.path, len(self.frames), w, h)

    def closeEvent(self, e):
        if self.maybe_save():
            self.anim.stop()
            e.accept()
        else:
            e.ignore()


def _free_name(folder, stem):
    n = 1
    name = f"{stem}.png"
    while os.path.exists(os.path.join(folder, name)):
        n += 1
        name = f"{stem}{n}.png"
    return name
