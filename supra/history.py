"""File history: Python Supra keeps earlier versions of each file (when it's opened, every save, and before
Gemini or a restore changes it), so you can look back and restore one - even after saving over it.
Stored in the settings folder:  history/<id>/index.json  +  one .txt per version."""
import datetime
import hashlib
import json
import os
import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QSplitter,
                               QTextBrowser, QVBoxLayout, QWidget)

from . import config
from .diffview import change_counts, diff_html
from .theme import C

MAX_VERSIONS = 100
MAX_BYTES = 2_000_000

REASONS = {"opened": "opened", "saved": "saved", "gemini": "before Gemini's change",
           "restore": "before restoring", "reload": "changed by another program"}


def _dir_for(path):
    key = hashlib.sha1(os.path.normcase(os.path.abspath(path)).encode("utf-8")).hexdigest()[:16]
    return config.config_dir() / "history" / key


def _load_index(d):
    try:
        return json.loads((d / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"path": "", "versions": []}


def snapshot(path, text, reason="saved"):
    """Keep `text` as a version of `path` unless it matches the newest kept version. Returns True if kept."""
    if not path or text is None or len(text) > MAX_BYTES:
        return False
    try:
        d = _dir_for(path)
        d.mkdir(parents=True, exist_ok=True)
        idx = _load_index(d)
        if idx["versions"]:
            last = idx["versions"][-1]
            try:
                if (d / last["file"]).read_text(encoding="utf-8") == text:
                    return False
            except OSError:
                pass
        now = time.time()
        name = f"{int(now * 1000)}.txt"
        (d / name).write_text(text, encoding="utf-8")
        idx["path"] = os.path.abspath(path)
        idx["versions"].append({"file": name, "time": now, "reason": reason, "lines": text.count("\n") + 1})
        while len(idx["versions"]) > MAX_VERSIONS:
            old = idx["versions"].pop(0)
            try:
                (d / old["file"]).unlink()
            except OSError:
                pass
        tmp = d / "index.tmp"
        tmp.write_text(json.dumps(idx, indent=1), encoding="utf-8")
        os.replace(tmp, d / "index.json")
        return True
    except OSError:
        return False


def versions(path):
    """Kept versions of `path`, newest first: [{"file", "time", "reason", "lines"}]."""
    if not path:
        return []
    return list(reversed(_load_index(_dir_for(path))["versions"]))


def read_version(path, entry):
    return (_dir_for(path) / entry["file"]).read_text(encoding="utf-8")


def _when(ts):
    t = datetime.datetime.fromtimestamp(ts)
    today = datetime.date.today()
    if t.date() == today:
        day = "Today"
    elif t.date() == today - datetime.timedelta(days=1):
        day = "Yesterday"
    else:
        day = t.strftime("%d %b %Y")
    return f"{day} {t:%H:%M:%S}"


class HistoryDialog(QDialog):
    """Pick an earlier version, see what's different from now, and restore it into the editor."""
    restore = Signal(str)

    def __init__(self, path, current_text, parent=None):
        super().__init__(parent)
        self.path, self.current = path, current_text
        self.setWindowTitle(f"History — {os.path.basename(path)}")
        self.resize(1000, 640)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        title = QLabel(f"Earlier versions of <b>{os.path.basename(path)}</b>")
        title.setStyleSheet("font-size: 12pt;")
        lay.addWidget(title)
        hint = QLabel("Python Supra keeps a copy each time you open or save a file, and before Gemini changes it. "
                      "Pick a version to see how it differs from what's in the editor now "
                      f"(<span style='color:{C['diff_del_fg']}'>red</span> = only in the old version, "
                      f"<span style='color:{C['diff_add_fg']}'>green</span> = only in the editor now).")
        hint.setWordWrap(True)
        hint.setObjectName("muted")
        lay.addWidget(hint)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.list = QListWidget()
        self.list.setMinimumWidth(260)
        self.list.currentRowChanged.connect(self._show)
        split.addWidget(self.list)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.summary = QLabel("")
        rl.addWidget(self.summary)
        self.view = QTextBrowser()
        self.view.setObjectName("chat")
        rl.addWidget(self.view, 1)
        split.addWidget(right)
        split.setSizes([280, 720])
        lay.addWidget(split, 1)

        row = QHBoxLayout()
        self.restore_btn = QPushButton("Restore this version")
        self.restore_btn.setProperty("accent", True)
        self.restore_btn.clicked.connect(self._restore)
        note = QLabel("Restoring puts it in the editor (Ctrl+Z undoes it); press Ctrl+S to keep it.")
        note.setObjectName("muted")
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        row.addWidget(self.restore_btn)
        row.addWidget(note, 1)
        row.addWidget(close)
        lay.addLayout(row)

        self.entries = versions(path)
        for e in self.entries:
            it = QListWidgetItem(f"{_when(e['time'])}\n{REASONS.get(e.get('reason'), e.get('reason', ''))} · "
                                 f"{e.get('lines', '?')} lines")
            self.list.addItem(it)
        if self.entries:
            self.list.setCurrentRow(0)
        else:
            self.view.setHtml(f'<p style="color:{C["muted"]};">No earlier versions yet. They appear after you '
                              f'open or save this file in Python Supra.</p>')
            self.restore_btn.setEnabled(False)

    def _show(self, row):
        if not 0 <= row < len(self.entries):
            return
        try:
            old = read_version(self.path, self.entries[row])
        except OSError as e:
            self.view.setPlainText(f"Couldn't read this version: {e}")
            return
        added, removed = change_counts(old, self.current)
        if old == self.current:
            self.summary.setText("This version is the same as the editor now.")
        else:
            self.summary.setText(f"Since this version: <span style='color:{C['diff_add_fg']}'>+{added}</span> lines added, "
                                 f"<span style='color:{C['diff_del_fg']}'>−{removed}</span> removed")
        self.view.setHtml(diff_html(old, self.current, context=3, max_lines=1500, font_pt=10))
        self.restore_btn.setEnabled(old != self.current)

    def _restore(self):
        row = self.list.currentRow()
        if 0 <= row < len(self.entries):
            try:
                self.restore.emit(read_version(self.path, self.entries[row]))
            except OSError:
                return
            self.accept()
