"""Python Supra main window: wires the editor, file browser, console, debugger, packages and Gemini together."""
import os
import re
import subprocess
import sys
import time

from PySide6.QtCore import QByteArray, QFileSystemWatcher, QProcess, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QApplication, QDockWidget, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPushButton, QSizePolicy,
                               QStackedWidget, QTabWidget, QToolBar, QToolButton, QToolTip, QVBoxLayout, QWidget)

from . import config, history
from .console import TB_FILE, ConsolePanel
from .debugger import DebugPanel, DebugSession
from .editor import EditorTab
from .explorer import Explorer, is_text_file
from .ai_tools import FileTools, replace_text
from .gemini import AssistantPanel
from .icons import app_icon, icon, logo_pixmap
from .packages import MODULE_TO_PIP, PackageManager
from .problems_panel import ProblemsPanel
from .ghost import GhostClient
from . import challenges as challenges_mod
from .challenges import ChallengesPanel
from .search_panel import SearchPanel
from .sprite_editor import SpriteEditor, sprite_code
from . import code_intel, mistakes
from .settings_dialog import SettingsDialog
from .ursina_setup import UrsinaSetupDialog, ursina_python
from .templates import TEMPLATES
from .theme import C


URSINA_RE = re.compile(r"^[ \t]*(?:from[ \t]+ursina\b|import[ \t]+ursina\b)", re.M)


class Welcome(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        outer = QHBoxLayout(self)
        outer.setContentsMargins(60, 40, 60, 40)
        outer.addStretch(1)
        col = QVBoxLayout()
        col.setSpacing(10)
        col.addStretch(1)
        logo = QLabel()
        logo.setPixmap(logo_pixmap(112))
        col.addWidget(logo, 0, Qt.AlignmentFlag.AlignLeft)
        title = QLabel("Python Supra")
        title.setStyleSheet("font-size: 30pt; font-weight: 700; letter-spacing: 0.5px;")
        col.addWidget(title)
        sub = QLabel("Write, run and debug Python — built for games with pygame and ursina.")
        sub.setStyleSheet(f"color:{C['text_dim']}; font-size: 11pt;")
        col.addWidget(sub)
        col.addSpacing(18)

        cols = QHBoxLayout()
        cols.setSpacing(28)
        start = QVBoxLayout()
        start.setSpacing(6)
        lab = QLabel("START")
        lab.setObjectName("sectionTitle")
        start.addWidget(lab)
        for ic, color, text, slot in (
            ("new_file", "accent", "New Python file", win.new_file),
            ("open", "yellow", "Open file…", win.open_file_dialog),
            ("folder", "folder", "Open folder…", win.explorer.choose_folder),
            ("game", "green", "New pygame game", lambda: win.new_from_template("Pygame game")),
            ("cube", "purple", "New ursina 3D game", lambda: win.new_from_template("Ursina 3D game")),
            ("brush", "pink", "Draw a pixel sprite", lambda: win.open_sprite_editor()),
            ("package", "orange", "Install packages…", win.show_packages),
            ("sparkle", "gemini", "Connect Gemini…", lambda: win.show_settings(1)),
        ):
            b = QPushButton(f"  {text}")
            b.setObjectName("welcomeButton")
            b.setIcon(icon(ic, color))
            b.setIconSize(QSize(18, 18))
            b.setMinimumWidth(260)
            b.clicked.connect(slot)
            start.addWidget(b)
        start.addStretch(1)
        cols.addLayout(start)

        recent = QVBoxLayout()
        lab2 = QLabel("RECENT")
        lab2.setObjectName("sectionTitle")
        recent.addWidget(lab2)
        self.recent = QListWidget()
        self.recent.setMinimumWidth(320)
        self.recent.setStyleSheet(f"background: transparent;")
        self.recent.itemActivated.connect(lambda it: win.open_file(it.data(Qt.ItemDataRole.UserRole)))
        self.recent.itemClicked.connect(lambda it: win.open_file(it.data(Qt.ItemDataRole.UserRole)))
        recent.addWidget(self.recent, 1)
        keys = QLabel("F5  Run      F6  Debug      F9  Breakpoint      Ctrl+F  Find      Ctrl+/  Comment")
        keys.setObjectName("muted")
        recent.addWidget(keys)
        cols.addLayout(recent)
        col.addLayout(cols)
        col.addStretch(2)
        outer.addLayout(col)
        outer.addStretch(1)

    def refresh(self):
        self.recent.clear()
        for p in self.win.settings.get("recent_files"):
            if os.path.exists(p):
                it = QListWidgetItem(icon("pyfile" if p.endswith(".py") else "file", "accent"), f"{os.path.basename(p)}")
                it.setToolTip(p)
                it.setData(Qt.ItemDataRole.UserRole, p)
                self.recent.addItem(it)
        if not self.recent.count():
            it = QListWidgetItem("No recent files yet")
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.recent.addItem(it)


class _ClickLabel(QLabel):
    clicked = Signal()

    def mousePressEvent(self, e):
        self.clicked.emit()
        super().mousePressEvent(e)


class MainWindow(QMainWindow):
    def __init__(self, files_to_open=None):
        super().__init__()
        self.settings = config.Settings()
        self.ghost_client = GhostClient(self.settings, self)
        self.setWindowTitle(config.APP_NAME)
        self.setWindowIcon(app_icon())
        self.resize(1440, 900)
        self.setDockNestingEnabled(True)
        self.setTabPosition(Qt.DockWidgetArea.AllDockWidgetAreas, QTabWidget.TabPosition.North)
        self.setAcceptDrops(True)
        self._untitled = 0
        self.python_version = ""
        self.run_started = 0.0
        self.run_mode = None            # None | "run" | "debug"
        self.debug_target = None
        self.run_path = None            # the script the Output panel is running
        self._preparing_run = False
        self.package_dialog = None
        self._restart_timer = QTimer(self, singleShot=True, interval=120)
        self._restart_timer.timeout.connect(self._restart_after_save)

        # ---------------- central: welcome / editor tabs
        self.stack = QStackedWidget()
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.explorer = Explorer()
        self.welcome = Welcome(self)
        self.stack.addWidget(self.welcome)
        self.stack.addWidget(self.tabs)
        self.setCentralWidget(self.stack)

        # ---------------- docks
        self.explorer.openFile.connect(self.open_file)
        self.explorer.runFile.connect(lambda p: (self.open_file(p), self.run_current()))
        self.explorer.folderChanged.connect(lambda f: self.settings.set("last_folder", f))
        self.explorer.fileRenamed.connect(self._file_renamed)
        self.explorer.historyRequested.connect(lambda p: self.open_file(p) and self.show_history())
        self.explorer.insertAsset.connect(self.insert_asset_code)
        self.explorer.spriteRequested.connect(
            lambda p: self.open_sprite_editor(folder=p) if os.path.isdir(p) else self.open_sprite_editor(p))
        self.explorer_dock = self._dock("Explorer", self.explorer, Qt.DockWidgetArea.LeftDockWidgetArea)

        self.debug_panel = DebugPanel()
        self.debug_dock = self._dock("Debug", self.debug_panel, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.tabifyDockWidget(self.explorer_dock, self.debug_dock)
        self.practice = ChallengesPanel(self.settings, self._current_code, self.interpreter)
        self.practice.openChallenge.connect(self.open_challenge)
        self.practice.askGemini.connect(self._ask_gemini_text)
        self.practice.completed.connect(
            lambda cid: self.statusBar().showMessage(f"🎉 Challenge complete: {challenges_mod.BY_ID[cid].title}", 6000))
        self.practice_dock = self._dock("Practice", self.practice, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.tabifyDockWidget(self.debug_dock, self.practice_dock)
        self.search_panel = SearchPanel(self._search_root, self._open_texts, self._apply_file_changes)
        self.search_panel.openLocation.connect(self._open_search_hit)
        self.search_dock = self._dock("Search", self.search_panel, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.tabifyDockWidget(self.explorer_dock, self.search_dock)
        self.explorer_dock.raise_()

        self.assistant = AssistantPanel(self.settings, self._gemini_context, tools=FileTools(self))
        self.assistant.insertCode.connect(self.insert_code)
        self.assistant.newFile.connect(lambda code: self.new_file(code))
        self.assistant.openSettings.connect(lambda: self.show_settings(1))
        self.gemini_dock = self._dock("Gemini", self.assistant, Qt.DockWidgetArea.RightDockWidgetArea)

        self.output = ConsolePanel(
            "Output", "Your program's input goes here — press F5 to run",
            active_placeholder="Program running — type here (e.g. your answer to input()) and press Enter")
        self.output.stopRequested.connect(self.stop)
        self.output.view.openLocation.connect(self.open_file)
        self.output.view.missingModule.connect(self._missing_module)
        self.output.runner.finished.connect(self._process_finished)
        self.output_dock = self._dock("Output", self.output, Qt.DockWidgetArea.BottomDockWidgetArea)

        self.shell = ConsolePanel("Python shell — type Python and press Enter", ">>> Python expression or statement", repl=True)
        self.shell.stopRequested.connect(lambda: self.shell.runner.kill())
        self.shell.view.openLocation.connect(self.open_file)
        self.shell.runner.finished.connect(lambda code: (self.shell.set_running(False, "Python shell stopped — click ↻ to restart"),
                                                         self.shell.view.append(f"\n[shell exited with code {code}]\n", "sys")))
        rb = QToolButton()
        rb.setIcon(icon("restart", "green"))
        rb.setToolTip("Restart shell")
        rb.clicked.connect(self.restart_shell)
        self.shell.extra_buttons.insertWidget(1, rb)
        self.shell_dock = self._dock("Shell", self.shell, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.tabifyDockWidget(self.output_dock, self.shell_dock)
        self.problems_panel = ProblemsPanel()
        self.problems_panel.openLocation.connect(self._goto_problem)
        self.problems_dock = self._dock("Problems", self.problems_panel, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.problems_panel.countChanged.connect(
            lambda n: self.problems_dock.setWindowTitle(f"Problems ({n})" if n else "Problems"))
        self.tabifyDockWidget(self.shell_dock, self.problems_dock)
        self.output_dock.raise_()
        self.shell_dock.visibilityChanged.connect(self._shell_visible)

        self.info_bar = self._make_info_bar()
        self.output.layout().insertWidget(1, self.info_bar)

        self.resizeDocks([self.explorer_dock, self.gemini_dock], [290, 380], Qt.Orientation.Horizontal)
        self.resizeDocks([self.output_dock], [280], Qt.Orientation.Vertical)

        # ---------------- debugger session
        self.session = DebugSession(self)
        self.session.paused.connect(self._dbg_paused)
        self.session.variables.connect(self.debug_panel.show_variables)
        self.session.evalResult.connect(self._dbg_eval_result)
        self.session.resumed.connect(self._dbg_resumed)
        self.session.connected.connect(lambda v: self.output.view.append(f"Debugger attached (Python {v})\n", "sys"))
        self.debug_panel.action.connect(self._debug_action)
        self.debug_panel.frameSelected.connect(lambda i: self.session.command("frame", index=i))
        self.debug_panel.watchesChanged.connect(self._watches_changed)
        self.debug_panel.evaluate.connect(self._evaluate)
        self.debug_panel.openLocation.connect(self.open_file)

        self.watcher = QFileSystemWatcher(self)
        self.watcher.fileChanged.connect(self._file_changed_on_disk)

        self._build_actions()
        self._build_menus()
        self._build_toolbar()
        self._build_statusbar()
        self._restore_state(files_to_open)
        self._detect_python_version()

    # ================================================================== layout helpers
    def _dock(self, title, widget, area):
        d = QDockWidget(title, self)
        d.setObjectName(f"dock_{title}")
        d.setWidget(widget)
        d.setTitleBarWidget(QWidget())
        d.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.addDockWidget(area, d)
        return d

    def _make_info_bar(self):
        bar = QFrame()
        bar.setObjectName("infoBar")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(10, 5, 6, 5)
        self.info_label = QLabel()
        lay.addWidget(self.info_label, 1)
        self.info_buttons = QHBoxLayout()
        lay.addLayout(self.info_buttons)
        close = QToolButton()
        close.setIcon(icon("close"))
        close.clicked.connect(bar.hide)
        lay.addWidget(close)
        bar.hide()
        return bar

    def _act(self, text, slot, shortcut=None, ic=None, color=None, tip=None):
        a = QAction(text, self)
        if ic:
            a.setIcon(icon(ic, color))
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
            a.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        if tip:
            a.setToolTip(tip)
        a.triggered.connect(lambda checked=False: slot())
        self.addAction(a)
        return a

    def _build_actions(self):
        A = self._act
        self.a_new = A("New File", self.new_file, "Ctrl+N", "new_file", tip="New file (Ctrl+N)")
        self.a_open = A("Open File…", self.open_file_dialog, "Ctrl+O", "open", tip="Open file (Ctrl+O)")
        self.a_open_folder = A("Open Folder…", self.explorer.choose_folder, "Ctrl+Shift+O", "folder")
        self.a_save = A("Save", self.save, "Ctrl+S", "save", tip="Save (Ctrl+S)")
        self.a_save_as = A("Save As…", self.save_as, "Ctrl+Shift+S")
        self.a_save_all = A("Save All", self.save_all, "Ctrl+Alt+S")
        self.a_close = A("Close Tab", lambda: self.close_tab(self.tabs.currentIndex()), "Ctrl+W")
        self.a_history = A("File History…", self.show_history, "Ctrl+Alt+H", "history", tip="Earlier versions of this file")
        self.a_export = A("Export as .exe…", self.export_exe, "", "export",
                          tip="Build a .exe of this program that runs without Python")
        self.a_settings = A("Settings…", self.show_settings, "Ctrl+,", "settings", tip="Settings (Ctrl+,)")
        self.a_exit = A("Exit", self.close)

        self.a_find = A("Find", lambda: self._with_tab(lambda t: t.find_bar.show_bar(False)), "Ctrl+F", "search")
        self.a_replace = A("Replace", lambda: self._with_tab(lambda t: t.find_bar.show_bar(True)), "Ctrl+H")
        self.a_find_next = A("Find Next", lambda: self._with_tab(lambda t: t.find_bar.find(True)), "F3")
        self.a_find_prev = A("Find Previous", lambda: self._with_tab(lambda t: t.find_bar.find(False)), "Shift+F3")
        self.a_goto = A("Go to Line…", self.goto_line, "Ctrl+G")
        self.a_comment = A("Toggle Comment	Ctrl+/", lambda: self._with_editor(lambda e: e.toggle_comment()))
        self.a_dup = A("Duplicate Line	Ctrl+D", lambda: self._with_editor(lambda e: e.duplicate_line()))
        self.a_del_line = A("Delete Line	Ctrl+Shift+K", lambda: self._with_editor(lambda e: e.delete_line()))
        self.a_quick_fix = A("Quick Fix", lambda: self._with_editor(lambda e: e.quick_fix()), "Ctrl+.", "sparkle",
                             "yellow", "Fix the mistake under the cursor (Ctrl+.)")
        self.a_problems = A("Show Problems", self.show_problems, "Ctrl+Shift+M")
        self.a_goto_def = A("Go to Definition", lambda: self._with_editor(lambda e: e.go_to_definition()), "F12",
                            tip="Jump to where the name under the cursor is made (F12 or Ctrl+click)")
        self.a_back = A("Go Back", self.go_back, "Alt+Left", tip="Go back to where you were before jumping (Alt+←)")
        self.a_back.setEnabled(False)
        self._nav_back = []
        self.a_sprite = A("Pixel Sprite Editor", lambda: self.open_sprite_editor(), "Ctrl+Alt+P", "brush", "pink",
                          "Draw pixel-art sprites and animations for your games (Ctrl+Alt+P)")
        self.a_search_all = A("Search All Files", self.show_search, "Ctrl+Shift+F", "search", None,
                              "Search (and replace) in every file of the open folder (Ctrl+Shift+F)")
        self.a_rename = A("Rename Everywhere…", self._rename_key, "F2", "rename",
                          None, "Rename a variable, function or class in every file that uses it (F2)")
        self.a_tidy = A("Tidy My Code", self.tidy_current, "Shift+Alt+F", "tidy", None,
                        "Fix indentation, spacing and blank lines (Shift+Alt+F)")
        self.a_practice = A("Practice Challenges", self.show_practice, "Ctrl+Shift+L", "target", "green",
                            "Practice challenges with automatic answer checking (Ctrl+Shift+L)")
        self.a_check_answer = A("Check My Answer", lambda: (self.show_practice(), self.practice.check_current()),
                                "Ctrl+Alt+Return", tip="Check the challenge answer in the editor")
        self.a_zoom_in = A("Zoom In", lambda: self._zoom(1), "Ctrl+=")
        self.a_zoom_out = A("Zoom Out", lambda: self._zoom(-1), "Ctrl+-")
        self.a_zoom_reset = A("Reset Zoom", lambda: self._zoom(0), "Ctrl+0")

        self.a_run = A("Run", self.run_current, "F5", "run", "green", "Run current file (F5)")
        self.a_run_ext = A("Run in External Terminal", self.run_external, "Ctrl+F5", "terminal")
        self.a_debug = A("Start Debugging", self.debug_current, "F6", "debug", "orange", "Debug current file (F6)")
        self.a_stop = A("Stop", self.stop, "Shift+F5", "stop", "red", "Stop (Shift+F5)")
        self.a_continue = A("Continue", lambda: self._debug_action("continue"), "F8", "continue", "green")
        self.a_pause = A("Pause", lambda: self._debug_action("pause"), None, "pause", "yellow")
        self.a_next = A("Step Over", lambda: self._debug_action("next"), "F10", "step_over", "accent")
        self.a_step = A("Step Into", lambda: self._debug_action("step"), "F11", "step_into", "accent")
        self.a_out = A("Step Out", lambda: self._debug_action("out"), "Shift+F11", "step_out", "accent")
        self.a_bp = A("Toggle Breakpoint", lambda: self._with_editor(lambda e: e.toggle_breakpoint()), "F9")
        self.a_bp_clear = A("Remove All Breakpoints", self.clear_all_breakpoints)
        self.a_entry = A("Debug (Stop at First Line)", lambda: self.debug_current(stop_on_entry=True), "Ctrl+F6")
        self.a_shell = A("Python Shell", self.show_shell, "Ctrl+`", "terminal")
        self.a_restart_on_save = QAction("Restart Program When You Save", self, checkable=True)
        self.a_restart_on_save.setChecked(bool(self.settings.get("restart_on_save")))
        self.a_restart_on_save.setToolTip("While your program runs, saving a file in its folder restarts it")
        self.a_restart_on_save.toggled.connect(lambda on: self.settings.set("restart_on_save", on))

        self.a_packages = A("Package Manager…", self.show_packages, "Ctrl+Shift+P", "package", "orange", "Packages (Ctrl+Shift+P)")
        self.a_gemini = A("Gemini Assistant", self.toggle_gemini, "Ctrl+Shift+G", "sparkle", "gemini", "Gemini assistant (Ctrl+Shift+G)")
        self.a_explain = A("Explain Selection / File", lambda: self._gemini_quick("explain"), "Ctrl+Shift+E")
        self.a_fix = A("Fix Last Error", lambda: self._gemini_quick("fix"), "Ctrl+Shift+R")
        self._update_run_actions()

    def _build_menus(self):
        mb = self.menuBar()
        f = mb.addMenu("File")
        f.addAction(self.a_new)
        tmpl = f.addMenu(icon("layers"), "New from Template")
        for name in TEMPLATES:
            tmpl.addAction(name, lambda _=False, n=name: self.new_from_template(n))
        f.addAction(self.a_sprite)
        f.addSeparator()
        f.addAction(self.a_open)
        f.addAction(self.a_open_folder)
        self.recent_menu = f.addMenu("Open Recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        f.addSeparator()
        for a in (self.a_save, self.a_save_as, self.a_save_all):
            f.addAction(a)
        f.addAction(self.a_history)
        f.addAction(self.a_export)
        f.addSeparator()
        f.addAction(self.a_close)
        f.addAction(self.a_settings)
        f.addSeparator()
        f.addAction(self.a_exit)

        e = mb.addMenu("Edit")
        e.addAction("Undo	Ctrl+Z", lambda: self._with_editor(lambda ed: ed.undo()))
        e.addAction("Redo	Ctrl+Y", lambda: self._with_editor(lambda ed: ed.redo()))
        e.addSeparator()
        for a in (self.a_find, self.a_replace, self.a_find_next, self.a_find_prev, self.a_goto):
            e.addAction(a)
        e.addSeparator()
        for a in (self.a_comment, self.a_dup, self.a_del_line):
            e.addAction(a)
        e.addSeparator()
        e.addAction(self.a_search_all)
        e.addAction(self.a_rename)
        e.addAction(self.a_tidy)
        e.addAction(self.a_quick_fix)
        e.addAction(self.a_problems)
        e.addAction(self.a_goto_def)
        e.addAction(self.a_back)

        v = mb.addMenu("View")
        for dock, label in ((self.explorer_dock, "Explorer"), (self.debug_dock, "Debug"), (self.gemini_dock, "Gemini"),
                            (self.output_dock, "Output"), (self.shell_dock, "Python Shell"),
                            (self.problems_dock, "Problems"), (self.practice_dock, "Practice Challenges"),
                            (self.search_dock, "Search All Files")):
            act = dock.toggleViewAction()
            act.setText(label)
            v.addAction(act)
        v.addSeparator()
        for a in (self.a_zoom_in, self.a_zoom_out, self.a_zoom_reset):
            v.addAction(a)

        r = mb.addMenu("Run")
        for a in (self.a_run, self.a_run_ext, self.a_stop):
            r.addAction(a)
        r.addAction(self.a_restart_on_save)
        r.addSeparator()
        for a in (self.a_debug, self.a_entry, self.a_continue, self.a_pause, self.a_next, self.a_step, self.a_out):
            r.addAction(a)
        r.addSeparator()
        r.addAction(self.a_bp)
        r.addAction(self.a_bp_clear)
        r.addSeparator()
        r.addAction(self.a_shell)

        p = mb.addMenu("Packages")
        p.addAction(self.a_packages)
        p.addSeparator()
        for name in ("pygame-ce", "pygame"):
            p.addAction(icon("download"), f"Install {name}", lambda _=False, n=name: self.install_package(n))
        p.addAction(icon("cube", "purple"), "Set Up ursina (3D)…", self.setup_ursina)
        p.addSeparator()
        imp = p.addMenu("Insert Import")
        for line in ("import pygame", "from ursina import *", "import math", "import random", "import os",
                     "import sys", "import time", "import json"):
            imp.addAction(line, lambda _=False, l=line: self.insert_import(l))

        g = mb.addMenu("Gemini")
        g.addAction(self.a_gemini)
        g.addAction(self.a_explain)
        g.addAction(self.a_fix)
        g.addSeparator()
        self.a_ghost = g.addAction("Suggest Code As I Type", self._toggle_ghost)
        self.a_ghost.setCheckable(True)
        self.a_ghost.setToolTip("Grey suggestions from Gemini while you type: Tab accepts, Ctrl+→ takes one word, "
                                "Esc hides")
        g.aboutToShow.connect(lambda: self.a_ghost.setChecked(self.settings.get("gemini_ghost") is not False))
        g.addAction(icon("key"), "API Key && Model…", lambda: self.show_settings(1))

        h = mb.addMenu("Help")
        h.addAction(self.a_practice)
        h.addAction(self.a_check_answer)
        h.addSeparator()
        h.addAction("Keyboard Shortcuts", self.show_shortcuts)
        if sys.platform == "win32":
            h.addAction("Create Desktop Shortcut", self.create_desktop_shortcut)
        h.addSeparator()
        h.addAction(app_icon(), f"About {config.APP_NAME}", self.show_about)

    def _build_toolbar(self):
        tb = QToolBar("Main")
        tb.setObjectName("mainToolbar")
        tb.setMovable(False)
        tb.setIconSize(QSize(18, 18))
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, tb)
        for a in (self.a_new, self.a_open, self.a_save):
            tb.addAction(a)
        tb.addSeparator()
        for a in (self.a_run, self.a_debug):
            tb.addAction(a)
            btn = tb.widgetForAction(a)
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        tb.widgetForAction(self.a_run).setObjectName("runButton")
        tb.addAction(self.a_stop)
        tb.addSeparator()
        for a in (self.a_continue, self.a_pause, self.a_next, self.a_step, self.a_out):
            tb.addAction(a)
        tb.addSeparator()
        tb.addAction(self.a_packages)
        tb.addAction(self.a_gemini)
        tb.addAction(self.a_sprite)
        tb.addAction(self.a_practice)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        tb.addWidget(spacer)
        self.py_badge = QPushButton("Python")
        self.py_badge.setProperty("flat", True)
        self.py_badge.setIcon(icon("pyfile", "yellow"))
        self.py_badge.setToolTip("Python interpreter — click to change")
        self.py_badge.clicked.connect(lambda: self.show_settings(0))
        tb.addWidget(self.py_badge)
        tb.addAction(self.a_settings)

    def _build_statusbar(self):
        sb = self.statusBar()
        sb.setSizeGripEnabled(False)
        self.status_state = QLabel("● Ready")
        self.status_state.setStyleSheet(f"color:{C['muted']};")
        self.status_diag = _ClickLabel("")
        self.status_diag.setCursor(Qt.CursorShape.PointingHandCursor)
        self.status_diag.clicked.connect(self.show_problems)
        self.status_pos = QLabel("")
        self.status_enc = QLabel("UTF-8")
        sb.addWidget(self.status_state)
        sb.addWidget(self.status_diag, 1)
        sb.addPermanentWidget(self.status_pos)
        sb.addPermanentWidget(self.status_enc)

    # ================================================================== state
    def _restore_state(self, files_to_open):
        geo = self.settings.get("window_geometry")
        st = self.settings.get("window_state")
        if geo:
            self.restoreGeometry(QByteArray.fromBase64(geo.encode()))
        if st:
            self.restoreState(QByteArray.fromBase64(st.encode()))
        folder = self.settings.get("last_folder")
        if not folder or not os.path.isdir(folder):
            docs = os.path.join(os.path.expanduser("~"), "Documents")
            folder = docs if os.path.isdir(docs) else os.path.expanduser("~")
        self.explorer.set_root(folder)
        for p in self.settings.get("open_files") or []:
            if os.path.isfile(p):
                self.open_file(p, remember=False)
        for p in files_to_open or []:
            if os.path.isdir(p):
                self.explorer.set_root(p)
            elif os.path.isfile(p):
                self.open_file(p)
        self.welcome.refresh()
        self._update_central()

    def _detect_python_version(self):
        proc = QProcess(self)

        def done(*_):
            out = bytes(proc.readAllStandardOutput()).decode(errors="replace").strip()
            self.python_version = out
            self.py_badge.setText(f"Python {out}" if out else "Python ?")
            if not out:
                self.py_badge.setToolTip("Couldn't run the Python interpreter — click to choose one")
            proc.deleteLater()

        proc.finished.connect(done)
        proc.errorOccurred.connect(lambda *_: done())
        proc.start(self.interpreter(), ["-c", "import sys; print(sys.version.split()[0])"])

    def interpreter(self):
        return config.interpreter(self.settings)

    # ================================================================== editors / tabs
    def editor_tabs(self):
        return [self.tabs.widget(i) for i in range(self.tabs.count())]

    def current_tab(self):
        return self.tabs.currentWidget()

    def current_editor(self):
        t = self.current_tab()
        return t.editor if t else None

    def _with_editor(self, fn):
        e = self.current_editor()
        if e:
            fn(e)

    def _with_tab(self, fn):
        t = self.current_tab()
        if t:
            fn(t)

    def _update_central(self):
        self.stack.setCurrentIndex(1 if self.tabs.count() else 0)
        if not self.tabs.count():
            self.welcome.refresh()
            self.status_pos.setText("")
            self.status_diag.setText("")

    def _new_tab(self, path=None):
        tab = EditorTab(self.settings, path)
        ed = tab.editor
        # completions come from the Python that will run this file (Python 3.13 for ursina files)
        ed._interpreter_getter = lambda e=ed: self.interpreter_for(e.path, e.toPlainText())[0]
        ed.document().modificationChanged.connect(lambda _m, t=tab: self._update_tab_title(t))
        ed.cursorMoved.connect(lambda l, c: self.status_pos.setText(f"Ln {l}, Col {c}"))
        ed.diagnosticsChanged.connect(lambda msg, t=tab: self._diag(t, msg))
        ed.problemsChanged.connect(lambda t=tab: self._problems_changed(t))
        ed.extra_context_actions = self._editor_context_actions()
        ed.definitionFound.connect(self._open_definition)
        ed.renameReady.connect(lambda old, new, changes, e=ed: self._confirm_rename(e, old, new, changes))
        ed.ghost_client = self.ghost_client
        self.ghost_client.ready.connect(ed._on_ghost)
        ed.aboutToJump.connect(self._remember_location)
        ed.breakpointsChanged.connect(self._breakpoints_changed)
        ed.fontSizeChanged.connect(lambda s: self.settings.set("font_size", s))
        return tab

    def _update_tab_title(self, tab):
        i = self.tabs.indexOf(tab)
        if i < 0:
            return
        ed = tab.editor
        name = ed.display_name()
        self.tabs.setTabText(i, ("● " if ed.document().isModified() else "") + name +
                             ("  (read-only)" if ed.isReadOnly() else ""))
        self.tabs.setTabToolTip(i, (ed.path or "Not saved yet") +
                                ("\nPart of Python or an installed package: read-only." if ed.isReadOnly() else ""))
        ext = os.path.splitext(name)[1].lower()
        self.tabs.setTabIcon(i, icon("pyfile" if ext in (".py", ".pyw") else "file", "accent" if ext in (".py", ".pyw") else "muted"))
        if tab is self.current_tab():
            self._update_title()

    def _update_title(self):
        ed = self.current_editor()
        if ed:
            self.setWindowTitle(f"{ed.display_name()} — {config.APP_NAME}")
        else:
            self.setWindowTitle(config.APP_NAME)

    def _tab_changed(self, idx):
        self._update_title()
        ed = self.current_editor()
        if ed:
            cur = ed.textCursor()
            self.status_pos.setText(f"Ln {cur.blockNumber() + 1}, Col {cur.positionInBlock() + 1}")
            self._diag(self.current_tab(), ed.problem_summary())
        self._problems_changed(self.current_tab())
        self._update_central()

    def _diag(self, tab, msg):
        if tab is not self.current_tab():
            return
        if msg:
            errors = any(p.severity == mistakes.ERROR for p in tab.editor.problems)
            self.status_diag.setText(f"{'●' if errors else '▲'} {msg}")
            self.status_diag.setToolTip("Click to see all problems in this file")
            self.status_diag.setStyleSheet(f"color:{C['red'] if errors else C['yellow']};")
        else:
            self.status_diag.setText("")

    def _problems_changed(self, tab):
        if tab is None:
            self.problems_panel.show_problems([], "")
        elif tab is self.current_tab():
            self.problems_panel.show_problems(tab.editor.problems, tab.editor.display_name())

    def _goto_problem(self, line, col):
        ed = self.current_editor()
        if ed:
            ed.goto_line(line, col)

    def show_problems(self):
        self.problems_dock.show()
        self.problems_dock.raise_()

    # ---------------------------------------------------------------- go to definition / back
    def _remember_location(self):
        tab = self.current_tab()
        if tab is None:
            return
        c = tab.editor.textCursor()
        self._nav_back.append((tab, c.blockNumber() + 1, c.positionInBlock()))
        del self._nav_back[:-50]
        self.a_back.setEnabled(True)

    def go_back(self):
        while self._nav_back:
            tab, line, col = self._nav_back.pop()
            if self.tabs.indexOf(tab) >= 0:
                self.tabs.setCurrentWidget(tab)
                tab.editor.goto_line(line, col)
                break
        self.a_back.setEnabled(bool(self._nav_back))

    def _open_definition(self, info):
        path = info["path"]
        library = info.get("library")
        already = self.find_tab(path)
        tab = self.open_file(path, remember=not library)
        if not tab:
            return
        tab.editor.goto_line(info["line"], info["col"])
        tab.editor._flash_line(info["line"])
        if library and not already:
            tab.editor.setReadOnly(True)
            tab.editor.read_only_reason = "library"
            self._update_tab_title(tab)
            self._save_open_files()
            self.statusBar().showMessage(f"{os.path.basename(path)} is part of Python or an installed package — "
                                         f"opened read-only so it can't be changed by accident.  Alt+← goes back.", 8000)

    # ---------------------------------------------------------------- practice challenges
    def _current_code(self):
        ed = self.current_editor()
        return (ed.path, ed.toPlainText()) if ed else (None, None)

    def challenges_folder(self):
        from PySide6.QtCore import QStandardPaths
        docs = (QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
                or os.path.expanduser("~"))
        return os.path.join(docs, challenges_mod.FOLDER_NAME)

    def show_practice(self):
        self.practice_dock.show()
        self.practice_dock.raise_()

    def open_challenge(self, cid):
        ch = challenges_mod.BY_ID[cid]
        folder = self.challenges_folder()
        path = os.path.join(folder, challenges_mod.file_name(ch))
        try:
            os.makedirs(folder, exist_ok=True)
            if not os.path.exists(path):
                with open(path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(challenges_mod.starter_text(ch))
        except OSError as e:
            QMessageBox.warning(self, "Practice", f"Couldn't create the challenge file:\n{e}")
            return
        tab = self.open_file(path)
        if tab:
            cur = tab.editor.textCursor()
            cur.movePosition(cur.MoveOperation.End)
            tab.editor.setTextCursor(cur)
            tab.editor.setFocus()

    def _ask_gemini_text(self, prompt):
        self.gemini_dock.show()
        self.gemini_dock.raise_()
        if not (self.settings.get("gemini_api_key") or "").strip():
            self.assistant.refresh_key_state()
            return
        self.assistant.send(prompt)

    # ---------------------------------------------------------------- search all files / rename
    def _search_root(self):
        root = self.explorer.root
        if root and os.path.isdir(root):
            return root
        ed = self.current_editor()
        return os.path.dirname(ed.path) if ed and ed.path else None

    def _open_texts(self):
        return {os.path.normcase(os.path.abspath(t.editor.path)): t.editor.toPlainText()
                for t in self.editor_tabs() if t.editor.path}

    def show_search(self):
        self.search_dock.show()
        self.search_dock.raise_()
        ed = self.current_editor()
        sel = ed.textCursor().selectedText() if ed else ""
        self.search_panel.focus(sel if sel and "\u2029" not in sel and len(sel) < 200 else None)

    def _open_search_hit(self, path, line, col, length):
        tab = self.open_file(path)
        if not tab:
            return
        ed = tab.editor
        block = ed.document().findBlockByNumber(line - 1)
        if block.isValid():
            c = ed.textCursor()
            c.setPosition(block.position() + min(col, block.length() - 1))
            c.setPosition(block.position() + min(col + length, block.length() - 1), c.MoveMode.KeepAnchor)
            ed.setTextCursor(c)
            ed.centerCursor()

    def _apply_file_changes(self, changes, reason="replace"):
        """Write new text into files: open tabs change in the editor (Ctrl+Z undoes it), others are saved."""
        done, failed = 0, []
        for path, new in changes.items():
            tab = self.find_tab(path) if path else None
            if tab is None and not path:
                tab = self.current_tab()
            if tab is not None:
                if tab.editor.set_text_minimal(new):
                    done += 1
                continue
            try:
                with open(path, "rb") as f:
                    raw = f.read()
                old = raw.decode("utf-8")
                history.snapshot(path, old.replace("\r\n", "\n"), f"before {reason}")
                nl = "\r\n" if b"\r\n" in raw else "\n"
                with open(path, "w", encoding="utf-8", newline=nl) as f:
                    f.write(new.replace("\r\n", "\n"))
                done += 1
            except (OSError, UnicodeDecodeError) as e:
                failed.append(f"{os.path.basename(path)}: {e}")
        if failed:
            QMessageBox.warning(self, "Some files weren't changed", "\n".join(failed))
        return done

    def _rename_key(self):
        """F2: in the Explorer it renames the selected file (as usual); in code it renames a name everywhere."""
        path = self.explorer.selected_path()
        if self.explorer.tree.hasFocus() and path:
            self.explorer.rename(path)
        else:
            self._with_editor(lambda e: e.rename_symbol())

    def _confirm_rename(self, ed, old, new, changes):
        import difflib
        root = self._search_root()
        keep, skipped = {}, []
        for path, text in changes.items():
            norm = os.path.normcase(os.path.abspath(path)) if path else ""
            if path and code_intel.is_library_path(norm, ed._interp()):
                skipped.append(os.path.basename(path))
                continue
            keep[path] = text
        if not keep:
            QMessageBox.information(self, "Rename", f"{old} can't be renamed here.")
            return
        open_texts = self._open_texts()
        rows = []
        places = 0
        for path, text in keep.items():
            key = os.path.normcase(os.path.abspath(path)) if path else None
            before = open_texts.get(key) if key else ed.toPlainText()
            if before is None:
                try:
                    with open(path, encoding="utf-8") as f:
                        before = f.read()
                except OSError:
                    before = ""
            n = sum(max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2 in difflib.SequenceMatcher(
                None, before.split("\n"), text.split("\n"), autojunk=False).get_opcodes() if op != "equal")
            places += n
            name = os.path.relpath(path, root) if path and root and os.path.normcase(path).startswith(
                os.path.normcase(root)) else (os.path.basename(path) if path else ed.display_name())
            rows.append(f"  • {name}  ({n} line{'s' if n != 1 else ''})")
        files = len(keep)
        msg = (f"Rename “{old}” to “{new}” in {files} file{'s' if files != 1 else ''}?\n\n" + "\n".join(rows[:15])
               + ("\n  …" if len(rows) > 15 else "")
               + ("\n\nOpen tabs can be undone with Ctrl+Z; other files are saved straight away (File History "
                  "keeps the old version)." if any(p and not self.find_tab(p) for p in keep) else ""))
        if QMessageBox.question(self, "Rename everywhere", msg) != QMessageBox.StandardButton.Yes:
            return
        n = self._apply_file_changes(keep, "rename")
        self.statusBar().showMessage(f"Renamed {old} → {new} in {n} file{'s' if n != 1 else ''}", 6000)

    def _apply_code_font(self, old_family):
        """Switch every code-font widget (editors, console, debugger…) to the newly chosen code font."""
        from .theme import mono_font
        for t in self.editor_tabs():
            t.editor.set_font_size(t.editor.font().pointSize(), emit=False)
        for w in self.findChildren(QWidget):
            f = w.font()
            if f.family() == old_family:
                w.setFont(mono_font(f.pointSize() if f.pointSize() > 0 else 10))

    def _offer_restart(self, theme_name):
        box = QMessageBox(self)
        box.setWindowTitle("New theme")
        box.setText(f"Restart Python Supra now to switch to {theme_name}?")
        box.setInformativeText("Your open files come back after the restart. Unsaved changes are asked about first.")
        now = box.addButton("Restart now", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Later", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is now:
            self.restart_app()

    def restart_app(self):
        """Close (asking about unsaved work) and start Python Supra again."""
        if not self.close():
            return False
        if getattr(sys, "frozen", False):
            program, args = sys.executable, [a for a in sys.argv[1:] if os.path.exists(a)]
        else:
            main_py = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py")
            program = sys.executable
            args = [main_py] + [a for a in sys.argv[1:] if os.path.exists(a)]   # reopen files/folders it was given
        args = [a for a in args if a != "--restarted"] + ["--restarted"]
        QProcess.startDetached(program, args, os.getcwd())
        QApplication.quit()
        return True

    def tidy_current(self):
        ed = self.current_editor()
        if not ed:
            return
        changed, msg = ed.tidy_code()
        self.statusBar().showMessage(msg, 6000)
        if not changed and not msg.startswith("Your code is already"):
            QToolTip.showText(ed.mapToGlobal(ed.cursorRect().bottomLeft()), msg, ed)

    def _toggle_ghost(self):
        on = self.a_ghost.isChecked()
        self.settings.set("gemini_ghost", on)
        if not on:
            for t in self.editor_tabs():
                t.editor.clear_ghost()
        elif not self.settings.get("gemini_api_key"):
            self.statusBar().showMessage("Add your Gemini API key first (Gemini → API Key & Model…)", 5000)
        else:
            self.statusBar().showMessage("Gemini will suggest code when you pause typing: Tab accepts, Esc hides",
                                         5000)

    def _editor_context_actions(self):
        return [a for a in (getattr(self, n, None) for n in ("a_goto_def", "a_rename", "a_tidy", "a_back")) if a]

    def find_tab(self, path):
        if not path:
            return None
        n = os.path.normcase(os.path.abspath(path))
        for t in self.editor_tabs():
            if t.editor.path and os.path.normcase(t.editor.path) == n:
                return t
        return None

    def open_file(self, path, line=None, remember=True):
        if not path:
            return None
        path = os.path.abspath(path)
        tab = self.find_tab(path)
        if tab is None:
            if not os.path.isfile(path):
                QMessageBox.warning(self, "Open", f"File not found:\n{path}")
                return None
            if os.path.getsize(path) > 8_000_000:
                QMessageBox.warning(self, "Open", "That file is too large to open in the editor.")
                return None
            tab = self._new_tab(path)
            try:
                tab.editor.load_file(path)
            except OSError as e:
                QMessageBox.warning(self, "Open", str(e))
                return None
            tab.editor._saved_mtime = os.path.getmtime(path)
            history.snapshot(path, tab.editor.toPlainText(), "opened")
            self.tabs.addTab(tab, tab.editor.display_name())
            self._update_tab_title(tab)
            self.watcher.addPath(path)
            if remember:
                self.settings.add_recent(path)
        self.tabs.setCurrentWidget(tab)
        self._update_central()
        if line:
            tab.editor.goto_line(int(line))
        else:
            tab.editor.setFocus()
        self._save_open_files()
        return tab

    def open_file_dialog(self):
        start = self.explorer.root or os.path.expanduser("~")
        paths, _ = QFileDialog.getOpenFileNames(self, "Open file", start,
                                                "Python files (*.py *.pyw);;Text files (*.txt *.md *.json *.toml *.cfg *.ini);;All files (*)")
        for p in paths:
            self.open_file(p)

    def new_file(self, text=""):
        self._untitled += 1
        tab = self._new_tab()
        tab.editor.untitled_name = f"untitled-{self._untitled}.py"
        if text:
            tab.editor.setPlainText(text if isinstance(text, str) else "")
            tab.editor.document().setModified(True)
        self.tabs.addTab(tab, tab.editor.display_name())
        self._update_tab_title(tab)
        self.tabs.setCurrentWidget(tab)
        self._update_central()
        tab.editor.setFocus()
        return tab

    def new_from_template(self, name):
        filename, text = TEMPLATES[name]
        folder = self.explorer.root
        if folder:
            base, ext = os.path.splitext(filename)
            candidate = os.path.join(folder, filename)
            n = 2
            while os.path.exists(candidate):
                candidate = os.path.join(folder, f"{base}{n}{ext}")
                n += 1
            path, _ = QFileDialog.getSaveFileName(self, f"Create {name}", candidate, "Python files (*.py)")
            if not path:
                return
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            self.open_file(path)
        else:
            tab = self.new_file(text)
            tab.editor.untitled_name = filename
        if URSINA_RE.search(text):
            self._offer_ursina_setup()

    def save(self, tab=None):
        tab = tab or self.current_tab()
        if not tab:
            return False
        if not tab.editor.path:
            return self.save_as(tab)
        if self.settings.get("tidy_on_save") and tab.editor.is_python() and not tab.editor.isReadOnly():
            tab.editor.tidy_code()          # quietly skipped if the code has an error
        try:
            tab.editor.save_file()
            tab.editor._saved_mtime = os.path.getmtime(tab.editor.path)
        except OSError as e:
            QMessageBox.critical(self, "Save", f"Couldn't save:\n{e}")
            return False
        self._update_tab_title(tab)
        self.statusBar().showMessage(f"Saved {tab.editor.display_name()}", 2500)
        self._after_save(tab)
        return True

    def save_as(self, tab=None):
        tab = tab or self.current_tab()
        if not tab:
            return False
        ed = tab.editor
        start = ed.path or os.path.join(self.explorer.root or os.path.expanduser("~"), ed.display_name())
        path, _ = QFileDialog.getSaveFileName(self, "Save as", start, "Python files (*.py *.pyw);;All files (*)")
        if not path:
            return False
        old = ed.path
        try:
            ed.save_file(path)
            ed._saved_mtime = os.path.getmtime(path)
        except OSError as e:
            QMessageBox.critical(self, "Save", f"Couldn't save:\n{e}")
            return False
        if old and old in self.watcher.files():
            self.watcher.removePath(old)
        self.watcher.addPath(ed.path)
        self.settings.add_recent(ed.path)
        ed.run_syntax_check()
        self._update_tab_title(tab)
        self._save_open_files()
        self._after_save(tab)
        return True

    def save_all(self):
        ok = True
        for t in self.editor_tabs():
            if t.editor.document().isModified() or not t.editor.path:
                if t.editor.path or t.editor.toPlainText().strip():
                    ok = self.save(t) and ok
        return ok

    def _confirm_close(self, tab):
        ed = tab.editor
        if not ed.document().isModified():
            return True
        self.tabs.setCurrentWidget(tab)
        r = QMessageBox.question(self, "Unsaved changes", f"Save changes to {ed.display_name()}?",
                                 QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard |
                                 QMessageBox.StandardButton.Cancel)
        if r == QMessageBox.StandardButton.Save:
            return self.save(tab)
        return r == QMessageBox.StandardButton.Discard

    def close_tab(self, index):
        if index < 0:
            return
        tab = self.tabs.widget(index)
        if not self._confirm_close(tab):
            return
        if tab.editor.path and tab.editor.path in self.watcher.files():
            self.watcher.removePath(tab.editor.path)
        self.tabs.removeTab(index)
        tab.deleteLater()
        self._breakpoints_changed()
        self._save_open_files()
        self._update_central()

    def _save_open_files(self):
        self.settings.set("open_files", [t.editor.path for t in self.editor_tabs()
                                         if t.editor.path and not t.editor.isReadOnly()])

    def _fill_recent(self):
        self.recent_menu.clear()
        for p in self.settings.get("recent_files"):
            if os.path.exists(p):
                self.recent_menu.addAction(p, lambda _=False, x=p: self.open_file(x))
        if self.recent_menu.isEmpty():
            a = self.recent_menu.addAction("(none)")
            a.setEnabled(False)

    def _file_renamed(self, old, new):
        t = self.find_tab(old)
        if t:
            if old in self.watcher.files():
                self.watcher.removePath(old)
            t.editor.path = os.path.abspath(new)
            self.watcher.addPath(t.editor.path)
            self._update_tab_title(t)

    def _file_changed_on_disk(self, path):
        t = self.find_tab(path)
        if not t:
            return
        if not os.path.exists(path):
            QTimer.singleShot(300, lambda: os.path.exists(path) and self._file_changed_on_disk(path))
            return
        if path not in self.watcher.files():
            self.watcher.addPath(path)
        mtime = os.path.getmtime(path)
        if abs(mtime - getattr(t.editor, "_saved_mtime", 0)) < 0.001:
            return
        ed = t.editor
        if ed.document().isModified():
            r = QMessageBox.question(self, "File changed on disk",
                                     f"{ed.display_name()} was changed by another program.\nReload it and lose your edits?")
            if r != QMessageBox.StandardButton.Yes:
                ed._saved_mtime = mtime
                return
        cur = ed.textCursor().position()
        ed.load_file(path)
        ed._saved_mtime = mtime
        history.snapshot(path, ed.toPlainText(), "reload")
        c = ed.textCursor()
        c.setPosition(min(cur, len(ed.toPlainText())))
        ed.setTextCursor(c)
        self.statusBar().showMessage(f"Reloaded {ed.display_name()} (changed on disk)", 3000)

    def export_exe(self):
        from .exporter import ExportDialog
        tab = self.current_tab()
        if not tab or not tab.editor.is_python():
            QMessageBox.information(self, "Export as .exe", "Open the Python file of your game first.")
            return
        ed = tab.editor
        if not ed.path and not self.save_as(tab):
            return
        if ed.document().isModified():
            self.save(tab)
        python = self.interpreter_for(ed.path, ed.toPlainText())[0]
        dlg = ExportDialog(ed.path, ed.toPlainText(), python, self)
        dlg.built.connect(lambda exe: self.explorer.refresh())
        dlg.exec()

    def show_history(self):
        tab = self.current_tab()
        if not tab:
            return
        ed = tab.editor
        if not ed.path:
            QMessageBox.information(self, "File history", "Save this file first — history is kept for saved files.")
            return
        dlg = history.HistoryDialog(ed.path, ed.toPlainText(), self)

        def do_restore(text, ed=ed):
            history.snapshot(ed.path, ed.toPlainText(), "restore")
            replace_text(ed, text)
            self.statusBar().showMessage("Restored an earlier version — Ctrl+Z undoes it, Ctrl+S keeps it", 5000)

        dlg.restore.connect(do_restore)
        dlg.exec()

    def goto_line(self):
        ed = self.current_editor()
        if not ed:
            return
        line, ok = QInputDialog.getInt(self, "Go to line", f"Line (1–{ed.blockCount()}):",
                                       ed.textCursor().blockNumber() + 1, 1, ed.blockCount())
        if ok:
            ed.goto_line(line)

    def _zoom(self, delta):
        size = int(self.settings.get("font_size") or 11)
        size = 11 if delta == 0 else size + delta
        for t in self.editor_tabs():
            t.editor.set_font_size(size, emit=False)
        self.settings.set("font_size", max(7, min(40, size)))

    def insert_code(self, code):
        ed = self.current_editor()
        if not ed:
            self.new_file(code)
            return
        ed.textCursor().insertText(code)
        ed.setFocus()

    def insert_asset_code(self, path, seconds=None, code=None):
        """Insert the line that loads an image/sound at the cursor (pygame, ursina or a plain path)."""
        from .asset_preview import load_code
        ed = self.current_editor()
        if not ed:
            self.statusBar().showMessage("Open the Python file you want to use it in first", 4000)
            return False
        base = os.path.dirname(ed.path) if ed.path else (self.explorer.root or "")
        if code is None:
            code = load_code(path, ed.toPlainText(), base, seconds)
        cur = ed.textCursor()
        line_text = cur.block().text()
        indent = line_text[:len(line_text) - len(line_text.lstrip())]
        code = code.replace("\n", "\n" + indent)    # keep every line of it at the same indent
        if line_text.strip() and cur.positionInBlock() == len(line_text):
            code = "\n" + indent + code          # at the end of a line: put it on a new line
        cur.insertText(code)
        ed.setTextCursor(cur)
        ed.setFocus()
        self.statusBar().showMessage(f"Inserted code for {os.path.basename(path)}", 3000)
        return True

    # ---------------------------------------------------------------- pixel sprite editor
    def open_sprite_editor(self, path=None, folder=None):
        import shiboken6
        self._sprite_windows = [w for w in getattr(self, "_sprite_windows", []) if shiboken6.isValid(w)]
        if path:
            key = os.path.normcase(os.path.abspath(path))
            for w in self._sprite_windows:
                if w.path and os.path.normcase(w.path) == key:
                    w.showNormal()
                    w.raise_()
                    w.activateWindow()
                    return w
        if folder is None:
            ed = self.current_editor()
            base = self.explorer.root or (os.path.dirname(ed.path) if ed and ed.path else "")
            folder = os.path.join(base, "assets") if base else os.path.expanduser("~")
        w = SpriteEditor(self, folder=folder)
        if path and not w.load(path):
            w.deleteLater()
            return None
        w.saved.connect(self._sprite_saved)
        w.insertRequested.connect(self.insert_sprite_code)
        self._sprite_windows.append(w)
        w.show()
        w.raise_()
        w.activateWindow()
        return w

    def _sprite_saved(self, path):
        prev = self.explorer.preview
        if prev.path and os.path.normcase(os.path.abspath(prev.path)) == os.path.normcase(path):
            prev.show_file(path)

    def insert_sprite_code(self, path, frames, w, h):
        ed = self.current_editor()
        if not ed:
            QMessageBox.information(self.sender() or self, "Insert code",
                                    "Open the Python file you want to use the sprite in first, then press Insert Code "
                                    "again.")
            return
        base = os.path.dirname(ed.path) if ed.path else (self.explorer.root or "")
        if self.insert_asset_code(path, code=sprite_code(path, ed.toPlainText(), base, frames, w, h)):
            self.raise_()
            self.activateWindow()

    def insert_import(self, line):
        ed = self.current_editor()
        if not ed:
            ed = self.new_file().editor
        text = ed.toPlainText()
        lines = text.split("\n")
        if any(l.strip() == line for l in lines):
            self.statusBar().showMessage(f"'{line}' is already in this file", 2500)
            return
        idx = 0
        # skip a module docstring
        if lines and lines[0].lstrip().startswith(('"""', "'''")):
            q = lines[0].lstrip()[:3]
            if lines[0].count(q) >= 2 and len(lines[0].strip()) > 3:
                idx = 1
            else:
                for i in range(1, len(lines)):
                    if q in lines[i]:
                        idx = i + 1
                        break
        insert_at = idx
        for i in range(idx, min(len(lines), idx + 60)):
            s = lines[i].strip()
            if s.startswith(("import ", "from ")):
                insert_at = i + 1
            elif s and not s.startswith("#") and insert_at > idx:
                break
        block = ed.document().findBlockByNumber(insert_at)
        from PySide6.QtGui import QTextCursor
        cur = QTextCursor(ed.document())
        if block.isValid():
            cur.setPosition(block.position())
            cur.insertText(line + "\n")
        else:
            cur.movePosition(QTextCursor.MoveOperation.End)
            cur.insertText(("\n" if text and not text.endswith("\n") else "") + line + "\n")
        self.statusBar().showMessage(f"Added: {line}", 2500)

    # ================================================================== breakpoints
    def all_breakpoints(self):
        out = {}
        for t in self.editor_tabs():
            ed = t.editor
            if ed.path and ed.breakpoints:
                out[ed.path] = {str(k): v for k, v in ed.breakpoints.items()}
        return out

    def _breakpoints_changed(self):
        entries = []
        for t in self.editor_tabs():
            ed = t.editor
            for line in sorted(ed.breakpoints):
                entries.append((ed.path or ed.display_name(), line, ed.breakpoints[line]))
        self.debug_panel.set_breakpoint_list(entries)
        if self.session.active:
            self.session.send({"cmd": "breakpoints", "breakpoints": self.all_breakpoints()})

    def clear_all_breakpoints(self):
        for t in self.editor_tabs():
            t.editor.breakpoints.clear()
            t.editor.gutter.update()
        self._breakpoints_changed()

    # ================================================================== running
    def _prepare_run(self):
        tab = self.current_tab()
        if not tab:
            QMessageBox.information(self, "Run", "Open or create a Python file first.")
            return None
        ed = tab.editor
        if not ed.path:
            if not self.save_as(tab):
                return None
        self._preparing_run = True   # saving here must not trigger restart-on-save
        try:
            if self.settings.get("save_before_run"):
                for t in self.editor_tabs():
                    if t.editor.path and t.editor.document().isModified():
                        self.save(t)
            elif ed.document().isModified():
                self.save(tab)
        finally:
            self._preparing_run = False
        for t in self.editor_tabs():
            t.editor.set_runtime_error(None, None)
        self.info_bar.hide()
        self.status_diag.setText("")
        return ed.path

    def _start_console(self, label):
        if self.output.runner.is_running():
            self.output.runner.finished.disconnect(self._process_finished)
            self.output.runner.kill()
            self.output.runner.finished.connect(self._process_finished)
        if self.session.active:
            self.session.end()
        if self.settings.get("clear_console_on_run"):
            self.output.view.clear_console()
        else:
            self.output.view.err_text = []
        self.output_dock.show()
        self.output_dock.raise_()
        self.output.view.append(label + "\n", "info")
        self.run_started = time.time()

    def run_current(self):
        path = self._prepare_run()
        if path:
            self._launch_run(path)

    def _launch_run(self, path, note=None):
        py, why = self.interpreter_for(path)
        self._start_console(f"▶ {os.path.basename(path)}   ({py}){why}")
        if note:
            self.output.view.append(note + "\n", "sys")
        self.run_mode = "run"
        self.run_path = path
        self.output.runner.start(py, ["-u", path], cwd=os.path.dirname(path))
        self._set_running_ui("Running " + os.path.basename(path))
        self.output.input.setFocus()

    def interpreter_for(self, path, text=None):
        """-> (python to use, note). ursina games use the Python that was set up for ursina."""
        upy, ver = ursina_python(self.settings)
        if upy and os.path.normcase(upy) != os.path.normcase(self.interpreter()):
            if text is None:
                t = self.find_tab(path) if path else None
                if t is not None:
                    text = t.editor.toPlainText()
                else:
                    try:
                        with open(path, encoding="utf-8", errors="replace") as f:
                            text = f.read(200_000)
                    except (OSError, TypeError):
                        text = ""
            if URSINA_RE.search(text or ""):
                return upy, f"   · using Python {ver} for ursina".rstrip()
        return self.interpreter(), ""

    def _after_save(self, tab):
        ed = tab.editor
        history.snapshot(ed.path, ed.toPlainText(), "saved")
        if (self.settings.get("restart_on_save") and not self._preparing_run and self.run_mode == "run"
                and self.output.runner.is_running() and self.run_path and ed.path
                and self._in_folder(ed.path, os.path.dirname(self.run_path))):
            self._restart_saved = ed.display_name()
            self._restart_timer.start()

    @staticmethod
    def _in_folder(path, folder):
        try:
            p, f = os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.abspath(folder))
            return os.path.commonpath([p, f]) == f
        except ValueError:
            return False

    def _restart_after_save(self):
        if self.run_mode != "run" or not self.output.runner.is_running() or not self.run_path:
            return
        if not os.path.isfile(self.run_path):
            return
        for t in self.editor_tabs():
            t.editor.set_runtime_error(None, None)
        self._launch_run(self.run_path, f"↻ Restarted because you saved {getattr(self, '_restart_saved', 'a file')}")

    def debug_current(self, stop_on_entry=False, path=None):
        path = path or self._prepare_run()
        if not path:
            return
        self._start_console(f"🐞 Debugging {os.path.basename(path)}")
        self.run_mode = "debug"
        self.debug_target = path
        port = self.session.begin(self.all_breakpoints(), list(self.debug_panel.watches), stop_on_entry)
        self.run_path = path
        self.output.runner.start(self.interpreter_for(path)[0], self.session.runner_args(port, path),
                                 cwd=os.path.dirname(path))
        self.debug_panel.set_state("running")
        self.debug_dock.show()
        self.debug_dock.raise_()
        if not self.all_breakpoints() and not stop_on_entry:
            self.output.view.append("Tip: no breakpoints set — click left of a line number (or press F9) to add one,"
                                    " or use ⏸ Pause.\n", "sys")
        self._set_running_ui("Debugging " + os.path.basename(path))
        self.output.input.setFocus()

    def run_external(self):
        path = self._prepare_run()
        if not path:
            return
        py = self.interpreter_for(path)[0]
        try:
            if sys.platform == "win32":
                subprocess.Popen(["cmd.exe", "/k", py, path], cwd=os.path.dirname(path),
                                 creationflags=subprocess.CREATE_NEW_CONSOLE)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-a", "Terminal", path])
            else:
                subprocess.Popen(["x-terminal-emulator", "-e", py, path], cwd=os.path.dirname(path))
        except OSError as e:
            QMessageBox.warning(self, "Run in terminal", str(e))

    def stop(self):
        if self.output.runner.is_running():
            self.output.view.append("\n■ Stopped by user\n", "warn")
            self.output.runner.kill()
        self.session.end()

    def _set_running_ui(self, text):
        self.output.set_running(True, text + "…")
        self.status_state.setText(f"● {text}")
        self.status_state.setStyleSheet(f"color:{C['green']};")
        self._update_run_actions()

    def _process_finished(self, code):
        elapsed = time.time() - self.run_started
        ok = code == 0
        self.output.view.append(f"\n{'✔' if ok else '✖'} Process finished with exit code {code}  ({elapsed:.1f}s)\n",
                                "ok" if ok else "fail")
        self.output.set_running(False, "Output")
        self.status_state.setText("● Ready" if ok else f"● Exited with code {code}")
        self.status_state.setStyleSheet(f"color:{C['muted'] if ok else C['red']};")
        if self.run_mode == "debug":
            self.session.end()
            self.debug_panel.set_state("idle")
            self.debug_panel.status.setText("Debug session ended.")
            self.debug_panel.clear_paused()
            self._clear_debug_lines()
        self.run_mode = None
        if not ok:
            self._mark_runtime_error()
        self._update_run_actions()

    def _mark_runtime_error(self):
        tb = self.output.view.last_traceback()
        if not tb:
            return
        lines = [l for l in tb.splitlines() if l.strip()]
        message = lines[-1].strip() if lines else ""
        target = None
        for path, line in reversed(TB_FILE.findall(tb)):
            low = path.lower()
            if "site-packages" in low or low.startswith("<") or "\\lib\\" in low and "python" in low:
                continue
            if os.path.exists(path):
                target = (path, int(line))
                break
        if target:
            t = self.find_tab(target[0])
            if t:
                t.editor.set_runtime_error(target[1], message)
            self.status_diag.setText(f"✖ {message}  ({os.path.basename(target[0])}, line {target[1]})")
            self.status_diag.setStyleSheet(f"color:{C['red']};")

    def _update_run_actions(self):
        running = self.output.runner.is_running()
        debugging = self.session.active
        paused = debugging and self.session.is_paused
        self.a_stop.setEnabled(running)
        for a in (self.a_continue, self.a_next, self.a_step, self.a_out):
            a.setEnabled(paused)
        self.a_pause.setEnabled(debugging and not paused)

    # ---------------- shell
    def _shell_visible(self, visible):
        if visible and not self.shell.runner.is_running():
            self.restart_shell()

    def show_shell(self):
        self.shell_dock.show()
        self.shell_dock.raise_()
        self.shell.input.setFocus()

    def restart_shell(self):
        self.shell.runner.kill()
        self.shell.view.clear_console()
        cwd = self.explorer.root or os.path.expanduser("~")
        self.shell.runner.start(self.interpreter(), ["-i", "-q", "-u"], cwd=cwd,
                                env_extra={"PYTHON_BASIC_REPL": "1"})
        self.shell.set_running(True, f"Python shell  ·  {cwd}")
        self.shell.view.append(f"Python {self.python_version}  —  interactive shell\n", "sys")

    # ================================================================== debugger glue
    def _debug_action(self, action):
        if action == "start":
            self.debug_current()
        elif action == "stop":
            self.stop()
        elif action == "restart":
            target = self.debug_target
            self.stop()
            QTimer.singleShot(150, lambda: self.debug_current(path=target) if target else self.debug_current())
        elif action == "pause":
            self.session.command("pause")
        elif action in ("continue", "next", "step", "out"):
            if self.session.active and self.session.is_paused:
                self.session.command(action)
                self._clear_debug_lines()
                self.debug_panel.set_state("running")
        self._update_run_actions()

    def _clear_debug_lines(self):
        for t in self.editor_tabs():
            if t.editor.debug_line:
                t.editor.set_debug_line(None)

    def _dbg_paused(self, msg):
        self._clear_debug_lines()
        path, line = msg.get("file"), msg.get("line")
        tab = self.open_file(path) if path and os.path.isfile(path) else None
        if tab:
            tab.editor.set_debug_line(line)
            if msg.get("reason") == "exception":
                tab.editor.set_runtime_error(line, msg.get("exception", ""))
        self.debug_panel.show_paused(msg)
        self.debug_dock.show()
        self.debug_dock.raise_()
        self.status_state.setText(f"● Paused at {os.path.basename(path or '')}:{line}")
        self.status_state.setStyleSheet(f"color:{C['yellow']};")
        self._update_run_actions()
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()
        QApplication.alert(self)

    def _dbg_resumed(self):
        self._clear_debug_lines()
        self.debug_panel.set_state("running")
        self.status_state.setText("● Debugging…")
        self.status_state.setStyleSheet(f"color:{C['green']};")
        self._update_run_actions()

    def _watches_changed(self, watches):
        if self.session.active:
            self.session.send({"cmd": "watches", "watches": watches})
            if self.session.is_paused:
                self.session.command("refresh")

    def _evaluate(self, expr):
        self.output.view.append(f"» {expr}\n", "prompt")
        self.session.command("eval", expr=expr)

    def _dbg_eval_result(self, msg):
        if "error" in msg:
            self.output.view.append(f"  {msg['error']}\n", "err")
        else:
            self.output.view.append(f"  {msg.get('value')}\n", "out")
        self.output_dock.raise_()

    # ================================================================== packages / missing modules
    def show_packages(self):
        if self.package_dialog is None:
            self.package_dialog = PackageManager(self.interpreter, self, ursina_info=lambda: ursina_python(self.settings),
                                                 ursina_setup=self.setup_ursina)
            self.package_dialog.insertImport.connect(self.insert_import)
        self.package_dialog.show()
        self.package_dialog.raise_()
        self.package_dialog.activateWindow()
        return self.package_dialog

    def install_package(self, name):
        if name == "ursina":
            self.setup_ursina()
            return
        dlg = self.show_packages()
        dlg.install(name)

    def setup_ursina(self):
        """Install ursina where it can run (a Python 3.13 next to a too-new Python, if needed)."""
        dlg = UrsinaSetupDialog(self.settings, self.interpreter(), self)
        dlg.ready.connect(self._ursina_ready)
        dlg.exec()

    def _ursina_ready(self, python, version):
        self.info_bar.hide()
        self.statusBar().showMessage(f"ursina is ready (Python {version}) — files that import ursina use it", 8000)
        if self.package_dialog is not None and self.package_dialog.isVisible():
            self.package_dialog.refresh()

    def _offer_ursina_setup(self):
        """Show the info bar with a "Set up ursina" button if ursina can't run yet."""
        if ursina_python(self.settings)[0]:
            return
        self._clear_info_buttons()
        self.info_label.setText("🧊  This file uses <b>ursina</b>, which isn't set up yet.")
        b = QPushButton("Set up ursina")
        b.setProperty("accent", True)
        b.clicked.connect(lambda: (self.info_bar.hide(), self.setup_ursina()))
        self.info_buttons.addWidget(b)
        self.info_bar.show()

    def _clear_info_buttons(self):
        for i in reversed(range(self.info_buttons.count())):
            w = self.info_buttons.itemAt(i).widget()
            if w:
                w.deleteLater()

    def _missing_module(self, module):
        for i in reversed(range(self.info_buttons.count())):
            w = self.info_buttons.itemAt(i).widget()
            if w:
                w.deleteLater()
        if module in ("ursina", "panda3d"):
            self.info_label.setText(f"🧊  <b>{module}</b> isn't installed for this Python.")
            b = QPushButton("Set up ursina")
            b.setProperty("accent", True)
            b.clicked.connect(lambda: (self.info_bar.hide(), self.setup_ursina()))
            self.info_buttons.addWidget(b)
            self.info_bar.show()
            return
        if module == "pygame":
            options = ["pygame-ce", "pygame"]
        else:
            options = [MODULE_TO_PIP.get(module, module)]
        self.info_label.setText(f"📦  The module <b>{module}</b> isn't installed for this Python.")
        for opt in options:
            b = QPushButton(f"Install {opt}")
            b.setProperty("accent", opt == options[0])
            b.clicked.connect(lambda _=False, o=opt: (self.install_package(o), self.info_bar.hide()))
            self.info_buttons.addWidget(b)
        self.info_bar.show()

    # ================================================================== Gemini
    def _gemini_context(self):
        ed = self.current_editor()
        ctx = {"error": self.output.view.last_traceback() if self.output.view.err_text else ""}
        if ed:
            ctx["name"] = ed.display_name()
            ctx["code"] = ed.toPlainText()
            sel = ed.textCursor().selectedText().replace(" ", "\n")
            ctx["selection"] = sel if sel.strip() else ""
        return ctx

    def toggle_gemini(self):
        if self.gemini_dock.isVisible():
            self.gemini_dock.hide()
        else:
            self.gemini_dock.show()
            self.gemini_dock.raise_()
            self.assistant.input.setFocus()

    def _gemini_quick(self, kind):
        self.gemini_dock.show()
        self.gemini_dock.raise_()
        if not (self.settings.get("gemini_api_key") or "").strip():
            self.assistant.refresh_key_state()
            return
        self.assistant.quick(kind)

    # ================================================================== dialogs
    def show_settings(self, tab=0):
        from . import theme as theme_mod
        old_font = theme_mod.mono_font(10).family()
        dlg = SettingsDialog(self.settings, self, start_tab=tab if isinstance(tab, int) else 0)
        if dlg.exec():
            theme_mod.set_editor_family(self.settings.get("editor_font") or "")
            if theme_mod.mono_font(10).family() != old_font:
                self._apply_code_font(old_font)
            self.a_restart_on_save.setChecked(bool(self.settings.get("restart_on_save")))
            for t in self.editor_tabs():
                ed = t.editor
                ed.tab_size = int(self.settings.get("tab_size"))
                ed.set_font_size(int(self.settings.get("font_size")), emit=False)
                from PySide6.QtWidgets import QPlainTextEdit
                ed.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth if self.settings.get("word_wrap")
                                   else QPlainTextEdit.LineWrapMode.NoWrap)
            self.assistant.refresh_key_state()
            for t in self.editor_tabs():
                t.editor.run_syntax_check()
            self._detect_python_version()
            new_theme = self.settings.get("theme") or theme_mod.DEFAULT_THEME
            if new_theme != theme_mod.CURRENT_THEME:
                QTimer.singleShot(0, lambda n=new_theme: self._offer_restart(n))
            if self.package_dialog:
                self.package_dialog.installed = {}

    def show_shortcuts(self):
        rows = [("F5", "Run"), ("Ctrl+F5", "Run in external terminal"), ("F6", "Start debugging"),
                ("Ctrl+F6", "Debug, stop at first line"), ("Shift+F5", "Stop"), ("F9", "Toggle breakpoint"),
                ("F8", "Continue"), ("F10", "Step over"), ("F11", "Step into"), ("Shift+F11", "Step out"),
                ("Ctrl+F / Ctrl+H", "Find / Replace"), ("Ctrl+G", "Go to line"), ("Ctrl+/", "Toggle comment"),
                ("Ctrl+D", "Duplicate line"), ("Ctrl+Shift+K", "Delete line"), ("Alt+↑ / Alt+↓", "Move line"),
                ("Ctrl+Space", "Autocomplete"), ("Ctrl+Wheel", "Zoom"), ("Ctrl+Shift+P", "Packages"),
                ("Ctrl+Shift+G", "Gemini"), ("Ctrl+Shift+E", "Explain with Gemini"), ("Ctrl+Shift+R", "Fix last error"),
                ("Ctrl+`", "Python shell"), ("Ctrl+.", "Quick fix the mistake under the cursor"),
                ("Ctrl+Shift+M", "Show all problems"), ("F12 / Ctrl+click", "Go to where a name is made"),
                ("Alt+←", "Go back"), ("Hover a name", "See what it is and what to pass it"),
                ("Ctrl+Alt+P", "Pixel sprite editor"), ("Ctrl+Shift+F", "Search all files"), ("F2", "Rename everywhere"),
                ("Shift+Alt+F", "Tidy my code"), ("Ctrl+Shift+L", "Practice challenges"), ("Ctrl+Alt+Enter", "Check my challenge answer"),
                ("Tab", "Accept Gemini's grey suggestion"), ("Ctrl+→", "Accept one word of the suggestion"),
                ("Esc", "Hide the suggestion")]
        html = "<table cellpadding='4'>" + "".join(
            f"<tr><td style='color:{C['accent']}; font-family:Consolas'>{k}</td><td>{v}</td></tr>" for k, v in rows) + "</table>"
        QMessageBox.information(self, "Keyboard shortcuts", html)

    def show_about(self):
        box = QMessageBox(self)
        box.setWindowTitle(f"About {config.APP_NAME}")
        box.setIconPixmap(logo_pixmap(72))
        box.setText(f"<b style='font-size:14pt'>{config.APP_NAME}</b><br>Version {config.APP_VERSION}")
        box.setInformativeText("A Python IDE with debugging, package management for pygame, pygame-ce and ursina, "
                               "a built-in Gemini assistant (with suggestions as you type), a mistake spotter, "
                               "hover help and Go to Definition, Tidy My Code, search and rename across files, "
                               "practice challenges, a pixel sprite editor, 26 themes, file history, "
                               "image/sound previews and export to .exe.<br><br>"
                               f"Settings file: {config.CONFIG_FILE}")
        box.exec()

    def create_desktop_shortcut(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        main = os.path.join(root, "main.py")
        exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        if not os.path.exists(exe):
            exe = sys.executable
        ico = os.path.join(root, "supra", "assets", "logo.ico")
        if getattr(sys, "frozen", False):   # PythonSupra.exe: the shortcut just starts it
            exe, main, root, ico = sys.executable, "", os.path.dirname(sys.executable), sys.executable
        if QMessageBox.question(self, "Create desktop shortcut",
                                f"Create a 'Python Supra' shortcut on your desktop?\n\nIt will start:\n{exe}\n{main}") \
                != QMessageBox.StandardButton.Yes:
            return
        q = lambda s: s.replace("'", "''")
        args = f"\"{q(main)}\"" if main else ""
        ps = ("$d=[Environment]::GetFolderPath('Desktop'); "
              "$s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'Python Supra.lnk')); "
              f"$s.TargetPath='{q(exe)}'; $s.Arguments='{args}'; $s.WorkingDirectory='{q(root)}'; "
              f"$s.IconLocation='{q(ico)}'; $s.Description='Python Supra IDE'; $s.Save()")
        try:
            subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            QMessageBox.information(self, "Desktop shortcut", "Shortcut created on your desktop.")
        except Exception as e:
            QMessageBox.warning(self, "Desktop shortcut", f"Couldn't create the shortcut:\n{e}")

    # ================================================================== window events
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for url in e.mimeData().urls():
            p = url.toLocalFile()
            if os.path.isdir(p):
                self.explorer.set_root(p)
            elif os.path.isfile(p) and is_text_file(p):
                self.open_file(p)

    def closeEvent(self, e):
        import shiboken6
        for w in list(getattr(self, "_sprite_windows", [])):
            if shiboken6.isValid(w) and w.isVisible() and not w.close():
                e.ignore()
                return
        for t in self.editor_tabs():
            if not self._confirm_close(t):
                e.ignore()
                return
        self._save_open_files()
        self.settings.set("window_geometry", bytes(self.saveGeometry().toBase64()).decode(), save=False)
        self.settings.set("window_state", bytes(self.saveState().toBase64()).decode(), save=False)
        self.settings.save()
        self.output.runner.kill()
        self.shell.runner.kill()
        self.session.end()
        super().closeEvent(e)
