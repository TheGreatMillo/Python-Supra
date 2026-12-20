"""Settings dialog: interpreter, editor, run options, the Gemini API key slot, themes and fonts."""
import html
import subprocess

from PySide6.QtCore import QSize, Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QSpinBox, QTabWidget, QToolButton, QVBoxLayout, QWidget)

from . import config
from .gemini import GeminiError, list_models, pick_auto
from .icons import icon
from .theme import (C, CURRENT_THEME, DEFAULT_THEME, THEMES, code_font_families, default_mono_family,
                    theme_colors)


class _ModelFetcher(QThread):
    done = Signal(list, str)

    def __init__(self, key):
        super().__init__()
        self.key = key

    def run(self):
        try:
            self.done.emit(list_models(self.key), "")
        except GeminiError as e:
            self.done.emit([], str(e))
        except Exception as e:
            self.done.emit([], f"{type(e).__name__}: {e}")


def python_version(path):
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=8,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return (out.stdout or out.stderr).strip()
    except Exception:
        return ""


class SettingsDialog(QDialog):
    def __init__(self, settings, parent=None, start_tab=0):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Settings — Python Supra")
        self.resize(640, 460)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        tabs = QTabWidget()
        tabs.setObjectName("sideTabs")
        lay.addWidget(tabs, 1)

        # -------- General
        gen = QWidget()
        f = QFormLayout(gen)
        f.setContentsMargins(14, 16, 14, 14)
        f.setVerticalSpacing(12)
        row = QHBoxLayout()
        self.interp = QComboBox()
        self.interp.setEditable(True)
        self.interp.addItem("Automatic (Python running Python Supra)", "")
        for p in config.find_interpreters():
            self.interp.addItem(p, p)
        current = settings.get("interpreter") or ""
        if current:
            idx = self.interp.findData(current)
            if idx < 0:
                self.interp.addItem(current, current)
                idx = self.interp.count() - 1
            self.interp.setCurrentIndex(idx)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row.addWidget(self.interp, 1)
        row.addWidget(browse)
        f.addRow("Python interpreter", row)
        self.interp_info = QLabel("")
        self.interp_info.setObjectName("muted")
        f.addRow("", self.interp_info)
        self.interp.currentIndexChanged.connect(self._check_interp)
        self._check_interp()

        self.tab_size = QSpinBox(minimum=2, maximum=8, value=int(settings.get("tab_size")))
        f.addRow("Indent width (spaces)", self.tab_size)
        self.wrap = QCheckBox("Wrap long lines")
        self.wrap.setChecked(bool(settings.get("word_wrap")))
        f.addRow("", self.wrap)
        self.save_run = QCheckBox("Save files automatically before running")
        self.save_run.setChecked(bool(settings.get("save_before_run")))
        f.addRow("", self.save_run)
        self.clear_run = QCheckBox("Clear the output console on each run")
        self.clear_run.setChecked(bool(settings.get("clear_console_on_run")))
        f.addRow("", self.clear_run)
        self.restart_save = QCheckBox("Restart the running program when I save")
        self.restart_save.setChecked(bool(settings.get("restart_on_save")))
        self.restart_save.setToolTip("While your game is running, Ctrl+S restarts it with the new code.")
        f.addRow("", self.restart_save)
        self.spot = QCheckBox("Spot common mistakes as I type (red / yellow underlines, Ctrl+. fixes)")
        self.spot.setChecked(settings.get("spot_mistakes") is not False)
        f.addRow("", self.spot)
        self.hover = QCheckBox("Show help when I hover over code (what it is, what to pass it)")
        self.hover.setChecked(settings.get("hover_help") is not False)
        f.addRow("", self.hover)
        self.tidy_save = QCheckBox("Tidy my code every time I save (indentation and spacing)")
        self.tidy_save.setChecked(bool(settings.get("tidy_on_save")))
        f.addRow("", self.tidy_save)
        tabs.addTab(gen, "General")

        # -------- Gemini
        gem = QWidget()
        g = QFormLayout(gem)
        g.setContentsMargins(14, 16, 14, 14)
        g.setVerticalSpacing(12)
        intro = QLabel("Python Supra can use Google Gemini to explain code, fix errors and write examples. "
                       "Create a free API key at <a style='color:%s' href='https://aistudio.google.com/apikey'>"
                       "aistudio.google.com/apikey</a> and paste it below." % C["accent"])
        intro.setWordWrap(True)
        intro.setOpenExternalLinks(True)
        g.addRow(intro)
        krow = QHBoxLayout()
        self.key = QLineEdit(settings.get("gemini_api_key") or "")
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("Paste your Gemini API key")
        show = QToolButton()
        show.setIcon(icon("eye"))
        show.setCheckable(True)
        show.setToolTip("Show / hide key")
        show.toggled.connect(lambda on: self.key.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password))
        krow.addWidget(self.key, 1)
        krow.addWidget(show)
        g.addRow("API key", krow)

        mrow = QHBoxLayout()
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.addItem("auto")
        for m in settings.get("gemini_models_cache") or []:
            self.model.addItem(m)
        self.model.setCurrentText(settings.get("gemini_model") or "auto")
        fetch = QPushButton("Test key && load models")
        fetch.clicked.connect(self._fetch)
        mrow.addWidget(self.model, 1)
        mrow.addWidget(fetch)
        g.addRow("Model", mrow)
        self.fetch_info = QLabel("“auto” picks the newest Gemini Flash model available to your key.")
        self.fetch_info.setObjectName("muted")
        self.fetch_info.setWordWrap(True)
        g.addRow("", self.fetch_info)
        self.include = QCheckBox("Send the current file to Gemini with each question")
        self.include.setChecked(bool(settings.get("gemini_include_file")))
        g.addRow("", self.include)
        self.review = QCheckBox("Show me Gemini's changes first (Accept / Reject)")
        self.review.setChecked(bool(settings.get("gemini_review_edits")))
        g.addRow("", self.review)
        self.allow_run = QCheckBox("Let Gemini run my program to check its output and errors")
        self.allow_run.setChecked(bool(settings.get("gemini_allow_run")))
        g.addRow("", self.allow_run)
        self.fast = QCheckBox("Quick answers (Gemini thinks less, so it replies about 3× faster)")
        self.fast.setChecked(settings.get("gemini_fast") is not False)
        g.addRow("", self.fast)
        self.ghost = QCheckBox("Suggest code as I type (grey text: Tab accepts, Esc hides)")
        self.ghost.setChecked(settings.get("gemini_ghost") is not False)
        self.ghost.setToolTip("Uses a small, fast Gemini model. Each suggestion counts towards your free daily limit.")
        g.addRow("", self.ghost)
        where = QLabel(f"The key is stored only on this computer in:\n{config.CONFIG_FILE}")
        where.setObjectName("muted")
        where.setWordWrap(True)
        g.addRow("", where)
        tabs.addTab(gem, "Gemini AI")

        # -------- Appearance
        look = QWidget()
        a = QFormLayout(look)
        self.theme = QComboBox()
        self.theme.setIconSize(QSize(34, 18))
        self.theme.setMaxVisibleItems(18)
        dark = [n for n in THEMES if not THEMES[n].get("light")]
        light = [n for n in THEMES if THEMES[n].get("light")]
        for name in dark:
            self.theme.addItem(_theme_icon(name), name, name)
        self.theme.insertSeparator(self.theme.count())     # dark themes above, light ones below
        for name in light:
            self.theme.addItem(_theme_icon(name), f"{name}  (light)", name)
        saved_theme = settings.get("theme") or DEFAULT_THEME
        self.theme.setCurrentIndex(max(0, self.theme.findData(saved_theme)))
        a.addRow("Theme", self.theme)
        self.theme_desc = QLabel("")
        self.theme_desc.setObjectName("muted")
        a.addRow("", self.theme_desc)
        self.font_family = QComboBox()
        self.font_family.setMaxVisibleItems(16)
        self.font_family.addItem(f"Automatic ({default_mono_family()})", "")
        for fam in code_font_families():
            self.font_family.addItem(fam, fam)
        saved_font = settings.get("editor_font") or ""
        if saved_font and self.font_family.findData(saved_font) < 0:
            self.font_family.addItem(f"{saved_font} (not installed)", saved_font)
        self.font_family.setCurrentIndex(max(0, self.font_family.findData(saved_font)))
        a.addRow("Code font", self.font_family)
        self.font_size = QSpinBox(minimum=7, maximum=40, value=int(settings.get("font_size")))
        a.addRow("Code font size", self.font_size)
        self.preview = QLabel()
        self.preview.setMinimumHeight(150)
        self.preview.setTextFormat(Qt.TextFormat.RichText)
        a.addRow("Preview", self.preview)
        self.restart_note = QLabel("Python Supra restarts to switch theme. Your open files come back.")
        self.restart_note.setObjectName("muted")
        self.restart_note.setWordWrap(True)
        a.addRow("", self.restart_note)
        for sig in (self.theme.currentIndexChanged, self.font_family.currentIndexChanged, self.font_size.valueChanged):
            sig.connect(self._update_preview)
        self._update_preview()
        tabs.addTab(look, "Appearance")
        tabs.setCurrentIndex(start_tab)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.StandardButton.Save).setProperty("accent", True)
        lay.addWidget(buttons)
        self._fetcher = None

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose python.exe", "", "Python (python*.exe py.exe);;All files (*)")
        if path:
            self.interp.addItem(path, path)
            self.interp.setCurrentIndex(self.interp.count() - 1)

    def _interp_value(self):
        idx = self.interp.currentIndex()
        text = self.interp.currentText().strip()
        if idx >= 0 and self.interp.itemText(idx) == text:
            return self.interp.itemData(idx) or ""
        return text

    def _check_interp(self, *_):
        path = self._interp_value() or config.default_interpreter()
        ver = python_version(path)
        self.interp_info.setText(f"{ver}  —  {path}" if ver else f"⚠ Couldn't run {path}")

    def _fetch(self):
        key = self.key.text().strip()
        if not key:
            self.fetch_info.setText("Paste an API key first.")
            return
        self.fetch_info.setText("Checking key…")
        self._fetcher = _ModelFetcher(key)
        self._fetcher.done.connect(self._fetched)
        self._fetcher.start()

    def _fetched(self, models, error):
        if error:
            self.fetch_info.setText(f"⚠ {error}")
            self.fetch_info.setStyleSheet(f"color:{C['red']};")
            return
        current = self.model.currentText()
        self.model.clear()
        self.model.addItem("auto")
        for m in models:
            self.model.addItem(m)
        self.model.setCurrentText(current or "auto")
        self.settings.set("gemini_models_cache", models)
        self.fetch_info.setStyleSheet(f"color:{C['green']};")
        self.fetch_info.setText(f"✔ Key works. {len(models)} models available — auto will use {pick_auto(models)}.")

    def _update_preview(self, *_):
        name = self.theme.currentData() or DEFAULT_THEME
        c, syn = theme_colors(name)
        self.theme_desc.setText(THEMES[name].get("desc", ""))
        self.restart_note.setVisible(name != CURRENT_THEME)
        fam = self.font_family.currentData() or default_mono_family()

        def sp(kind, text):
            color, bold, italic = syn[kind]
            style = f"color:{color};" + ("font-weight:600;" if bold else "") + ("font-style:italic;" if italic else "")
            return f"<span style='{style}'>{html.escape(text)}</span>"

        ind = "&nbsp;" * 4
        rows = [
            sp("comment", "# move the player and check the edge"),
            sp("keyword", "def") + " " + sp("defname", "move") + sp("brace", "(") + sp("self", "self") + ", speed"
            + sp("operator", "=") + sp("number", "5") + sp("brace", "):"),
            ind + sp("self", "self") + ".x " + sp("operator", "+=") + " speed",
            ind + sp("control", "if") + " " + sp("self", "self") + ".x " + sp("operator", ">") + " "
            + sp("number", "640") + sp("brace", ":"),
            ind * 2 + sp("call", "print") + sp("brace", "(") + sp("string", '"Edge reached!"') + ", "
            + sp("constant", "True") + sp("brace", ")"),
        ]
        size = self.font_size.value()
        self.preview.setStyleSheet(f"QLabel {{ background: {c['bg2']}; color: {c['text']}; border: 1px solid "
                                   f"{c['border']}; border-radius: 6px; padding: 10px 12px; }}")
        self.preview.setFont(QFont(fam, min(size, 16)))
        self.preview.setText(f"<div style=\"font-family:'{html.escape(fam)}'; white-space:pre;\">"
                             + "<br>".join(rows) + "</div>")

    def _save(self):
        s = self.settings
        s.set("theme", self.theme.currentData() or DEFAULT_THEME, save=False)
        s.set("editor_font", self.font_family.currentData() or "", save=False)
        s.set("interpreter", self._interp_value() or "", save=False)
        s.set("font_size", self.font_size.value(), save=False)
        s.set("tab_size", self.tab_size.value(), save=False)
        s.set("word_wrap", self.wrap.isChecked(), save=False)
        s.set("save_before_run", self.save_run.isChecked(), save=False)
        s.set("clear_console_on_run", self.clear_run.isChecked(), save=False)
        old_key = s.get("gemini_api_key")
        s.set("gemini_api_key", self.key.text().strip(), save=False)
        if old_key != self.key.text().strip():
            s.set("gemini_models_cache", [], save=False)
            s.set("gemini_last_good_model", "", save=False)
        s.set("gemini_model", self.model.currentText().strip() or "auto", save=False)
        s.set("gemini_include_file", self.include.isChecked(), save=False)
        s.set("gemini_review_edits", self.review.isChecked(), save=False)
        s.set("gemini_allow_run", self.allow_run.isChecked(), save=False)
        s.set("gemini_fast", self.fast.isChecked(), save=False)
        s.set("restart_on_save", self.restart_save.isChecked(), save=False)
        s.set("spot_mistakes", self.spot.isChecked(), save=False)
        s.set("hover_help", self.hover.isChecked(), save=False)
        s.set("tidy_on_save", self.tidy_save.isChecked(), save=False)
        s.set("gemini_ghost", self.ghost.isChecked(), save=False)
        s.save()
        self.accept()


def _theme_icon(name):
    """A little picture of the theme: its editor colour with a few code colours on it."""
    c, syn = theme_colors(name)
    pm = QPixmap(34, 18)
    pm.fill(QColor(c["bg2"]))
    p = QPainter(pm)
    p.fillRect(0, 0, 34, 4, QColor(c["bg0"]))
    for i, kind in enumerate(("keyword", "defname", "string", "number")):
        p.fillRect(4 + i * 7, 8, 5, 3, QColor(syn[kind][0]))
    p.fillRect(4, 13, 20, 2, QColor(c["text_dim"]))
    p.setPen(QColor(c["border"]))
    p.drawRect(0, 0, 33, 17)
    p.end()
    return QIcon(pm)
