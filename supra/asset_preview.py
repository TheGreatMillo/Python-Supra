"""Preview for game assets picked in the file browser: images (with size, transparency, pixel art kept
crisp) and sounds (play / stop, length), plus "Insert code" that writes the loading line for you."""
import os
import re

from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QToolButton, QVBoxLayout

from .icons import icon
from .theme import C

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".svg", ".webp", ".tga"}
SOUND_EXT = {".wav", ".ogg", ".mp3", ".flac", ".m4a", ".aac"}
MUSIC_SECONDS = 20   # longer sounds are treated as music (pygame.mixer.music)


def asset_kind(path):
    ext = os.path.splitext(path or "")[1].lower()
    return "image" if ext in IMAGE_EXT else "sound" if ext in SOUND_EXT else None


def _var_name(path):
    stem = re.sub(r"\W+", "_", os.path.splitext(os.path.basename(path))[0]).strip("_").lower() or "asset"
    return ("_" + stem) if stem[0].isdigit() else stem


def load_code(asset_path, code_text, base_dir, seconds=None):
    """The line of code that loads `asset_path`, written for the library the file uses."""
    if base_dir:
        try:
            rel = os.path.relpath(asset_path, base_dir)
        except ValueError:   # different drive
            rel = asset_path
    else:
        rel = asset_path
    rel = rel.replace("\\", "/")
    kind = asset_kind(asset_path)
    var = _var_name(asset_path)
    ursina = re.search(r"^[ \t]*(from|import)[ \t]+ursina\b", code_text or "", re.M)
    pygame = re.search(r"^[ \t]*(from|import)[ \t]+pygame\b", code_text or "", re.M)
    if kind == "image":
        if ursina:
            return f'{var} = Entity(model="quad", texture="{rel}")'
        if pygame:
            return f'{var}_image = pygame.image.load("{rel}")'
    elif kind == "sound":
        if ursina:
            return f'{var}_sound = Audio("{rel}", autoplay=False)'
        if pygame:
            long_sound = seconds is not None and seconds >= MUSIC_SECONDS
            if long_sound or rel.lower().endswith(".mp3"):
                return f'pygame.mixer.music.load("{rel}")'
            return f'{var}_sound = pygame.mixer.Sound("{rel}")'
    return f'"{rel}"'


def _checkerboard(size, cell=8):
    pm = QPixmap(size)
    pm.fill(QColor(C["checker_a"]))
    p = QPainter(pm)
    light = QColor(C["checker_b"])
    for y in range(0, size.height(), cell):
        for x in range(0, size.width(), cell):
            if (x // cell + y // cell) % 2:
                p.fillRect(x, y, cell, cell, light)
    p.end()
    return pm


class AssetPreview(QFrame):
    insertRequested = Signal(str, object)   # path, length in seconds (sounds) or None

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("assetPreview")
        self.setStyleSheet(f"#assetPreview {{ border-top: 1px solid {C['border']}; background: {C['bg1']}; }}")
        self.path = None
        self.seconds = None
        self.player = None
        self.audio = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 6, 8)
        lay.setSpacing(6)
        top = QHBoxLayout()
        self.name = QLabel("")
        self.name.setStyleSheet("font-weight: 600;")
        top.addWidget(self.name, 1)
        close = QToolButton()
        close.setIcon(icon("close"))
        close.setToolTip("Close preview")
        close.clicked.connect(self.close_preview)
        top.addWidget(close)
        lay.addLayout(top)
        self.picture = QLabel()
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.picture.setMinimumHeight(60)
        lay.addWidget(self.picture)
        self.info = QLabel("")
        self.info.setObjectName("muted")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.play_btn = QPushButton("Play")
        self.play_btn.setIcon(icon("run", "green"))
        self.play_btn.clicked.connect(self.toggle_play)
        self.insert_btn = QPushButton("Insert code")
        self.insert_btn.setIcon(icon("insert", "accent"))
        self.insert_btn.setToolTip("Insert the line that loads this file at the cursor in your code")
        self.insert_btn.clicked.connect(lambda: self.path and self.insertRequested.emit(self.path, self.seconds))
        open_btn = QToolButton()
        open_btn.setIcon(icon("open"))
        open_btn.setToolTip("Open with the default app")
        open_btn.clicked.connect(lambda: self.path and QDesktopServices.openUrl(QUrl.fromLocalFile(self.path)))
        row.addWidget(self.play_btn)
        row.addWidget(self.insert_btn)
        row.addStretch(1)
        row.addWidget(open_btn)
        lay.addLayout(row)
        self.hide()

    # ------------------------------------------------------------------
    def show_file(self, path):
        """Preview `path` if it's an image or a sound. Returns True if it was shown."""
        kind = asset_kind(path)
        if not kind or not os.path.isfile(path):
            self.close_preview()
            return False
        self.stop()
        self.path = path
        self.seconds = None
        self.name.setText(os.path.basename(path))
        size_kb = os.path.getsize(path) / 1024
        size = f"{size_kb:.0f} KB" if size_kb < 1024 else f"{size_kb / 1024:.1f} MB"
        if kind == "image":
            self.play_btn.hide()
            self._show_image(path, size)
        else:
            self.play_btn.show()
            self.play_btn.setText("Play")
            self.play_btn.setIcon(icon("run", "green"))
            self.picture.setPixmap(icon("volume", "accent").pixmap(QSize(48, 48)))
            self.info.setText(f"Sound · {size}")
            self._load_sound(path, size)
        self.show()
        return True

    def _show_image(self, path, size):
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        img = reader.read()
        if img.isNull():
            self.picture.setPixmap(icon("image", "purple").pixmap(QSize(48, 48)))
            self.info.setText(f"Image · {size} · couldn't be read ({reader.errorString()})")
            return
        w, h = img.width(), img.height()
        box_w, box_h = max(120, self.width() - 30), 190
        if w <= box_w and h <= box_h:
            factor = max(1, min(box_w // max(w, 1), box_h // max(h, 1), 6))   # small sprites: scale up, keep crisp
            shown = img.scaled(w * factor, h * factor, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.FastTransformation)
        else:
            shown = img.scaled(box_w, box_h, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
        canvas = _checkerboard(shown.size())
        p = QPainter(canvas)
        p.drawImage(0, 0, shown)
        p.end()
        self.picture.setPixmap(canvas)
        alpha = " · transparent background" if img.hasAlphaChannel() else ""
        self.info.setText(f"Image · {w} × {h} px · {size}{alpha}")

    def _load_sound(self, path, size):
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        except ImportError:
            self.play_btn.setEnabled(False)
            self.info.setText(f"Sound · {size} · (playing sounds needs PySide6's multimedia module)")
            return
        if self.player is None:
            self.player = QMediaPlayer(self)
            self.audio = QAudioOutput(self)
            self.audio.setVolume(0.8)
            self.player.setAudioOutput(self.audio)
            self.player.durationChanged.connect(self._duration)
            self.player.playbackStateChanged.connect(self._state)
            self.player.errorOccurred.connect(lambda *_: self.info.setText(
                f"Sound · couldn't be played ({self.player.errorString()})"))
        self.play_btn.setEnabled(True)
        self._size_text = size
        self.player.setSource(QUrl.fromLocalFile(path))

    def _duration(self, ms):
        if ms > 0:
            self.seconds = ms / 1000
            kind = "music" if self.seconds >= MUSIC_SECONDS else "sound effect"
            self.info.setText(f"Sound · {self.seconds:.1f} s · {getattr(self, '_size_text', '')} · {kind}")

    def _state(self, state):
        from PySide6.QtMultimedia import QMediaPlayer
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.play_btn.setText("Stop" if playing else "Play")
        self.play_btn.setIcon(icon("stop", "red") if playing else icon("run", "green"))

    def toggle_play(self):
        if self.player is None:
            return
        from PySide6.QtMultimedia import QMediaPlayer
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.stop()
        else:
            self.player.play()

    def stop(self):
        if self.player is not None:
            self.player.stop()

    def close_preview(self):
        self.stop()
        self.path = None
        self.hide()
