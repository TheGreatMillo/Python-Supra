"""Export a game as a single .exe you can share (built with PyInstaller).

The exe unpacks itself to a temporary folder when it starts; a small start-up hook switches to that folder,
so code that loads "assets/player.png" with a relative path keeps working.
"""
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QImage
from PySide6.QtWidgets import (QCheckBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QPlainTextEdit, QProgressBar, QPushButton, QVBoxLayout)

from .icons import icon
from .theme import C

SKIP = {"__pycache__", "build", "dist", ".git", ".venv", "venv", "env", ".idea", ".vscode", "node_modules"}
ASSET_EXT = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tga", ".ico", ".wav", ".ogg", ".mp3", ".flac",
             ".ttf", ".otf", ".fnt", ".json", ".txt", ".csv", ".tmx", ".tsx", ".obj", ".mtl", ".glb", ".gltf",
             ".bam", ".egg", ".blend", ".mp4", ".ursinamesh", ".glsl", ".frag", ".vert"}
_GUI = r"(?:pygame|ursina|tkinter|turtle|PySide6|PyQt\d|arcade|pyglet)"
GUI_RE = re.compile(rf"^[ \t]*(?:from[ \t]+{_GUI}\b|import[ \t]+(?:[\w.]+[ \t]*,[ \t]*)*{_GUI}\b)", re.M)
INPUT_RE = re.compile(r"\binput\s*\(")
HOOK = (
    "import os, sys\n"
    "if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):\n"
    "    os.chdir(sys._MEIPASS)   # so relative paths like 'assets/x.png' work\n"
    "    # engines that find assets next to the script (ursina) look in the unpacked bundle too\n"
    "    sys.argv[0] = os.path.join(sys._MEIPASS, os.path.basename(sys.argv[0]))\n"
)
URSINA_COLLECT = ["ursina", "panda3d", "direct", "panda3d_gltf", "panda3d_simplepbr", "screeninfo", "pyperclip"]


def wants_console(code):
    """A console window is needed for input()/print programs, not for window games."""
    if INPUT_RE.search(code):
        return True
    return not GUI_RE.search(code)


def safe_name(text):
    name = re.sub(r'[<>:"/\\|?*]+', "", text).strip().strip(".")
    return name or "game"


class ExportDialog(QDialog):
    built = Signal(str)   # path of the exe

    def __init__(self, script, code, python, parent=None):
        super().__init__(parent)
        self.script = os.path.abspath(script)
        self.folder = os.path.dirname(self.script)
        self.code = code
        self.python = python
        self.uses_ursina = bool(re.search(r"^\s*(?:from|import)\s+ursina\b", code, re.M))
        self.proc = None
        self._buf = b""
        self._on_exit = None
        self.work = None
        self.exe = ""
        self.started = 0.0
        self.setWindowTitle("Export as .exe")
        self.resize(680, 620)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        head = QHBoxLayout()
        ic = QLabel()
        ic.setPixmap(icon("export", C["accent"]).pixmap(26, 26))
        head.addWidget(ic)
        t = QLabel(f"Export {os.path.basename(script)} as a .exe")
        t.setStyleSheet("font-size: 13pt; font-weight: 600;")
        head.addWidget(t, 1)
        lay.addLayout(head)
        intro = QLabel("Makes one .exe file that runs on Windows PCs without Python installed. The first export "
                       "installs PyInstaller (the tool that builds it). Building takes about a minute.")
        intro.setWordWrap(True)
        intro.setStyleSheet(f"color: {C['text_dim']};")
        lay.addWidget(intro)

        form = QFormLayout()
        form.setHorizontalSpacing(12)
        self.name = QLineEdit(safe_name(Path(script).stem.replace("_", " ").title()))
        form.addRow("App name", self.name)
        irow = QHBoxLayout()
        self.icon_path = QLineEdit(placeholderText="Optional .ico or .png")
        ib = QPushButton("Browse…")
        ib.clicked.connect(self._pick_icon)
        irow.addWidget(self.icon_path, 1)
        irow.addWidget(ib)
        form.addRow("Icon", irow)
        self.console = QCheckBox("Show a console window (needed if the program uses input() or print)")
        self.console.setChecked(wants_console(code))
        form.addRow("", self.console)
        lay.addLayout(form)

        lbl = QLabel("Files and folders to pack into the exe (images, sounds, fonts, levels…):")
        lay.addWidget(lbl)
        self.files = QListWidget()
        self.files.setMaximumHeight(130)
        self._fill_files()
        lay.addWidget(self.files)

        self.step = QLabel("")
        self.step.setStyleSheet("font-weight: 600;")
        lay.addWidget(self.step)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setFixedHeight(6)
        self.bar.setTextVisible(False)
        self.bar.hide()
        lay.addWidget(self.bar)
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setFont(QFont("Cascadia Mono", 8))
        self.log.setStyleSheet(f"background: {C['bg0']}; border: 1px solid {C['border']};")
        self.log.setMaximumBlockCount(4000)
        lay.addWidget(self.log, 1)

        row = QHBoxLayout()
        self.open_btn = QPushButton("Open folder")
        self.open_btn.setIcon(icon("folder"))
        self.open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(self.exe))))
        self.open_btn.hide()
        self.run_btn = QPushButton("Run it")
        self.run_btn.setIcon(icon("run", "green"))
        self.run_btn.clicked.connect(lambda: QProcess.startDetached(self.exe, [], os.path.dirname(self.exe)))
        self.run_btn.hide()
        row.addWidget(self.open_btn)
        row.addWidget(self.run_btn)
        row.addStretch(1)
        self.build_btn = QPushButton("Build .exe")
        self.build_btn.setProperty("accent", True)
        self.build_btn.clicked.connect(self.start)
        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self.close)
        row.addWidget(self.build_btn)
        row.addWidget(self.close_btn)
        lay.addLayout(row)

    # ------------------------------------------------------------------ options
    def _fill_files(self):
        try:
            entries = sorted(os.scandir(self.folder), key=lambda e: (not e.is_dir(), e.name.lower()))
        except OSError:
            entries = []
        for e in entries:
            if e.name in SKIP or e.name.startswith(".") or e.name.endswith((".spec", ".exe")):
                continue
            if e.is_dir():
                item = QListWidgetItem(icon("folder"), e.name + "/")
                check = True
            else:
                ext = os.path.splitext(e.name)[1].lower()
                if ext in (".py", ".pyw", ".pyc"):
                    continue   # imported .py files are found automatically
                item = QListWidgetItem(e.name)
                check = ext in ASSET_EXT
            item.setData(Qt.ItemDataRole.UserRole, e.path)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if check else Qt.CheckState.Unchecked)
            self.files.addItem(item)
        if not self.files.count():
            item = QListWidgetItem("(nothing else in this folder)")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.files.addItem(item)

    def _pick_icon(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose an icon", self.folder, "Icons (*.ico *.png *.jpg *.bmp)")
        if path:
            self.icon_path.setText(path)

    def chosen_data(self):
        out = []
        for i in range(self.files.count()):
            it = self.files.item(i)
            path = it.data(Qt.ItemDataRole.UserRole)
            if path and it.checkState() == Qt.CheckState.Checked:
                out.append(path)
        return out

    def _icon_file(self):
        src = self.icon_path.text().strip().strip('"')
        if not src:
            return ""
        if not os.path.isfile(src):
            self._say(f"Icon not found, building without one: {src}\n", C["yellow"])
            return ""
        if src.lower().endswith(".ico"):
            return src
        img = QImage(src)
        if img.isNull():
            self._say("Couldn't read the icon image, building without one.\n", C["yellow"])
            return ""
        dest = os.path.join(self.work, "icon.ico")
        img.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation) \
            .save(dest, "ICO")
        return dest if os.path.isfile(dest) else ""

    # ------------------------------------------------------------------ process helpers
    def _say(self, text, color=None):
        cur = self.log.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        fmt = cur.charFormat()
        fmt.setForeground(QColor(color or C["text_dim"]))
        cur.insertText(text, fmt)
        self.log.setTextCursor(cur)
        self.log.ensureCursorVisible()

    def _step(self, text):
        self.step.setText(text)
        self._say(f"\n▸ {text}\n", C["accent"])

    def _run(self, args, on_exit, quiet=False):
        self._buf = b""
        self._quiet = quiet
        self._on_exit = on_exit
        p = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONIOENCODING", "utf-8")
        env.insert("PIP_DISABLE_PIP_VERSION_CHECK", "1")
        p.setProcessEnvironment(env)
        p.setWorkingDirectory(self.folder)
        p.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        p.readyReadStandardOutput.connect(self._read)
        p.finished.connect(self._exited)
        p.errorOccurred.connect(self._failed_start)
        self.proc = p
        p.start(self.python, args)

    def _read(self):
        data = bytes(self.proc.readAllStandardOutput())
        self._buf += data
        if not self._quiet:
            self._say(data.decode("utf-8", "replace").replace("\r\n", "\n"))

    def _exited(self, code, _status=None):
        if self.proc is None:
            return
        self.proc.deleteLater()
        self.proc = None
        cb, self._on_exit = self._on_exit, None
        if cb:
            cb(code, self._buf.decode("utf-8", "replace"))

    def _failed_start(self, err):
        if err == QProcess.ProcessError.FailedToStart and self.proc is not None:
            self.proc.deleteLater()
            self.proc = None
            self._on_exit = None
            self._fail(f"Couldn't start Python ({self.python}).")

    def _fail(self, msg):
        self.bar.hide()
        self.step.setText("Export failed")
        self._say(f"\n✖ {msg}\n", C["red"])
        self._busy(False)
        self._cleanup()

    def _busy(self, on):
        for w in (self.build_btn, self.close_btn, self.name, self.icon_path, self.console, self.files):
            w.setEnabled(not on)

    def _cleanup(self):
        if self.work and os.path.isdir(self.work):
            shutil.rmtree(self.work, ignore_errors=True)
        self.work = None

    # ------------------------------------------------------------------ steps
    def start(self):
        self._busy(True)
        self.open_btn.hide()
        self.run_btn.hide()
        self.bar.show()
        self.log.clear()
        self.started = time.monotonic()
        self._step("Checking for PyInstaller")
        self._run(["-m", "PyInstaller", "--version"], self._checked, quiet=True)

    def _checked(self, code, out):
        if code == 0:
            self._say(f"PyInstaller {out.strip().splitlines()[-1]} is installed.\n")
            return self._build()
        self._step("Installing PyInstaller (one time only)")
        self._run(["-m", "pip", "install", "--no-warn-script-location", "pyinstaller"], self._installed)

    def _installed(self, code, out):
        if code != 0:
            return self._fail("PyInstaller couldn't be installed (see above). Check your internet connection.")
        self._build()

    def build_args(self):
        name = safe_name(self.name.text())
        dist = os.path.join(self.folder, "dist")
        hook = os.path.join(self.work, "supra_chdir_hook.py")
        with open(hook, "w", encoding="utf-8") as f:
            f.write(HOOK)
        args = ["-m", "PyInstaller", "--noconfirm", "--clean", "--onefile",
                "--console" if self.console.isChecked() else "--windowed",
                "--name", name, "--distpath", dist, "--workpath", os.path.join(self.work, "build"),
                "--specpath", self.work, "--runtime-hook", hook]
        ico = self._icon_file()
        if ico:
            args += ["--icon", ico]
        for path in self.chosen_data():
            dest = os.path.basename(path.rstrip("\\/")) if os.path.isdir(path) else "."
            args += ["--add-data", f"{path}{os.pathsep}{dest}"]
        if self.uses_ursina:
            for pkg in URSINA_COLLECT:
                args += ["--collect-all", pkg]
        args.append(self.script)
        return args, os.path.join(dist, name + ".exe")

    def _build(self):
        self.work = tempfile.mkdtemp(prefix="supra_export_")
        args, self.exe = self.build_args()
        self._step("Building the .exe" + (" (ursina games take a few minutes)" if self.uses_ursina else ""))
        self._run(args, self._built)

    def _built(self, code, out):
        self.bar.hide()
        self._cleanup()
        if code != 0 or not os.path.isfile(self.exe):
            if "PermissionError" in out or "Access is denied" in out:
                return self._fail(f"Couldn't replace {os.path.basename(self.exe)} - close it if it's running, "
                                  "then try again.")
            return self._fail("PyInstaller couldn't build the exe (see the messages above).")
        mb = os.path.getsize(self.exe) / 1_048_576
        secs = time.monotonic() - self.started
        self.step.setText(f"✔ Built {os.path.basename(self.exe)}  ({mb:.0f} MB, {secs:.0f}s)")
        self._say(f"\n✔ Done: {self.exe}\n", C["green"])
        self._busy(False)
        self.build_btn.setText("Build again")
        self.open_btn.show()
        self.run_btn.show()
        self.built.emit(self.exe)

    def closeEvent(self, e):
        if self.proc is not None:
            e.ignore()
            return
        super().closeEvent(e)

    def reject(self):
        if self.proc is None:
            super().reject()
