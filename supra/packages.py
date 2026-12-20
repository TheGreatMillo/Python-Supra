"""Package manager: one-click pygame / pygame-ce / ursina (and friends), any pip package, installed list."""
import json
import os
import re

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, Signal
from PySide6.QtGui import QColor, QTextCursor
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSplitter,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .icons import icon
from .theme import C, mono_font

FEATURED = [
    # pip name, title, description, import line, accent
    ("pygame-ce", "pygame-ce", "Community edition of pygame. Faster updates, supports the newest Python. Recommended.",
     "import pygame", "green"),
    ("pygame", "pygame", "The classic 2D game library. Can't be installed alongside pygame-ce.",
     "import pygame", "accent"),
    ("ursina", "ursina", "Easy 3D game engine built on Panda3D. Needs a Python version Panda3D supports.",
     "from ursina import *", "purple"),
    ("numpy", "numpy", "Fast arrays and maths.", "import numpy as np", "cyan"),
    ("pillow", "Pillow", "Open, edit and save images.", "from PIL import Image", "yellow"),
    ("requests", "requests", "Simple HTTP requests for web APIs.", "import requests", "orange"),
]
CONFLICTS = {"pygame": "pygame-ce", "pygame-ce": "pygame"}

MODULE_TO_PIP = {
    "PIL": "pillow", "cv2": "opencv-python", "sklearn": "scikit-learn", "yaml": "pyyaml", "bs4": "beautifulsoup4",
    "serial": "pyserial", "dotenv": "python-dotenv", "win32api": "pywin32", "win32con": "pywin32",
    "OpenGL": "PyOpenGL", "Crypto": "pycryptodome", "dateutil": "python-dateutil", "attr": "attrs",
    "google.generativeai": "google-generativeai", "skimage": "scikit-image", "wx": "wxPython", "gi": "PyGObject",
}


def _dist_version(python, dist):
    """Version of a package installed for another Python, read from its site-packages (no subprocess)."""
    import glob
    site = os.path.join(os.path.dirname(python), "Lib", "site-packages")
    for info in glob.glob(os.path.join(site, f"{dist}-*.dist-info")):
        return os.path.basename(info)[len(dist) + 1:-len(".dist-info")]
    return ""


def norm(name):
    return re.sub(r"[-_.]+", "-", name).lower()


class PackageCard(QFrame):
    def __init__(self, pip_name, title, desc, import_line, accent, manager):
        super().__init__()
        self.setObjectName("card")
        self.pip_name, self.import_line, self.manager = pip_name, import_line, manager
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(6)
        top = QHBoxLayout()
        name = QLabel(title)
        name.setStyleSheet(f"font-size: 11pt; font-weight: 600; color: {C.get(accent, accent)};")
        top.addWidget(name)
        top.addStretch(1)
        self.status = QLabel("…")
        self.status.setObjectName("muted")
        top.addWidget(self.status)
        lay.addLayout(top)
        d = QLabel(desc)
        d.setWordWrap(True)
        d.setStyleSheet(f"color: {C['text_dim']};")
        lay.addWidget(d, 1)
        row = QHBoxLayout()
        self.btn = QPushButton("Install")
        self.btn.setProperty("accent", True)
        self.btn.clicked.connect(self._main_action)
        self.imp = QPushButton("Insert import")
        self.imp.setToolTip(f"Adds  {import_line}  to the top of the current file")
        self.imp.clicked.connect(lambda: manager.insertImport.emit(self.import_line))
        self.up = QPushButton()
        self.up.setIcon(icon("upgrade"))
        self.up.setToolTip("Upgrade to the latest version")
        self.up.clicked.connect(lambda: manager.run_pip(["install", "--upgrade", self.pip_name]))
        row.addWidget(self.btn)
        row.addWidget(self.imp)
        row.addStretch(1)
        row.addWidget(self.up)
        lay.addLayout(row)
        self.installed = None

    def set_version(self, version):
        self.installed = version
        if version:
            self.status.setText(f"✔ {version}")
            self.status.setStyleSheet(f"color: {C['green']};")
            self.btn.setText("Uninstall")
            self.btn.setProperty("accent", False)
            self.up.setVisible(True)
        else:
            self.status.setText("not installed")
            self.status.setStyleSheet(f"color: {C['muted']};")
            self.btn.setText("Install")
            self.btn.setProperty("accent", True)
            self.up.setVisible(False)
        self.btn.style().unpolish(self.btn)
        self.btn.style().polish(self.btn)

    def _main_action(self):
        if self.installed:
            self.manager.uninstall(self.pip_name)
        elif self.pip_name == "ursina" and self.manager.ursina_setup:
            self.manager.ursina_setup()     # works out which Python can run ursina
        else:
            self.manager.install(self.pip_name)

    def set_elsewhere(self, version, python_version):
        """Installed for another Python that Python Supra uses automatically (ursina)."""
        self.installed = None
        self.status.setText(f"✔ {version} · Python {python_version}")
        self.status.setStyleSheet(f"color: {C['green']};")
        self.status.setToolTip("Files that import ursina run with this Python automatically.")
        self.btn.setText("Update")
        self.btn.setProperty("accent", False)
        self.up.setVisible(False)
        self.btn.style().unpolish(self.btn)
        self.btn.style().polish(self.btn)


class PackageManager(QDialog):
    insertImport = Signal(str)
    packagesChanged = Signal()

    def __init__(self, interpreter_getter, parent=None, ursina_info=None, ursina_setup=None):
        super().__init__(parent)
        self.setWindowTitle("Packages — Python Supra")
        self.resize(940, 720)
        self.interpreter_getter = interpreter_getter
        self.ursina_info = ursina_info      # -> (python, "X.Y") set up for ursina, or ("", "")
        self.ursina_setup = ursina_setup    # opens the ursina setup
        self.proc = None
        self.queue = []
        self.installed = {}
        self._list_buf = b""

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("Packages")
        title.setStyleSheet("font-size: 16pt; font-weight: 600;")
        head.addWidget(title)
        head.addStretch(1)
        self.interp_label = QLabel()
        self.interp_label.setObjectName("muted")
        head.addWidget(self.interp_label)
        lay.addLayout(head)

        grid = QGridLayout()
        grid.setSpacing(10)
        self.cards = {}
        for i, (pip_name, t, d, imp, acc) in enumerate(FEATURED):
            card = PackageCard(pip_name, t, d, imp, acc, self)
            self.cards[norm(pip_name)] = card
            grid.addWidget(card, i // 3, i % 3)
        lay.addLayout(grid)

        custom = QHBoxLayout()
        self.custom = QLineEdit(placeholderText="Any package from PyPI, e.g.  matplotlib   or   numpy==2.1")
        self.custom.returnPressed.connect(self._install_custom)
        b = QPushButton("Install")
        b.setIcon(icon("download"))
        b.setProperty("accent", True)
        b.clicked.connect(self._install_custom)
        pipup = QPushButton("Upgrade pip")
        pipup.clicked.connect(lambda: self.run_pip(["install", "--upgrade", "pip"]))
        custom.addWidget(self.custom, 1)
        custom.addWidget(b)
        custom.addWidget(pipup)
        lay.addLayout(custom)

        split = QSplitter(Qt.Orientation.Vertical)
        lay.addWidget(split, 1)

        table_box = QWidget()
        tl = QVBoxLayout(table_box)
        tl.setContentsMargins(0, 0, 0, 0)
        trow = QHBoxLayout()
        lab = QLabel("INSTALLED")
        lab.setObjectName("sectionTitle")
        trow.addWidget(lab)
        trow.addStretch(1)
        self.filter = QLineEdit(placeholderText="Filter…")
        self.filter.setMaximumWidth(220)
        self.filter.textChanged.connect(self._apply_filter)
        trow.addWidget(self.filter)
        refresh = QPushButton()
        refresh.setIcon(icon("refresh"))
        refresh.setToolTip("Refresh list")
        refresh.clicked.connect(self.refresh)
        trow.addWidget(refresh)
        self.up_sel = QPushButton("Upgrade")
        self.up_sel.clicked.connect(self._upgrade_selected)
        self.rm_sel = QPushButton("Uninstall")
        self.rm_sel.clicked.connect(self._uninstall_selected)
        trow.addWidget(self.up_sel)
        trow.addWidget(self.rm_sel)
        tl.addLayout(trow)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Package", "Version"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        tl.addWidget(self.table, 1)
        split.addWidget(table_box)

        log_box = QWidget()
        ll = QVBoxLayout(log_box)
        ll.setContentsMargins(0, 0, 0, 0)
        lrow = QHBoxLayout()
        lab2 = QLabel("PIP OUTPUT")
        lab2.setObjectName("sectionTitle")
        lrow.addWidget(lab2)
        lrow.addStretch(1)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.setMaximumWidth(160)
        self.busy.setMaximumHeight(8)
        self.busy.hide()
        lrow.addWidget(self.busy)
        ll.addLayout(lrow)
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setObjectName("console")
        self.log.setFont(mono_font(9))
        ll.addWidget(self.log, 1)
        split.addWidget(log_box)
        split.setSizes([260, 160])

        tip = QLabel("Tip: pygame and pygame-ce both provide <code>import pygame</code> — install only one of them.")
        tip.setObjectName("muted")
        lay.addWidget(tip)

    # ------------------------------------------------------------------ public
    def showEvent(self, e):
        super().showEvent(e)
        self.interp_label.setText(f"Installing into:  {self.interpreter_getter()}")
        if not self.installed and not self.proc:
            self.refresh()

    def install(self, pip_name):
        key = norm(pip_name.split("=")[0].split("<")[0].split(">")[0].strip())
        other = CONFLICTS.get(key)
        if other and norm(other) in self.installed:
            ans = QMessageBox.question(
                self, "Replace package?",
                f"{other} is installed and conflicts with {pip_name} (both provide 'import pygame').\n\n"
                f"Uninstall {other} and install {pip_name}?")
            if ans != QMessageBox.StandardButton.Yes:
                return
            self.queue.append(["uninstall", "-y", other])
        self.run_pip(["install", pip_name])

    def uninstall(self, pip_name):
        if QMessageBox.question(self, "Uninstall", f"Uninstall {pip_name}?") == QMessageBox.StandardButton.Yes:
            self.run_pip(["uninstall", "-y", pip_name])

    def run_pip(self, args):
        if self.proc is not None:
            self.queue.append(args)
            self._log(f"(queued) pip {' '.join(args)}\n", C["muted"])
            return
        self._start(args)

    def refresh(self):
        self.run_pip(["list", "--format=json", "--disable-pip-version-check"])

    # ------------------------------------------------------------------ internals
    def _install_custom(self):
        names = self.custom.text().split()
        if names:
            self.custom.clear()
            for n in names:
                self.install(n)

    def _selected_names(self):
        rows = {i.row() for i in self.table.selectedIndexes()}
        return [self.table.item(r, 0).text() for r in sorted(rows)]

    def _upgrade_selected(self):
        names = self._selected_names()
        if names:
            self.run_pip(["install", "--upgrade", *names])

    def _uninstall_selected(self):
        names = self._selected_names()
        if names and QMessageBox.question(self, "Uninstall", "Uninstall " + ", ".join(names) + "?") \
                == QMessageBox.StandardButton.Yes:
            self.run_pip(["uninstall", "-y", *names])

    def _log(self, text, color=None):
        cur = self.log.textCursor()
        cur.movePosition(QTextCursor.MoveOperation.End)
        fmt = cur.charFormat()
        fmt.setForeground(QColor(color or C["text"]))
        cur.insertText(text, fmt)
        self.log.setTextCursor(cur)
        self.log.ensureCursorVisible()

    def _start(self, args):
        py = self.interpreter_getter()
        self._args = args
        self._listing = args[0] == "list"
        self._list_buf = b""
        self._failed_build = False
        self.proc = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONIOENCODING", "utf-8")
        env.insert("PYTHONUNBUFFERED", "1")
        self.proc.setProcessEnvironment(env)
        self.proc.readyReadStandardOutput.connect(self._out)
        self.proc.readyReadStandardError.connect(self._err)
        self.proc.finished.connect(self._done)
        self.proc.errorOccurred.connect(self._error)
        if not self._listing:
            self._log(f"\n$ pip {' '.join(args)}\n", C["accent"])
        self.busy.show()
        self.proc.start(py, ["-m", "pip", *args, "--disable-pip-version-check"] if args[0] != "list"
                        else ["-m", "pip", *args])

    def _out(self):
        data = bytes(self.proc.readAllStandardOutput())
        if self._listing:
            self._list_buf += data
            return
        text = data.decode("utf-8", "replace").replace("\r\n", "\n")
        if "Failed to build" in text or "subprocess-exited-with-error" in text:
            self._failed_build = True
        self._log(text)

    def _err(self):
        text = bytes(self.proc.readAllStandardError()).decode("utf-8", "replace").replace("\r\n", "\n")
        if any(s in text for s in ("Failed to build", "subprocess-exited-with-error", "No matching distribution",
                                   "ResolutionImpossible", "Could not find a version")):
            self._failed_build = True
        if self._listing and "WARNING" in text:
            return
        self._log(text, C["err_text"] if "ERROR" in text else C["yellow"])

    def _error(self, err):
        if err == QProcess.ProcessError.FailedToStart:
            self._log(f"Couldn't start {self.interpreter_getter()} — check the interpreter in Settings.\n", C["red"])
            self._done(-1, None)

    def _done(self, code, status=None):
        if self.proc is None:
            return
        self.proc.deleteLater()
        self.proc = None
        if self._listing:
            try:
                data = json.loads(self._list_buf.decode("utf-8", "replace") or "[]")
                self.installed = {norm(p["name"]): p["version"] for p in data}
                self._fill_table(data)
            except ValueError:
                self._log("Couldn't read the package list.\n", C["red"])
        else:
            if code == 0:
                self._log("✔ Done\n", C["green"])
            else:
                self._log(f"✖ pip exited with code {code}\n", C["red"])
                names = {norm(a) for a in self._args}
                if self._failed_build and "pygame" in names:
                    self._log("Hint: classic pygame may not have a ready-made build for this Python version yet.\n"
                              "      Try pygame-ce instead — it works the same way (import pygame).\n", C["yellow"])
                elif self._failed_build and "ursina" in names:
                    self._log("Hint: ursina needs Panda3D, which may not have a build for this Python version yet.\n"
                              "      Use Packages → Set Up ursina: it installs a Python that works and uses it\n"
                              "      automatically for ursina files.\n", C["yellow"])
                elif self._failed_build:
                    self._log("Hint: this package may not support this Python version yet. You can pick a\n"
                              "      different Python in Settings → Python interpreter.\n", C["yellow"])
            self.packagesChanged.emit()
        if self.queue:
            self._start(self.queue.pop(0))
        elif not self._listing:
            self.refresh()
        else:
            self.busy.hide()

    def _fill_table(self, data):
        self.table.setRowCount(0)
        for p in sorted(data, key=lambda x: x["name"].lower()):
            r = self.table.rowCount()
            self.table.insertRow(r)
            n = QTableWidgetItem(p["name"])
            v = QTableWidgetItem(p["version"])
            v.setForeground(QColor(C["text_dim"]))
            self.table.setItem(r, 0, n)
            self.table.setItem(r, 1, v)
        self._apply_filter(self.filter.text())
        for key, card in self.cards.items():
            card.set_version(self.installed.get(key))
        card = self.cards.get("ursina")
        if card and not self.installed.get("ursina") and self.ursina_info:
            py, ver = self.ursina_info()
            if py:
                card.set_elsewhere(_dist_version(py, "ursina") or "installed", ver)

    def _apply_filter(self, text):
        t = text.lower().strip()
        for r in range(self.table.rowCount()):
            self.table.setRowHidden(r, bool(t) and t not in self.table.item(r, 0).text().lower())

    def closeEvent(self, e):
        if self.proc is not None:
            if QMessageBox.question(self, "pip is still running",
                                    "A pip command is still running. Close anyway? (It will keep running.)") \
                    != QMessageBox.StandardButton.Yes:
                e.ignore()
                return
        super().closeEvent(e)
