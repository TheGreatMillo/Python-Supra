"""One-click ursina setup.

ursina runs on Panda3D, which only has ready-made builds for some Python versions. When the Python that runs
your code is too new, this installs Python 3.13 next to it (with the official Python install manager, `py`),
installs ursina into that, and remembers it, so files that use ursina run with it automatically.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar, QPushButton,
                               QVBoxLayout)

from .icons import icon
from .theme import C

TARGET = "3.13"                     # Python version installed for ursina
SUPPORTED = ((3, 9), (3, 13))       # Python versions Panda3D has builds for (oldest, newest)
DOWNLOAD_URL = "https://www.python.org/downloads/"
_no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def supported(version):
    """version: '3.13' or (3, 13)"""
    if isinstance(version, str):
        m = re.match(r"(\d+)\.(\d+)", version)
        if not m:
            return False
        version = (int(m.group(1)), int(m.group(2)))
    return SUPPORTED[0] <= tuple(version[:2]) <= SUPPORTED[1]


def _candidates():
    """(python.exe, 'X.Y') for Pythons installed in the usual places, newest first."""
    out = []
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    for p in (local / "Python").glob("pythoncore-3.*"):          # Python install manager
        m = re.match(r"pythoncore-(3\.\d+)(?:-64)?$", p.name)
        if m and (p / "python.exe").exists():
            out.append((str(p / "python.exe"), m.group(1)))
    for base in (local / "Programs" / "Python", Path(os.environ.get("ProgramFiles", r"C:\Program Files"))):
        for p in base.glob("Python3*"):                          # python.org installer
            m = re.match(r"Python3(\d+)$", p.name)
            if m and (p / "python.exe").exists():
                out.append((str(p / "python.exe"), f"3.{m.group(1)}"))
    out.sort(key=lambda x: tuple(int(n) for n in x[1].split(".")), reverse=True)
    return out


def has_ursina(python):
    return bool(python) and (Path(python).parent / "Lib" / "site-packages" / "ursina").is_dir()


def find_supported_python():
    """-> (python.exe, 'X.Y') of an installed Python that Panda3D supports, preferring one with ursina."""
    found = [c for c in _candidates() if supported(c[1])]
    with_ursina = [c for c in found if has_ursina(c[0])]
    return (with_ursina or found or [("", "")])[0]


def ursina_python(settings):
    """-> (python.exe, 'X.Y') to run ursina files with, or ('', '') if ursina hasn't been set up."""
    py = settings.get("ursina_interpreter") or ""
    if py and os.path.isfile(py):
        return py, settings.get("ursina_python_version") or ""
    py, ver = find_supported_python()
    if py and has_ursina(py):
        settings.set("ursina_interpreter", py, save=False)
        settings.set("ursina_python_version", ver)
        return py, ver
    return "", ""


def py_launcher():
    found = shutil.which("py")
    if found:
        return found
    alias = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WindowsApps" / "py.exe"
    return str(alias) if alias.exists() else ""


class UrsinaSetupDialog(QDialog):
    """Runs the setup steps one after another and shows what's happening."""
    ready = Signal(str, str)   # python.exe, version

    def __init__(self, settings, main_python, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.main_python = main_python
        self.target = ""
        self.version = ""
        self.proc = None
        self._buf = b""
        self._on_exit = None
        self.ok = False
        self.setWindowTitle("Set up ursina")
        self.resize(640, 460)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        head = QHBoxLayout()
        ic = QLabel()
        ic.setPixmap(icon("cube", C["purple"]).pixmap(28, 28))
        head.addWidget(ic)
        title = QLabel("Set up ursina (3D games)")
        title.setStyleSheet("font-size: 13pt; font-weight: 600;")
        head.addWidget(title, 1)
        lay.addLayout(head)
        self.intro = QLabel(
            f"ursina needs Panda3D, which has no build for very new Python versions yet. Python Supra will "
            f"install Python {TARGET} next to your current Python (nothing is removed), put ursina in it, and use "
            f"it automatically for files that import ursina. It downloads about 100 MB from python.org and PyPI.")
        self.intro.setWordWrap(True)
        self.intro.setStyleSheet(f"color: {C['text_dim']};")
        lay.addWidget(self.intro)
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
        self.log.setFont(QFont("Cascadia Mono", 9))
        self.log.setStyleSheet(f"background: {C['bg0']}; border: 1px solid {C['border']};")
        lay.addWidget(self.log, 1)
        row = QHBoxLayout()
        self.link = QPushButton("Download Python yourself ↗")
        self.link.setProperty("flat", True)
        self.link.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(DOWNLOAD_URL)))
        self.link.hide()
        row.addWidget(self.link)
        row.addStretch(1)
        self.start_btn = QPushButton("Set up ursina")
        self.start_btn.setProperty("accent", True)
        self.start_btn.clicked.connect(self.start)
        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self.close)
        row.addWidget(self.start_btn)
        row.addWidget(self.close_btn)
        lay.addLayout(row)

    # ------------------------------------------------------------------ helpers
    def _say(self, text, color=None):
        cur = self.log.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        fmt = cur.charFormat()
        fmt.setForeground(QColor(color or C["text"]))
        cur.insertText(text, fmt)
        self.log.setTextCursor(cur)
        self.log.ensureCursorVisible()

    def _step(self, text):
        self.step.setText(text)
        self._say(f"\n▸ {text}\n", C["accent"])

    def _run(self, program, args, on_exit, quiet=False):
        self._buf = b""
        self._quiet = quiet
        self._on_exit = on_exit
        p = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONIOENCODING", "utf-8")
        env.insert("PIP_DISABLE_PIP_VERSION_CHECK", "1")
        p.setProcessEnvironment(env)
        p.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        p.readyReadStandardOutput.connect(self._read)
        p.finished.connect(self._exited)
        p.errorOccurred.connect(self._failed_start)
        self.proc = p
        if not quiet:
            self._say(f"$ {Path(program).name} {' '.join(args)}\n", C["muted"])
        p.start(program, args)

    def _read(self):
        data = bytes(self.proc.readAllStandardOutput())
        self._buf += data
        if not self._quiet:
            text = data.decode("utf-8", "replace").replace("\r\n", "\n")
            text = "\n".join(seg.split("\r")[-1] for seg in text.split("\n"))   # progress bars: last update
            self._say(text)

    def _exited(self, code, _status=None):
        if self.proc is None:
            return
        self.proc.deleteLater()
        self.proc = None
        out = self._buf.decode("utf-8", "replace")
        cb, self._on_exit = self._on_exit, None
        if cb:
            cb(code, out)

    def _failed_start(self, err):
        if err == QProcess.ProcessError.FailedToStart and self.proc is not None:
            self.proc.deleteLater()
            self.proc = None
            cb, self._on_exit = self._on_exit, None
            if cb:
                cb(-1, "")

    def _fail(self, msg, show_link=False):
        self.bar.hide()
        self.step.setText("Setup didn't finish")
        self._say(f"\n✖ {msg}\n", C["red"])
        self.link.setVisible(show_link)
        self.start_btn.setText("Try again")
        self.start_btn.setEnabled(True)
        self.close_btn.setEnabled(True)

    # ------------------------------------------------------------------ steps
    def start(self):
        self.start_btn.setEnabled(False)
        self.close_btn.setEnabled(False)
        self.link.hide()
        self.bar.show()
        self._step("Checking your Python")
        self._run(self.main_python, ["-c", "import sys; print('%d.%d' % sys.version_info[:2])"], self._checked_main)

    def _checked_main(self, code, out):
        ver = out.strip().splitlines()[-1] if code == 0 and out.strip() else ""
        if ver and supported(ver):
            self._say(f"Your Python {ver} works with ursina - installing it there.\n")
            self.target, self.version = self.main_python, ver
            return self._install_ursina()
        if ver:
            self._say(f"Your Python is {ver}; Panda3D supports up to "
                      f"{SUPPORTED[1][0]}.{SUPPORTED[1][1]}, so another Python is needed for ursina.\n")
        py, v = find_supported_python()
        if py:
            self._say(f"Found Python {v}: {py}\n")
            self.target, self.version = py, v
            return self._install_ursina()
        launcher = py_launcher()
        if not launcher:
            return self._fail(f"The Python install manager ('py') wasn't found. Install Python {TARGET} from "
                              "python.org, then press Try again.", show_link=True)
        self._step(f"Installing Python {TARGET} (from python.org)")
        self._run(launcher, ["install", "-y", TARGET], self._installed_python)

    def _installed_python(self, code, out):
        py, v = find_supported_python()
        if py:
            self.target, self.version = py, v
            self._say(f"Python {v} is ready: {py}\n", C["green"])
            return self._install_ursina()
        launcher = py_launcher()
        self._run(launcher, [f"-V:{TARGET}", "-c", "import sys; print(sys.executable)"], self._located, quiet=True)

    def _located(self, code, out):
        lines = [l.strip() for l in out.splitlines() if l.strip().lower().endswith("python.exe")]
        if code == 0 and lines and os.path.isfile(lines[-1]):
            self.target, self.version = lines[-1], TARGET
            self._say(f"Python {TARGET} is ready: {self.target}\n", C["green"])
            return self._install_ursina()
        self._fail(f"Python {TARGET} couldn't be installed automatically. Install it from python.org (or run "
                   f"'py install {TARGET}' in a terminal), then press Try again.", show_link=True)

    def _install_ursina(self):
        self._step(f"Installing ursina into Python {self.version}")
        self._run(self.target, ["-m", "pip", "install", "--upgrade", "--no-warn-script-location", "ursina"], self._installed_ursina)

    def _installed_ursina(self, code, out):
        if code != 0:
            return self._fail("pip couldn't install ursina (see above). Check your internet connection and try "
                              "again.")
        self._step("Checking that ursina loads")
        self._run(self.target, ["-c", "import panda3d.core, ursina; print('ursina ok')"], self._verified)

    def _verified(self, code, out):
        if code != 0 or "ursina ok" not in out:
            return self._fail("ursina was installed but doesn't load (see above).")
        s = self.settings
        if os.path.normcase(self.target) != os.path.normcase(self.main_python):
            s.set("ursina_interpreter", self.target, save=False)
            s.set("ursina_python_version", self.version, save=False)
        else:
            s.set("ursina_interpreter", "", save=False)
            s.set("ursina_python_version", "", save=False)
        s.save()
        self.ok = True
        self.bar.hide()
        self.step.setText("ursina is ready")
        self._say(f"\n✔ ursina is ready. Files that import ursina will run with Python {self.version}.\n",
                  C["green"])
        self.start_btn.hide()
        self.close_btn.setEnabled(True)
        self.close_btn.setText("Done")
        self.close_btn.setProperty("accent", True)
        self.close_btn.style().unpolish(self.close_btn)
        self.close_btn.style().polish(self.close_btn)
        self.ready.emit(self.target, self.version)

    def closeEvent(self, e):
        if self.proc is not None:
            e.ignore()   # don't leave a half-finished install behind
            return
        super().closeEvent(e)

    def reject(self):
        if self.proc is None:
            super().reject()
