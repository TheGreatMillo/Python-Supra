"""Search (and replace) in all the files of the open folder. Unsaved changes in open tabs are searched too."""
import html
import os
import re
import threading

from PySide6.QtCore import QObject, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAbstractTextDocumentLayout, QPalette, QTextDocument
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QStyle,
                               QStyledItemDelegate, QStyleOptionViewItem, QToolButton, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from .icons import icon
from .theme import C, mono_font

TEXT_EXT = {".py", ".pyw", ".txt", ".md", ".json", ".toml", ".cfg", ".ini", ".csv", ".html", ".htm", ".css", ".js",
            ".xml", ".yaml", ".yml", ".bat", ".ps1", ".sh", ".rst", ".log"}
SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "env", "node_modules", "site-packages", "build", "dist",
             ".idea", ".vscode", ".mypy_cache", ".pytest_cache", ".tox"}
MAX_FILE = 2_000_000
MAX_MATCHES = 2000
MAX_FILES = 5000


def build_pattern(text, case=False, word=False, regex=False):
    """Compiled pattern, or raises re.error for a bad regular expression."""
    if not text:
        return None
    body = text if regex else re.escape(text)
    if word:
        body = r"(?<![\w])(?:" + body + r")(?![\w])"
    return re.compile(body, 0 if case else re.IGNORECASE)


def iter_files(root):
    count = 0
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        for f in sorted(files):
            if os.path.splitext(f)[1].lower() in TEXT_EXT:
                count += 1
                if count > MAX_FILES:
                    return
                yield os.path.join(dirpath, f)


def read_text(path):
    try:
        if os.path.getsize(path) > MAX_FILE:
            return None
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    if b"\0" in data[:4096]:
        return None
    return data.decode("utf-8", errors="replace").replace("\r\n", "\n")


def search(root, pattern, open_texts, stop=lambda: False):
    """[(path, [(line, col, length, line_text)])] and whether the result was cut short."""
    results, total = [], 0
    seen = set()
    paths = list(iter_files(root)) if root else []
    norm_root = os.path.normcase(os.path.abspath(root)) if root else ""
    # open files inside the folder that aren't saved yet are searched too
    for p in open_texts:
        if p and os.path.normcase(os.path.abspath(p)).startswith(norm_root) and \
                os.path.normcase(p) not in {os.path.normcase(x) for x in paths}:
            paths.append(p)
    for path in paths:
        if stop():
            return results, True
        key = os.path.normcase(os.path.abspath(path))
        if key in seen:
            continue
        seen.add(key)
        text = open_texts.get(key)
        if text is None:
            text = read_text(path)
        if not text:
            continue
        hits = []
        for n, line in enumerate(text.split("\n"), 1):
            for m in pattern.finditer(line):
                if m.end() == m.start():
                    continue
                hits.append((n, m.start(), m.end() - m.start(), line))
                total += 1
                if total >= MAX_MATCHES:
                    results.append((path, hits))
                    return results, True
        if hits:
            results.append((path, hits))
    return results, False


class _HtmlDelegate(QStyledItemDelegate):
    """Draws result rows with the matched text highlighted."""

    def paint(self, painter, option, index):
        html_text = index.data(Qt.ItemDataRole.UserRole + 1)
        if not html_text:
            return super().paint(painter, option, index)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        style = opt.widget.style() if opt.widget else None
        r = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, opt.widget) if style else opt.rect
        opt.text = ""
        if style:
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        doc = QTextDocument()
        doc.setDefaultFont(opt.font)
        doc.setDocumentMargin(0)
        doc.setHtml(html_text)
        painter.save()
        painter.translate(r.left() + 2, r.top() + (r.height() - doc.size().height()) / 2)
        clip = QRectF(0, 0, r.width() - 4, r.height())
        ctx = QAbstractTextDocumentLayout.PaintContext()
        ctx.clip = clip
        ctx.palette.setColor(QPalette.ColorRole.Text, opt.palette.color(QPalette.ColorRole.Text))
        doc.documentLayout().draw(painter, ctx)
        painter.restore()

    def sizeHint(self, option, index):
        s = super().sizeHint(option, index)
        return QSize(s.width(), max(s.height(), 22))


class _Worker(QObject):
    done = Signal(int, list, bool)

    def start(self, gen, root, pattern, open_texts, current):
        def work():
            res, cut = search(root, pattern, open_texts, stop=lambda: current() != gen)
            try:
                self.done.emit(gen, res, cut)
            except RuntimeError:
                pass
        threading.Thread(target=work, daemon=True, name="search-all").start()


class SearchPanel(QWidget):
    openLocation = Signal(str, int, int, int)        # path, line, col, length

    def __init__(self, root_getter, open_texts_getter, apply_changes, parent=None):
        super().__init__(parent)
        self.root_getter = root_getter               # () -> folder to search
        self.open_texts_getter = open_texts_getter   # () -> {normcase path: text} for open tabs
        self.apply_changes = apply_changes           # ({path: new_text}) -> None
        self._gen = 0
        self._results = []
        self._worker = _Worker()
        self._worker.done.connect(self._done)
        self._timer = QTimer(self, singleShot=True, interval=250)
        self._timer.timeout.connect(self.run)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 4)
        lay.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.find = QLineEdit()
        self.find.setPlaceholderText("Search all files")
        self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(lambda _t: self._timer.start())
        self.find.returnPressed.connect(self.run)
        row.addWidget(self.find, 1)
        self.case_btn = self._toggle("Aa", "Match case")
        self.word_btn = self._toggle("ab", "Whole words only")
        self.regex_btn = self._toggle(".*", "Use a regular expression")
        for b in (self.case_btn, self.word_btn, self.regex_btn):
            row.addWidget(b)
        lay.addLayout(row)
        row2 = QHBoxLayout()
        row2.setSpacing(4)
        self.replace = QLineEdit()
        self.replace.setPlaceholderText("Replace with…")
        row2.addWidget(self.replace, 1)
        self.replace_btn = QPushButton("Replace all")
        self.replace_btn.setToolTip("Replace every match in all files (you can undo it in each open tab)")
        self.replace_btn.clicked.connect(self.replace_all)
        row2.addWidget(self.replace_btn)
        lay.addLayout(row2)
        self.summary = QLabel("")
        self.summary.setObjectName("muted")
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(10)
        self.tree.setUniformRowHeights(True)
        self.tree.setItemDelegate(_HtmlDelegate(self.tree))
        self.tree.setFrameShape(QFrame.Shape.NoFrame)
        self.tree.itemClicked.connect(self._clicked)
        self.tree.itemActivated.connect(self._clicked)
        lay.addWidget(self.tree, 1)
        self._update_buttons()

    def _toggle(self, text, tip):
        b = QToolButton()
        b.setText(text)
        b.setCheckable(True)
        b.setToolTip(tip)
        b.setFixedWidth(30)
        b.toggled.connect(lambda _on: self._timer.start())
        return b

    def focus(self, text=None):
        if text:
            self.find.setText(text)
        self.find.setFocus()
        self.find.selectAll()
        if self.find.text():
            self.run()

    def _pattern(self):
        return build_pattern(self.find.text(), self.case_btn.isChecked(), self.word_btn.isChecked(),
                             self.regex_btn.isChecked())

    def run(self):
        self._gen += 1
        text = self.find.text()
        root = self.root_getter()
        if not text:
            self.tree.clear()
            self._results = []
            self.summary.setText("")
            self._update_buttons()
            return
        if not root:
            self.summary.setText("Open a folder first (File → Open Folder…) to search all its files.")
            return
        try:
            pattern = self._pattern()
        except re.error as e:
            self.summary.setText(f"⚠ That regular expression has a mistake: {e}")
            self.summary.setStyleSheet(f"color:{C['red']};")
            return
        self.summary.setStyleSheet("")
        self.summary.setText("Searching…")
        gen = self._gen
        self._worker.start(gen, root, pattern, self.open_texts_getter(), lambda: self._gen)

    def _done(self, gen, results, cut):
        if gen != self._gen:
            return
        self._results = results
        self.tree.clear()
        root = self.root_getter() or ""
        total = sum(len(h) for _p, h in results)
        mono = mono_font(9)
        for path, hits in results:
            rel = os.path.relpath(path, root) if root else path
            folder, name = os.path.split(rel)
            top = QTreeWidgetItem([f"{name}  {folder}  ({len(hits)})"])
            top.setData(0, Qt.ItemDataRole.UserRole + 1,
                        f"<b>{html.escape(name)}</b> <span style='color:{C['muted']}'>{html.escape(folder)}</span> "
                        f"<span style='color:{C['accent']}'>{len(hits)}</span>")
            top.setIcon(0, icon("pyfile" if name.endswith((".py", ".pyw")) else "file",
                                "accent" if name.endswith((".py", ".pyw")) else "muted"))
            top.setToolTip(0, path)
            self.tree.addTopLevelItem(top)
            for line, col, length, text in hits[:300]:
                start = max(0, col - 40)
                before, match, after = text[start:col], text[col:col + length], text[col + length:col + length + 80]
                it = QTreeWidgetItem([f"{line}: {text.strip()}"])
                it.setFont(0, mono)
                it.setData(0, Qt.ItemDataRole.UserRole, (path, line, col, length))
                it.setData(0, Qt.ItemDataRole.UserRole + 1,
                           f"<span style='color:{C['muted']}'>{line}</span>&nbsp; "
                           f"{html.escape(before.lstrip() if start == 0 else '…' + before)}"
                           f"<span style='background:{C['accent_dim']}; color:white'>{html.escape(match)}</span>"
                           f"{html.escape(after)}")
                top.addChild(it)
            top.setExpanded(len(results) <= 30)
        files = len(results)
        if total:
            self.summary.setText(f"{total} match{'es' if total != 1 else ''} in {files} file{'s' if files != 1 else ''}"
                                 + (" (stopped early: too many matches)" if cut else ""))
        else:
            self.summary.setText("No matches.")
        self._update_buttons()

    def _update_buttons(self):
        self.replace_btn.setEnabled(bool(self._results))

    def _clicked(self, item, _col=0):
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if data:
            self.openLocation.emit(*data)
        elif item.childCount():
            item.setExpanded(not item.isExpanded())

    def replace_all(self):
        try:
            pattern = self._pattern()
        except re.error:
            return
        root = self.root_getter()
        if pattern is None or not root:
            return
        self._timer.stop()
        # search again now, so the list matches exactly what's in the box (and in the files) right now
        self._gen += 1
        self._results, cut = search(root, pattern, self.open_texts_getter())
        if cut:
            QMessageBox.information(self, "Replace all", f"There are more than {MAX_MATCHES} matches — too many to "
                                                         f"replace at once. Make the search more exact first.")
            return
        if not self._results:
            self.summary.setText("No matches.")
            self._update_buttons()
            return
        repl = self.replace.text()
        total = sum(len(h) for _p, h in self._results)
        files = len(self._results)
        ans = QMessageBox.question(self, "Replace all",
                                   f"Replace {total} match{'es' if total != 1 else ''} of “{self.find.text()}” with "
                                   f"“{repl}” in {files} file{'s' if files != 1 else ''}?\n\nOpen tabs can be undone "
                                   f"with Ctrl+Z; other files are saved straight away (File History keeps the old "
                                   f"version).")
        if ans != QMessageBox.StandardButton.Yes:
            return
        open_texts = self.open_texts_getter()
        changes = {}
        for path, _hits in self._results:
            key = os.path.normcase(os.path.abspath(path))
            text = open_texts.get(key)
            if text is None:
                text = read_text(path)
            if text is None:
                continue
            if self.regex_btn.isChecked():
                new = pattern.sub(repl, text)
            else:
                new = pattern.sub(lambda _m: repl, text)
            if new != text:
                changes[path] = new
        self.apply_changes(changes)
        self.run()
