"""Python Supra Setup - the install wizard (built into "Python Supra Setup.exe" by build_installer.py).

Welcome -> Install location -> Options -> Installing -> Finish. Installs for the current user only (no admin
needed), adds shortcuts, an "Open with Python Supra" right-click entry for .py files, and registers the app in
Windows Settings > Apps so it can be uninstalled from there.

For testing:  "Python Supra Setup.exe" --silent --dir <folder> [--no-shortcuts] [--no-context] [--no-register]
"""
import ctypes
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QThread, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontDatabase, QIcon, QPalette, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QStackedWidget, QVBoxLayout,
                               QWidget)

APP = "Python Supra"
VERSION = "1.1.0"
EXE = "PythonSupra.exe"
SHORTCUT = "Python Supra.lnk"
REG_UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\PythonSupra"
REG_CONTEXT = r"Software\Classes\SystemFileAssociations\.py\shell\PythonSupra"
PYTHON_URL = "https://www.python.org/downloads/"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

C = {"bg0": "#17191c", "bg1": "#1e2024", "bg2": "#25282d", "bg3": "#2d3137", "border": "#33373e",
     "text": "#d6d9df", "dim": "#9aa1ac", "muted": "#6b7380", "accent": "#5aa9ff", "green": "#7fd88f",
     "red": "#ff6b6b", "yellow": "#ffcb6b"}


def resource(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def default_dir():
    return str(Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Programs" / APP)


def installed_pythons():
    """[(version text, python.exe)] newest first, from the usual install places."""
    out = []
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    for p in (local / "Python").glob("pythoncore-3.*"):
        m = re.match(r"pythoncore-3\.(\d+)", p.name)
        if m and (p / "python.exe").exists():
            out.append((int(m.group(1)), str(p / "python.exe")))
    for base in (local / "Programs" / "Python", Path(os.environ.get("ProgramFiles", r"C:\Program Files"))):
        for p in base.glob("Python3*"):
            m = re.match(r"Python3(\d+)$", p.name)
            if m and (p / "python.exe").exists():
                out.append((int(m.group(1)), str(p / "python.exe")))
    return [(f"3.{v}", p) for v, p in sorted(out, reverse=True)]


def payload_info(payload):
    with zipfile.ZipFile(payload) as z:
        infos = [i for i in z.infolist() if not i.is_dir()]
    return infos, sum(i.file_size for i in infos)


def free_bytes(path):
    p = Path(path)
    while not p.exists() and p.parent != p:
        p = p.parent
    try:
        return shutil.disk_usage(str(p)).free
    except OSError:
        return None


# --------------------------------------------------------------------------- the actual install steps
class Installer(QObject):
    progress = Signal(int, str)      # percent, what's happening
    finished = Signal(bool, str)     # ok, message

    def __init__(self, payload, target, shortcuts=True, start_menu=True, context=True, register=True):
        super().__init__()
        self.payload, self.target = payload, os.path.abspath(target)
        self.shortcuts, self.start_menu, self.context, self.register = shortcuts, start_menu, context, register

    def run(self):
        try:
            self._install()
            self.finished.emit(True, "")
        except Exception as e:   # shown to the user on the progress page
            self.finished.emit(False, f"{type(e).__name__}: {e}")

    def _install(self):
        exe = os.path.join(self.target, EXE)
        if os.path.exists(exe):
            try:
                with open(exe, "r+b"):
                    pass
            except PermissionError:
                raise RuntimeError("Python Supra is running from this folder. Close it, then press Retry.")
            self.progress.emit(1, "Removing the old version…")
            shutil.rmtree(os.path.join(self.target, "_internal"), ignore_errors=True)
            os.remove(exe)
        os.makedirs(self.target, exist_ok=True)
        infos, total = payload_info(self.payload)
        done = 0
        with zipfile.ZipFile(self.payload) as z:
            for i, info in enumerate(infos):
                z.extract(info, self.target)
                done += info.file_size
                if i % 25 == 0 or i == len(infos) - 1:
                    self.progress.emit(3 + int(85 * done / max(total, 1)), f"Copying {info.filename}")
        if not os.path.isfile(exe):
            raise RuntimeError("The app files are incomplete (PythonSupra.exe is missing).")
        if self.shortcuts or self.start_menu:
            self.progress.emit(90, "Creating shortcuts…")
            self._make_shortcuts(exe)
        if self.context:
            self.progress.emit(94, "Adding “Open with Python Supra” for .py files…")
            self._context_menu(exe)
        if self.register:
            self.progress.emit(97, "Registering with Windows…")
            self._register(exe, total)
        self.progress.emit(100, "Done")

    def _make_shortcuts(self, exe):
        q = lambda s: s.replace("'", "''")
        folders = []
        if self.shortcuts:
            folders.append("[Environment]::GetFolderPath('Desktop')")
        if self.start_menu:
            folders.append("[Environment]::GetFolderPath('Programs')")
        ps = ("$w = New-Object -ComObject WScript.Shell; "
              f"foreach ($d in @({', '.join(folders)})) {{ "
              f"$s = $w.CreateShortcut((Join-Path $d '{SHORTCUT}')); $s.TargetPath = '{q(exe)}'; "
              f"$s.WorkingDirectory = '{q(os.path.dirname(exe))}'; $s.IconLocation = '{q(exe)},0'; "
              "$s.Description = 'Python Supra - Python IDE for games'; $s.Save() }")
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True,
                           text=True, timeout=90, creationflags=NO_WINDOW)
        if r.returncode != 0:
            raise RuntimeError("Couldn't create the shortcuts: " + (r.stderr or r.stdout).strip()[:300])

    def _context_menu(self, exe):
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_CONTEXT) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "Open with Python Supra")
            winreg.SetValueEx(k, "Icon", 0, winreg.REG_SZ, f'"{exe}",0')
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_CONTEXT + r"\command") as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, f'"{exe}" "%1"')

    def _register(self, exe, total):
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_UNINSTALL) as k:
            for name, val in (("DisplayName", APP), ("DisplayVersion", VERSION), ("Publisher", APP),
                              ("DisplayIcon", f'"{exe}",0'), ("InstallLocation", self.target),
                              ("UninstallString", f'"{exe}" --uninstall'),
                              ("QuietUninstallString", f'"{exe}" --uninstall')):
                winreg.SetValueEx(k, name, 0, winreg.REG_SZ, val)
            winreg.SetValueEx(k, "EstimatedSize", 0, winreg.REG_DWORD, int(total / 1024))
            winreg.SetValueEx(k, "NoModify", 0, winreg.REG_DWORD, 1)
            winreg.SetValueEx(k, "NoRepair", 0, winreg.REG_DWORD, 1)


# --------------------------------------------------------------------------- wizard UI
STYLE = f"""
QWidget {{ background: {C['bg1']}; color: {C['text']}; font-size: 10pt; }}
#side {{ background: {C['bg0']}; }}
#side QLabel {{ background: transparent; }}
QLabel#title {{ font-size: 17pt; font-weight: 600; }}
QLabel#dim {{ color: {C['dim']}; }}
QLabel#muted {{ color: {C['muted']}; }}
QFrame#card {{ background: {C['bg2']}; border: 1px solid {C['border']}; border-radius: 8px; }}
QFrame#card QLabel, QFrame#card QCheckBox {{ background: transparent; }}
QLineEdit {{ background: {C['bg2']}; border: 1px solid {C['border']}; border-radius: 5px; padding: 6px 8px;
             selection-background-color: #2f4a66; }}
QLineEdit:focus {{ border-color: {C['accent']}; }}
QPushButton {{ background: {C['bg3']}; border: 1px solid {C['border']}; border-radius: 5px; padding: 7px 18px; }}
QPushButton:hover {{ background: #363b42; }}
QPushButton:disabled {{ color: {C['muted']}; }}
QPushButton[accent="true"] {{ background: #2f6fbf; border-color: #3a7fd4; color: white; font-weight: 600; }}
QPushButton[accent="true"]:hover {{ background: #3a7fd4; }}
QPushButton[accent="true"]:disabled {{ background: #2a3a4f; color: #8a97a8; }}
QCheckBox {{ spacing: 9px; padding: 3px 0; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid #4a505a; border-radius: 3px;
                        background: {C['bg2']}; }}
QCheckBox::indicator:checked {{ background: #2f6fbf; border-color: #3a7fd4; image: url({resource('check.svg').replace(chr(92), '/')}); }}
QProgressBar {{ background: {C['bg2']}; border: 1px solid {C['border']}; border-radius: 5px; height: 12px;
                text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {C['accent']}; border-radius: 4px; }}
QPlainTextEdit {{ background: {C['bg0']}; border: 1px solid {C['border']}; border-radius: 5px;
                  color: {C['muted']}; font-family: Consolas; font-size: 8pt; }}
"""

STEPS = ["Welcome", "Install location", "Options", "Installing", "Finish"]


class Wizard(QWidget):
    def __init__(self, payload):
        super().__init__()
        self.payload = payload
        self.infos, self.total = payload_info(payload)
        self.thread = None
        self.ok = False
        self.setWindowTitle(f"{APP} Setup")
        self.setFixedSize(780, 520)
        self.setWindowIcon(QIcon(resource("logo_256.png")))

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        side = QFrame(objectName="side")
        side.setFixedWidth(210)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(24, 28, 16, 20)
        logo = QLabel()
        logo.setPixmap(QPixmap(resource("logo_256.png")).scaled(64, 64, Qt.AspectRatioMode.KeepAspectRatio,
                                                                Qt.TransformationMode.SmoothTransformation))
        sl.addWidget(logo)
        sl.addSpacing(10)
        name = QLabel(APP)
        name.setStyleSheet("font-size: 13pt; font-weight: 600;")
        sl.addWidget(name)
        ver = QLabel(f"Version {VERSION}", objectName="muted")
        sl.addWidget(ver)
        sl.addSpacing(26)
        self.step_labels = []
        for s in STEPS:
            lab = QLabel(s)
            self.step_labels.append(lab)
            sl.addWidget(lab)
            sl.addSpacing(4)
        sl.addStretch(1)
        outer.addWidget(side)

        right = QVBoxLayout()
        right.setContentsMargins(34, 30, 30, 22)
        self.pages = QStackedWidget()
        right.addWidget(self.pages, 1)
        nav = QHBoxLayout()
        nav.addStretch(1)
        self.back = QPushButton("Back")
        self.back.clicked.connect(lambda: self.go(self.pages.currentIndex() - 1))
        self.next = QPushButton("Next")
        self.next.setProperty("accent", True)
        self.next.setDefault(True)
        self.next.clicked.connect(self._next)
        self.cancel = QPushButton("Cancel")
        self.cancel.clicked.connect(self.close)
        nav.addWidget(self.back)
        nav.addWidget(self.next)
        nav.addSpacing(8)
        nav.addWidget(self.cancel)
        right.addLayout(nav)
        outer.addLayout(right, 1)

        self._page_welcome()
        self._page_location()
        self._page_options()
        self._page_install()
        self._page_finish()
        self.go(0)

    # ------------------------------------------------------------------ pages
    def _page(self, title, subtitle=""):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        t = QLabel(title, objectName="title")
        lay.addWidget(t)
        if subtitle:
            s = QLabel(subtitle, objectName="dim")
            s.setWordWrap(True)
            lay.addWidget(s)
        lay.addSpacing(8)
        self.pages.addWidget(w)
        return lay

    def _page_welcome(self):
        lay = self._page(f"Welcome to {APP}",
                         "A Python IDE made for games: write, run and debug your code, install pygame and ursina "
                         "in one click, get help from Gemini, and export your games as .exe files.")
        card = QFrame(objectName="card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 14, 16, 14)
        for line in ("✦  Code editor with colours, autocomplete and a debugger",
                     "▶  Run games straight from the editor (restarts when you save)",
                     "📦  One-click pygame, pygame-ce and ursina",
                     "✎  Gemini assistant that can read, fix and test your code",
                     "🕘  File history, image and sound previews, export to .exe"):
            cl.addWidget(QLabel(line))
        lay.addWidget(card)
        lay.addStretch(1)
        lay.addWidget(QLabel("Click Next to choose where to install it.", objectName="muted"))

    def _page_location(self):
        lay = self._page("Where should Python Supra go?",
                         "It's installed just for you, so no administrator password is needed.")
        row = QHBoxLayout()
        self.dir_edit = QLineEdit(default_dir())
        self.dir_edit.textChanged.connect(self._update_space)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row.addWidget(self.dir_edit, 1)
        row.addWidget(browse)
        lay.addLayout(row)
        self.space = QLabel(objectName="muted")
        lay.addWidget(self.space)
        self.existing = QLabel()
        self.existing.setStyleSheet(f"color: {C['yellow']};")
        self.existing.setWordWrap(True)
        lay.addWidget(self.existing)
        lay.addStretch(1)
        self._update_space()

    def _page_options(self):
        lay = self._page("Choose your options")
        card = QFrame(objectName="card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 12, 16, 12)
        self.opt_desktop = QCheckBox("Create a desktop shortcut")
        self.opt_start = QCheckBox("Add to the Start menu")
        self.opt_context = QCheckBox("Add “Open with Python Supra” when you right-click a .py file")
        for cb in (self.opt_desktop, self.opt_start, self.opt_context):
            cb.setChecked(True)
            cl.addWidget(cb)
        lay.addWidget(card)
        lay.addSpacing(6)
        py = installed_pythons()
        pcard = QFrame(objectName="card")
        pl = QVBoxLayout(pcard)
        pl.setContentsMargins(16, 12, 16, 12)
        if py:
            vers = ", ".join(v for v, _ in py)
            lab = QLabel(f"✔  Python found ({vers}). Python Supra uses it to run your programs.")
            lab.setStyleSheet(f"color: {C['green']};")
            lab.setWordWrap(True)
            pl.addWidget(lab)
        else:
            lab = QLabel("⚠  No Python was found. Python Supra needs Python to run your programs - install it "
                         "from python.org (tick “Add python.exe to PATH”), before or after this setup.")
            lab.setStyleSheet(f"color: {C['yellow']};")
            lab.setWordWrap(True)
            pl.addWidget(lab)
            get = QPushButton("Get Python ↗")
            get.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(PYTHON_URL)))
            pl.addWidget(get, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(pcard)
        note = QLabel("Your settings, Gemini key and file history are kept if you already use Python Supra.",
                      objectName="muted")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addStretch(1)

    def _page_install(self):
        lay = self._page("Installing Python Supra", "This only takes a moment.")
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        lay.addWidget(self.bar)
        self.status = QLabel(objectName="dim")
        lay.addWidget(self.status)
        self.details = QPlainTextEdit(readOnly=True)
        self.details.setMaximumBlockCount(400)
        lay.addWidget(self.details, 1)

    def _page_finish(self):
        lay = self._page("Python Supra is ready! 🎉")
        self.finish_text = QLabel(objectName="dim")
        self.finish_text.setWordWrap(True)
        lay.addWidget(self.finish_text)
        lay.addSpacing(10)
        self.opt_launch = QCheckBox("Launch Python Supra now")
        self.opt_launch.setChecked(True)
        lay.addWidget(self.opt_launch)
        lay.addStretch(1)

    # ------------------------------------------------------------------ navigation
    def go(self, i):
        i = max(0, min(i, len(STEPS) - 1))
        self.pages.setCurrentIndex(i)
        for n, lab in enumerate(self.step_labels):
            if n == i:
                lab.setStyleSheet(f"color: {C['text']}; font-weight: 600; border-left: 3px solid {C['accent']};"
                                  " padding-left: 8px;")
            elif n < i:
                lab.setStyleSheet(f"color: {C['dim']}; padding-left: 11px;")
            else:
                lab.setStyleSheet(f"color: {C['muted']}; padding-left: 11px;")
        self.back.setVisible(i in (1, 2))
        self.cancel.setVisible(i < 3)
        self.next.setVisible(i != 3)
        self.next.setText({2: "Install", 4: "Finish"}.get(i, "Next"))
        self.next.setEnabled(True)
        if i == 1:
            self._update_space()

    def _next(self):
        i = self.pages.currentIndex()
        if i == 1 and not self._check_dir():
            return
        if i == 2:
            self.go(3)
            self._start_install()
            return
        if i == 4:
            if self.opt_launch.isChecked():
                exe = os.path.join(self.target(), EXE)
                subprocess.Popen([exe], cwd=os.path.dirname(exe), close_fds=True,
                                 creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
            self.close()
            return
        self.go(i + 1)

    def target(self):
        return os.path.abspath(os.path.expandvars(self.dir_edit.text().strip().strip('"')))

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Install Python Supra in…", os.path.dirname(self.target()))
        if d:
            d = os.path.normpath(d)
            if os.path.basename(d).lower() != APP.lower():
                d = os.path.join(d, APP)
            self.dir_edit.setText(d)

    def _update_space(self):
        need = self.total / 1_048_576
        free = free_bytes(self.target()) if self.dir_edit.text().strip() else None
        txt = f"Space needed: {need:.0f} MB"
        if free is not None:
            txt += f"     ·     Free on this drive: {free / 1_073_741_824:.1f} GB"
        self.space.setText(txt)
        exists = os.path.isfile(os.path.join(self.target(), EXE))
        self.existing.setText("Python Supra is already installed here - it will be updated." if exists else "")

    def _check_dir(self):
        t = self.dir_edit.text().strip()
        path = self.target()
        if not t or not os.path.isabs(path) or os.path.dirname(path) == path:
            QMessageBox.warning(self, "Install location", "Choose a folder, for example:\n" + default_dir())
            return False
        if os.path.isdir(path) and os.listdir(path) and not os.path.isfile(os.path.join(path, EXE)):
            ans = QMessageBox.question(self, "Install location", f"{path}\n\nThis folder isn't empty. Install "
                                       "Python Supra into it anyway?")
            if ans != QMessageBox.StandardButton.Yes:
                return False
        free = free_bytes(path)
        if free is not None and free < self.total * 1.1:
            QMessageBox.warning(self, "Install location", "There isn't enough free space on that drive.")
            return False
        return True

    # ------------------------------------------------------------------ installing
    def _start_install(self):
        self.bar.setValue(0)
        self.details.clear()
        self.cancel.setVisible(False)
        inst = Installer(self.payload, self.target(), self.opt_desktop.isChecked(), self.opt_start.isChecked(),
                         self.opt_context.isChecked(), True)
        self.thread = QThread(self)
        inst.moveToThread(self.thread)
        self.thread.started.connect(inst.run)
        inst.progress.connect(self._progress)
        inst.finished.connect(self._done)
        inst.finished.connect(self.thread.quit)
        self._inst = inst
        self.thread.start()

    def _progress(self, pct, text):
        self.bar.setValue(pct)
        self.status.setText(text if len(text) < 70 else text[:67] + "…")
        self.details.appendPlainText(text)

    def _done(self, ok, msg):
        self.ok = ok
        if ok:
            where = self.target()
            bits = []
            if self.opt_desktop.isChecked():
                bits.append("on your desktop")
            if self.opt_start.isChecked():
                bits.append("in the Start menu")
            found = f"You'll find it {' and '.join(bits)}. " if bits else ""
            self.finish_text.setText(f"Python Supra {VERSION} was installed in:\n{where}\n\n{found}To remove it "
                                     "later, use Settings → Apps → Installed apps.")
            self.go(4)
        else:
            self.status.setText("Setup couldn't finish")
            self.status.setStyleSheet(f"color: {C['red']};")
            self.details.appendPlainText("\n" + msg)
            self.next.setText("Retry")
            self.next.setVisible(True)
            self.next.setEnabled(True)
            self.back.setVisible(True)
            self.cancel.setVisible(True)
            try:
                self.next.clicked.disconnect()
            except (RuntimeError, TypeError):
                pass
            self.next.clicked.connect(self._retry)
            self.back.clicked.disconnect()
            self.back.clicked.connect(self._back_from_error)

    def _restore_nav(self):
        for b in (self.next, self.back):
            try:
                b.clicked.disconnect()
            except (RuntimeError, TypeError):
                pass
        self.next.clicked.connect(self._next)
        self.back.clicked.connect(lambda: self.go(self.pages.currentIndex() - 1))
        self.status.setStyleSheet("")

    def _retry(self):
        self._restore_nav()
        self.go(3)
        self._start_install()

    def _back_from_error(self):
        self._restore_nav()
        self.go(2)

    def closeEvent(self, e):
        if self.thread is not None and self.thread.isRunning():
            e.ignore()
            return
        if not self.ok and self.pages.currentIndex() < 3:
            ans = QMessageBox.question(self, f"{APP} Setup", "Cancel the installation?")
            if ans != QMessageBox.StandardButton.Yes:
                e.ignore()
                return
        super().closeEvent(e)


class DarkTitleBar(QObject):
    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Show and getattr(obj, "isWindow", None) and obj.isWindow():
            try:
                hwnd = int(obj.winId())
                v = ctypes.c_int(1)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(v), 4)
                cap = ctypes.c_int(0x001C1917)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(cap), 4)
            except Exception:
                pass
        return False


def silent(payload, argv):
    """--silent --dir X [--no-shortcuts] [--no-context] [--no-register]: install without questions."""
    target = argv[argv.index("--dir") + 1] if "--dir" in argv else default_dir()
    inst = Installer(payload, target, "--no-shortcuts" not in argv, "--no-shortcuts" not in argv,
                     "--no-context" not in argv, "--no-register" not in argv)
    result = {}
    inst.finished.connect(lambda ok, msg: result.update(ok=ok, msg=msg))
    inst.run()
    if not result.get("ok"):
        sys.stderr.write(result.get("msg", "failed") + "\n") if sys.stderr else None
    return 0 if result.get("ok") else 1


def main():
    payload = resource("payload.zip")
    if "--payload" in sys.argv:
        payload = sys.argv[sys.argv.index("--payload") + 1]
    if "--silent" in sys.argv:
        app = QApplication(sys.argv[:1])
        return silent(payload, sys.argv)
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PythonSupra.Setup")
    except Exception:
        pass
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    pal = QPalette()
    for role, col in ((QPalette.ColorRole.Window, C["bg1"]), (QPalette.ColorRole.WindowText, C["text"]),
                      (QPalette.ColorRole.Base, C["bg2"]), (QPalette.ColorRole.Text, C["text"]),
                      (QPalette.ColorRole.Button, C["bg3"]), (QPalette.ColorRole.ButtonText, C["text"]),
                      (QPalette.ColorRole.Highlight, "#2f4a66")):
        pal.setColor(role, QColor(col))
    app.setPalette(pal)
    fams = set(QFontDatabase.families())
    app.setFont(QFont(next((f for f in ("Segoe UI Variable Text", "Segoe UI") if f in fams), "Arial"), 10))
    app.setStyleSheet(STYLE)
    app._tb = DarkTitleBar(app)
    app.installEventFilter(app._tb)
    if not os.path.isfile(payload):
        QMessageBox.critical(None, f"{APP} Setup", "This setup file is damaged (its app files are missing).")
        return 1
    w = Wizard(payload)
    w.show()
    if os.environ.get("SUPRA_SETUP_SHOTS"):   # screenshots of each page, for testing
        _shots(app, w, os.environ["SUPRA_SETUP_SHOTS"])
        return 0
    return app.exec()


def _shots(app, w, folder):
    import time

    def pump(t=0.3):
        end = time.time() + t
        while time.time() < end:
            app.processEvents()
            time.sleep(0.01)
    pump(0.6)
    for i in range(3):
        w.go(i)
        pump()
        w.grab().save(os.path.join(folder, f"setup_{i}_{STEPS[i].replace(' ', '_').lower()}.png"))
    w.go(3)
    w.bar.setValue(64)
    w.status.setText("Copying _internal/PySide6/Qt6Gui.dll")
    pump()
    w.grab().save(os.path.join(folder, "setup_3_installing.png"))
    w.finish_text.setText(f"Python Supra {VERSION} was installed in:\n{default_dir()}\n\nYou'll find it on your "
                          "desktop and in the Start menu. To remove it later, use Settings → Apps → Installed apps.")
    w.go(4)
    pump()
    w.grab().save(os.path.join(folder, "setup_4_finish.png"))
    w.ok = True
    w.close()


if __name__ == "__main__":
    sys.exit(main())
