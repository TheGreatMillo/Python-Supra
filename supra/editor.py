"""The code editor: line numbers, breakpoints, smart indentation, completion, live syntax check, find/replace."""
import difflib
import io
import itertools
import keyword
import os
import re
import tokenize

from PySide6.QtCore import (QEvent, QObject, QPoint, QPointF, QRect, QRegularExpression, QRunnable, QSize,
                            QStringListModel, Qt, QTimer, Signal)
from PySide6.QtGui import (QAction, QColor, QCursor, QFont, QFontMetrics, QPainter, QPen, QPolygonF, QTextCharFormat,
                           QTextCursor, QTextDocument, QTextFormat)
from PySide6.QtWidgets import (QApplication, QCompleter, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu,
                               QPlainTextEdit, QTextEdit, QToolButton, QToolTip, QVBoxLayout, QWidget)

from . import code_intel, mistakes
from . import tidy as tidy_mod
from .highlighter import BUILTINS, PythonHighlighter
from .icons import icon
from .theme import C, SYNTAX, mono_font, qc

_GHOST_IDS = itertools.count(1)


def _rename_job(script, line, col, word, new, interpreter=None):
    """Runs on the jedi thread: {'changes': {path: text}} or {'error': message}."""
    try:
        where = code_intel.definition(script, line, col, interpreter)
        if where and where.get("builtin"):
            return {"error": f"{word} is built into Python, so it can't be renamed."}
        if where and where.get("library"):
            return {"error": f"{word} comes from {os.path.basename(where['path'])} (part of Python or an "
                             f"installed package), so it can't be renamed here."}
        return {"changes": code_intel.rename_changes(script, line, col, new)}
    except Exception as e:      # noqa: BLE001 - jedi's RefactoringError and friends
        msg = str(e) or type(e).__name__
        return {"error": f"Couldn't rename {word}: {msg}"}


def _tint(name, dark_alpha, light_alpha):
    """A see-through version of a theme colour (a bit stronger on light themes so it still shows)."""
    from .theme import is_light
    c = QColor(C[name])
    c.setAlpha(light_alpha if is_light() else dark_alpha)
    return c


def _nonspace_before(text, pos):
    return sum(1 for ch in text[:pos] if not ch.isspace())


def _pos_after_nonspace(text, n, line_end):
    """Position in text just before its (n+1)-th non-space character (or the end of the n-th's line)."""
    if n == 0 and line_end:
        return 0
    seen = 0
    for i, ch in enumerate(text):
        if ch.isspace():
            continue
        if seen == n and not line_end:
            return i
        seen += 1
        if seen == n and line_end:
            nl = text.find("\n", i)
            return nl if nl >= 0 else len(text)
    return len(text.rstrip("\n")) if line_end or n >= seen else len(text)
PAIRS = {"(": ")", "[": "]", "{": "}", '"': '"', "'": "'"}
CLOSERS = {")", "]", "}"}
DEDENT_STARTERS = ("return", "pass", "break", "continue", "raise")
COMMON_MODULES = [
    "pygame", "ursina", "math", "random", "os", "sys", "time", "json", "pathlib", "re", "datetime",
    "collections", "itertools", "functools", "dataclasses", "typing", "tkinter", "turtle", "threading",
    "subprocess", "csv", "sqlite3", "requests", "numpy", "PIL", "asyncio", "socket", "string", "copy",
]
STATIC_WORDS = sorted(set(keyword.kwlist) | BUILTINS | set(COMMON_MODULES))
WORD_RE = re.compile(r"[A-Za-z_]\w{2,}")

try:  # optional, gives real attribute completion (e.g. pygame.<...>)
    import jedi  # type: ignore
except Exception:  # pragma: no cover
    jedi = None


# --------------------------------------------------------------------------- completion worker
class _CompletionSignals(QObject):
    done = Signal(int, list)


class _JediJob(QRunnable):
    def __init__(self, req_id, code, line, col, path, interpreter, signals):
        super().__init__()
        self.req_id, self.code, self.line, self.col = req_id, code, line, col
        self.path, self.interpreter, self.signals = path, interpreter, signals

    def run(self):
        names = []
        try:
            env = code_intel.environment(self.interpreter)
            script = jedi.Script(self.code, path=self.path or None, environment=env)
            comps = script.complete(self.line, self.col)
            names = [c.name for c in comps[:200]]
        except Exception:
            names = None
        try:
            self.signals.done.emit(self.req_id, names if names is not None else ["__fallback__"])
        except RuntimeError:
            pass


# --------------------------------------------------------------------------- gutter
class Gutter(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.hover_line = None
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self):
        return QSize(self.editor.gutter_width(), 0)

    def paintEvent(self, event):
        self.editor.paint_gutter(event)

    def mouseMoveEvent(self, event):
        line = self.editor.line_at_y(event.position().y())
        if line != self.hover_line:
            self.hover_line = line
            self.update()

    def leaveEvent(self, event):
        self.hover_line = None
        self.update()

    def mousePressEvent(self, event):
        line = self.editor.line_at_y(event.position().y())
        if line is None:
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self.editor.toggle_breakpoint(line)
        elif event.button() == Qt.MouseButton.RightButton:
            self.editor.gutter_menu(line, event.globalPosition().toPoint())


# --------------------------------------------------------------------------- editor
class CodeEditor(QPlainTextEdit):
    breakpointsChanged = Signal()
    cursorMoved = Signal(int, int)
    diagnosticsChanged = Signal(str)
    problemsChanged = Signal()
    definitionFound = Signal(dict)     # a definition in another file: the window opens it
    aboutToJump = Signal()             # remember where we were (for Go Back)
    renameReady = Signal(str, str, dict)   # old name, new name, {path: new text}: the window confirms and applies
    fontSizeChanged = Signal(int)

    def __init__(self, settings, path=None, parent=None, interpreter_getter=None):
        super().__init__(parent)
        self.settings = settings
        self.path = path
        self.untitled_name = None
        self.newline = "\n"
        self.breakpoints: dict[int, str] = {}
        self.debug_line = None
        self.syntax_error = None       # (line, col, msg)
        self.problems = []             # mistakes.Problem list for this file
        self.extra_context_actions = []  # shared window actions shown in the right-click menu
        self.intel = code_intel.Runner(self)
        self.intel.done.connect(self._on_intel)
        self._hover_cache = {}
        self._hover_pending = None
        self._link = None              # (start, end) of the Ctrl+hover link
        self._tok_cache = (None, None)
        self.ghost_client = None       # Gemini suggestions (set by the window)
        self.ghost = ""                # grey suggestion shown at _ghost_pos
        self._ghost_pos = -1
        self._ghost_req = 0
        self._ghost_req_at = (-1, -1)
        self._ghost_typing = False
        self._ghost_retries = 0
        self._ghost_timer = QTimer(self, singleShot=True, interval=700)
        self._ghost_timer.timeout.connect(self._request_ghost)
        self.runtime_error = None      # (line, msg)
        self.search_selections = []
        self._line_count = 1
        self._req_id = 0
        self._doc_words = []
        self._interpreter_getter = interpreter_getter
        self.tab_size = int(settings.get("tab_size") or 4)

        self.setObjectName("editor")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.gutter = Gutter(self)
        self.highlighter = PythonHighlighter(self.document())
        self.set_font_size(int(settings.get("font_size") or 11), emit=False)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth if settings.get("word_wrap")
                             else QPlainTextEdit.LineWrapMode.NoWrap)
        self.setCursorWidth(2)
        self.viewport().setMouseTracking(True)
        self.setCenterOnScroll(False)
        self.document().setDocumentMargin(6)

        self.blockCountChanged.connect(self._update_gutter_width)
        self.updateRequest.connect(self._update_gutter)
        self.cursorPositionChanged.connect(self._on_cursor)
        self.document().contentsChange.connect(self._on_contents_change)
        self.textChanged.connect(self._on_text_changed)
        self._update_gutter_width()

        self._check_timer = QTimer(self, singleShot=True, interval=600)
        self._check_timer.timeout.connect(self.run_syntax_check)
        self._words_timer = QTimer(self, singleShot=True, interval=1500)
        self._words_timer.timeout.connect(self._collect_words)
        self._complete_timer = QTimer(self, singleShot=True, interval=140)
        self._complete_timer.timeout.connect(self._request_completion)

        self._comp_model = QStringListModel(self)
        self.completer = QCompleter(self._comp_model, self)
        self.completer.setWidget(self)
        self.completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self.completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer.setMaxVisibleItems(10)
        self.completer.activated.connect(self._insert_completion)
        self.completer.popup().setStyleSheet(
            f"QListView {{ background: {C['bg2']}; border: 1px solid {C['border']}; color: {C['text']};"
            f" padding: 2px; }} QListView::item {{ padding: 3px 8px; }}"
            f" QListView::item:selected {{ background: {C['accent_dim']}; color: {C['on_accent']}; }}")
        self.completer.popup().setFont(self.font())
        self._comp_signals = _CompletionSignals()
        self._comp_signals.done.connect(self._on_completions)
        self._comp_prefix = ""

    # ------------------------------------------------------------------ basics
    def display_name(self):
        if self.path:
            return os.path.basename(self.path)
        return self.untitled_name or "untitled.py"

    def is_python(self):
        return not self.path or self.path.lower().endswith((".py", ".pyw"))

    def set_font_size(self, size, emit=True):
        size = max(7, min(40, size))
        font = mono_font(size)
        self.setFont(font)
        self.gutter.setFont(font)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * self.tab_size)
        self._update_gutter_width()
        if hasattr(self, "completer"):
            self.completer.popup().setFont(font)
        if emit:
            self.fontSizeChanged.emit(size)

    def load_file(self, path):
        with open(path, "rb") as f:
            raw = f.read()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
        self.newline = "\r\n" if b"\r\n" in raw else "\n"
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        self.path = os.path.abspath(path)
        self.setPlainText(text)
        self.document().setModified(False)
        self.run_syntax_check()
        self._collect_words()

    def save_file(self, path=None):
        path = path or self.path
        text = self.toPlainText()
        if self.newline != "\n":
            text = text.replace("\n", self.newline)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        self.path = os.path.abspath(path)
        self.document().setModified(False)

    # ------------------------------------------------------------------ gutter
    def gutter_width(self):
        digits = max(3, len(str(self.blockCount())))
        return 22 + self.fontMetrics().horizontalAdvance("9") * digits + 12

    def _update_gutter_width(self, *_):
        self.setViewportMargins(self.gutter_width(), 0, 0, 0)

    def _update_gutter(self, rect, dy):
        if dy:
            self.gutter.scroll(0, dy)
        else:
            self.gutter.update(0, rect.y(), self.gutter.width(), rect.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cr = self.contentsRect()
        self.gutter.setGeometry(QRect(cr.left(), cr.top(), self.gutter_width(), cr.height()))

    def line_at_y(self, y):
        block = self.firstVisibleBlock()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        while block.isValid():
            bottom = top + self.blockBoundingRect(block).height()
            if top <= y < bottom:
                return block.blockNumber() + 1
            block = block.next()
            top = bottom
        return None

    def paint_gutter(self, event):
        p = QPainter(self.gutter)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(event.rect(), qc("bg2"))
        block = self.firstVisibleBlock()
        num = block.blockNumber()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        bottom = top + self.blockBoundingRect(block).height()
        current = self.textCursor().blockNumber()
        fh = self.fontMetrics().height()
        w = self.gutter.width()
        err_lines = set()
        warn_lines = set()
        for prob in self.problems:
            if prob.severity == mistakes.ERROR:
                err_lines.add(prob.line)
            elif prob.severity == mistakes.WARNING:
                warn_lines.add(prob.line)
        if self.runtime_error:
            err_lines.add(self.runtime_error[0])
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                line = num + 1
                cy = top + fh / 2
                if line in err_lines:
                    p.fillRect(QRect(w - 3, int(top), 3, int(fh)), qc("red"))
                elif line in warn_lines:
                    p.fillRect(QRect(w - 3, int(top), 3, int(fh)), qc("yellow"))
                p.setPen(qc("text") if num == current else qc("gutter_num"))
                p.drawText(QRect(18, int(top), w - 30, int(fh)), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, str(line))
                if line in self.breakpoints:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor("#e5484d"))
                    p.drawEllipse(QPointF(10, cy), 5.2, 5.2)
                    if self.breakpoints[line]:
                        p.setBrush(QColor("#ffffff"))
                        p.drawEllipse(QPointF(10, cy), 1.8, 1.8)
                elif self.gutter.hover_line == line:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(229, 72, 77, 90))
                    p.drawEllipse(QPointF(10, cy), 5, 5)
                if line == self.debug_line:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(qc("yellow"))
                    arrow = QPolygonF([QPointF(3, cy - 5), QPointF(10, cy - 5), QPointF(16, cy),
                                       QPointF(10, cy + 5), QPointF(3, cy + 5)])
                    p.drawPolygon(arrow)
            block = block.next()
            top = bottom
            bottom = top + self.blockBoundingRect(block).height()
            num += 1
        p.end()

    # ------------------------------------------------------------------ breakpoints
    def toggle_breakpoint(self, line=None):
        if line is None:
            line = self.textCursor().blockNumber() + 1
        if line in self.breakpoints:
            del self.breakpoints[line]
        else:
            self.breakpoints[line] = ""
        self.gutter.update()
        self.breakpointsChanged.emit()

    def set_breakpoint_condition(self, line):
        cond, ok = QInputDialog.getText(self, "Breakpoint condition",
                                        f"Pause on line {line} only when this expression is true:",
                                        text=self.breakpoints.get(line, ""))
        if ok:
            self.breakpoints[line] = cond.strip()
            self.gutter.update()
            self.breakpointsChanged.emit()

    def clear_breakpoints(self):
        self.breakpoints.clear()
        self.gutter.update()
        self.breakpointsChanged.emit()

    def gutter_menu(self, line, pos):
        m = QMenu(self)
        has = line in self.breakpoints
        m.addAction("Remove breakpoint" if has else "Add breakpoint", lambda: self.toggle_breakpoint(line))
        m.addAction("Conditional breakpoint…", lambda: self.set_breakpoint_condition(line))
        m.addSeparator()
        a = m.addAction("Remove all breakpoints in file", self.clear_breakpoints)
        a.setEnabled(bool(self.breakpoints))
        m.exec(pos)

    def _on_contents_change(self, position, removed, added):
        new_count = self.blockCount()
        delta = new_count - self._line_count
        self._line_count = new_count
        if not delta or not self.breakpoints:
            return
        block = self.document().findBlock(position)
        changed = block.blockNumber() + 1
        at_start = position == block.position()
        moved = {}
        for line, cond in self.breakpoints.items():
            if line > changed or (at_start and line == changed and delta > 0):
                nl = line + delta
                if delta < 0 and nl <= changed:
                    nl = changed
                moved[nl] = cond
            else:
                moved[line] = cond
        if moved != self.breakpoints:
            self.breakpoints = moved
            self.breakpointsChanged.emit()

    # ------------------------------------------------------------------ highlight state
    def set_debug_line(self, line):
        self.debug_line = line
        if line:
            block = self.document().findBlockByNumber(line - 1)
            if block.isValid():
                cur = QTextCursor(block)
                self.setTextCursor(cur)
                self.centerCursor()
        self.refresh_selections()
        self.gutter.update()

    def set_runtime_error(self, line, msg):
        self.runtime_error = (line, msg) if line else None
        self.refresh_selections()
        self.gutter.update()

    def goto_line(self, line, col=0):
        block = self.document().findBlockByNumber(max(0, line - 1))
        if not block.isValid():
            return
        cur = QTextCursor(block)
        cur.movePosition(QTextCursor.MoveOperation.Right, n=min(col, block.length() - 1))
        self.setTextCursor(cur)
        self.centerCursor()
        self.setFocus()

    def _sel(self, cursor, fmt):
        s = QTextEdit.ExtraSelection()
        s.cursor = cursor
        s.format = fmt
        return s

    def _line_sel(self, line, color):
        block = self.document().findBlockByNumber(line - 1)
        if not block.isValid():
            return None
        fmt = QTextCharFormat()
        fmt.setBackground(QColor(color))
        fmt.setProperty(QTextFormat.Property.FullWidthSelection, True)
        return self._sel(QTextCursor(block), fmt)

    def refresh_selections(self):
        sels = []
        cur = self.textCursor()
        if not cur.hasSelection():
            s = self._line_sel(cur.blockNumber() + 1, C["line"])
            if s:
                sels.append(s)
        sels += self._word_occurrences(cur)
        sels += self.search_selections
        sels += self._bracket_match(cur)
        if self.runtime_error:
            s = self._line_sel(self.runtime_error[0], C["error_line"])
            if s:
                sels.append(s)
        if self.debug_line:
            s = self._line_sel(self.debug_line, C["debug_line"])
            if s:
                sels.append(s)
        sels += self._problem_selections()
        if self._link:
            c = QTextCursor(self.document())
            c.setPosition(self._link[0])
            c.setPosition(self._link[1], QTextCursor.MoveMode.KeepAnchor)
            fmt = QTextCharFormat()
            fmt.setFontUnderline(True)
            fmt.setForeground(qc("accent"))
            sels.append(self._sel(c, fmt))
        self.setExtraSelections(sels)

    def _problem_selections(self):
        out = []
        doc = self.document()
        colors = {mistakes.ERROR: qc("red"), mistakes.WARNING: qc("yellow"), mistakes.HINT: qc("muted")}
        for prob in self.problems[:400]:
            c = self._problem_cursor(prob)
            if c is None:
                continue
            fmt = QTextCharFormat()
            if prob.severity == mistakes.HINT:
                fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.DotLine)
            else:
                fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
            fmt.setUnderlineColor(colors[prob.severity])
            out.append(self._sel(c, fmt))
        return out

    def _pos(self, line, col):
        block = self.document().findBlockByNumber(line - 1)
        if not block.isValid():
            return None
        return block.position() + max(0, min(col, block.length() - 1))

    def _problem_cursor(self, prob):
        start = self._pos(prob.line, prob.col)
        end = self._pos(prob.end_line, prob.end_col)
        if start is None:
            return None
        if end is None or end <= start:
            block = self.document().findBlockByNumber(prob.line - 1)
            end = min(start + 1, block.position() + max(0, block.length() - 1))
            if end <= start:            # empty line: underline one character
                start = max(block.position(), start - 1)
        c = QTextCursor(self.document())
        c.setPosition(start)
        c.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        return c

    def problems_at(self, line, col=None):
        """Problems on `line` (1-based), those under column `col` first."""
        here = [p for p in self.problems if p.line <= line <= p.end_line]
        if col is None:
            return here
        def covers(p):
            a = p.col if p.line == line else 0
            b = p.end_col if p.end_line == line else 10 ** 6
            return a <= col <= max(b, a + 1)
        return sorted(here, key=lambda p: (not covers(p), mistakes.RANK[p.severity]))

    def apply_fix(self, prob):
        """Apply a problem's quick fix as one undo step."""
        if not prob or not prob.fix:
            return False
        edits = sorted(prob.fix[1], key=lambda e: (e[0], e[1]), reverse=True)
        cur = QTextCursor(self.document())
        cur.beginEditBlock()
        try:
            for l1, c1, l2, c2, text in edits:
                a = self._pos(l1, c1) if l1 <= self.blockCount() else self.document().characterCount() - 1
                b = self._pos(l2, c2) if l2 <= self.blockCount() else a
                if a is None:
                    continue
                cur.setPosition(a)
                cur.setPosition(b if b is not None else a, QTextCursor.MoveMode.KeepAnchor)
                cur.insertText(text)
        finally:
            cur.endEditBlock()
        self.run_syntax_check()
        return True

    def quick_fix(self):
        """Ctrl+. : fix the problem at the cursor (a menu if there's more than one fix on this line)."""
        cur = self.textCursor()
        line, col = cur.blockNumber() + 1, cur.positionInBlock()
        fixes = [p for p in self.problems_at(line, col) if p.fix]
        if not fixes:
            QToolTip.showText(self.mapToGlobal(self.cursorRect().bottomLeft()),
                              "No quick fix here. Hover a red or yellow underline to see what's wrong.", self)
            return
        if len(fixes) == 1:
            self.apply_fix(fixes[0])
            return
        menu = QMenu(self)
        for p in fixes:
            menu.addAction(icon("sparkle", "yellow"), p.fix[0], lambda _=False, p=p: self.apply_fix(p))
        menu.exec(self.mapToGlobal(self.cursorRect().bottomLeft()))

    def _word_occurrences(self, cur):
        if cur.hasSelection() or self.document().characterCount() > 300_000:
            return []
        c = QTextCursor(cur)
        c.select(QTextCursor.SelectionType.WordUnderCursor)
        word = c.selectedText()
        if not re.fullmatch(r"[A-Za-z_]\w*", word or "") or keyword.iskeyword(word):
            return []
        fmt = QTextCharFormat()
        fmt.setBackground(_tint("accent", 38, 60))
        out = []
        doc = self.document()
        found = doc.find(word, 0, QTextDocument.FindFlag.FindCaseSensitively | QTextDocument.FindFlag.FindWholeWords)
        while not found.isNull() and len(out) < 400:
            out.append(self._sel(found, fmt))
            found = doc.find(word, found, QTextDocument.FindFlag.FindCaseSensitively | QTextDocument.FindFlag.FindWholeWords)
        return out if len(out) > 1 else []

    def _bracket_match(self, cur):
        doc = self.document()
        pos = cur.position()
        opens, closes = "([{", ")]}"
        for p in (pos, pos - 1):
            if p < 0:
                continue
            ch = doc.characterAt(p)
            if ch in opens or ch in closes:
                match = self._find_match(p, ch)
                if match is None:
                    return []
                fmt = QTextCharFormat()
                fmt.setBackground(_tint("cyan", 40, 45))
                fmt.setForeground(qc("cyan"))
                out = []
                for q in (p, match):
                    c = QTextCursor(doc)
                    c.setPosition(q)
                    c.setPosition(q + 1, QTextCursor.MoveMode.KeepAnchor)
                    out.append(self._sel(c, fmt))
                return out
        return []

    def _find_match(self, p, ch):
        doc = self.document()
        pairs = {"(": ")", "[": "]", "{": "}"}
        rev = {v: k for k, v in pairs.items()}
        if ch in pairs:
            target, step = pairs[ch], 1
        else:
            target, step = rev[ch], -1
        depth, q, limit = 0, p, 20000
        while 0 <= q < doc.characterCount() and limit:
            c = doc.characterAt(q)
            if c == ch:
                depth += 1
            elif c == target:
                depth -= 1
                if depth == 0:
                    return q
            q += step
            limit -= 1
        return None

    def _on_cursor(self):
        if self.ghost and not self._ghost_typing and self.textCursor().position() != self._ghost_pos:
            self.clear_ghost()
        self.refresh_selections()
        cur = self.textCursor()
        self.cursorMoved.emit(cur.blockNumber() + 1, cur.positionInBlock() + 1)
        self.gutter.update()

    def _on_text_changed(self):
        if self.ghost and not self._ghost_typing:
            self.clear_ghost()
        self._check_timer.start()
        self._words_timer.start()
        if self.runtime_error:
            self.runtime_error = None
            self.gutter.update()

    # ------------------------------------------------------------------ syntax check
    def run_syntax_check(self):
        """Find syntax errors and (if switched on) common mistakes; underline them and report a summary."""
        if not self.is_python():
            self.syntax_error = None
            self.problems = []
            self.diagnosticsChanged.emit("")
            self.problemsChanged.emit()
            return
        text = self.toPlainText()
        try:
            problems = mistakes.check(text, self.path or "<untitled>")
        except Exception:   # the checker must never break typing
            problems = []
        if self.settings.get("spot_mistakes") is False:
            problems = [p for p in problems if p.detail]      # syntax errors only
        self.problems = problems
        syn = next((p for p in problems if p.detail), None)
        self.syntax_error = (syn.line, syn.col + 1, syn.message) if syn else None
        self.refresh_selections()
        self.gutter.update()
        self.diagnosticsChanged.emit(self.problem_summary())
        self.problemsChanged.emit()

    def problem_summary(self):
        serious = [p for p in self.problems if p.severity != mistakes.HINT]
        if not serious:
            return ""
        first = min(serious, key=lambda p: (mistakes.RANK[p.severity], p.line))
        more = len(serious) - 1
        msg = first.message if len(first.message) <= 110 else first.message[:107].rstrip() + "…"
        return f"Line {first.line}: {msg}" + (f"   (+{more} more)" if more else "")

    def viewportEvent(self, ev):
        if ev.type() == QEvent.Type.ToolTip:
            c = self.cursorForPosition(ev.pos())
            line, col = c.blockNumber() + 1, c.positionInBlock()
            html_msg = self._problem_tooltip(line, col, ev.pos())
            if html_msg is None and self.runtime_error and line == self.runtime_error[0]:
                html_msg = self.runtime_error[1]
            if html_msg:
                QToolTip.showText(ev.globalPos(), html_msg, self)
            else:
                QToolTip.hideText()
                self._hover_help(ev.pos(), ev.globalPos())
            return True
        return super().viewportEvent(ev)

    def _problem_tooltip(self, line, col, pos):
        found = []
        for p in self.problems_at(line, col):
            under = p.line != line or p.end_line != line or (p.col <= col <= max(p.end_col, p.col + 1))
            if under:
                found.append(p)
        if not found:
            return None
        import html as _html
        icons = {mistakes.ERROR: ("●", C["red"]), mistakes.WARNING: ("●", C["yellow"]), mistakes.HINT: ("○", C["muted"])}
        rows = []
        for p in found[:3]:
            dot, color = icons[p.severity]
            text = _html.escape(p.message)
            row = f"<span style='color:{color}'>{dot}</span> {text}"
            if p.detail:
                row += f"<br><span style='color:{C['muted']}'>Python says: {_html.escape(p.detail)}</span>"
            if p.fix:
                row += f"<br><span style='color:{C['accent']}'>Ctrl+.  →  {_html.escape(p.fix[0])}</span>"
            rows.append(row)
        return "<div style='max-width:460px'>" + "<br><br>".join(rows) + "</div>"

    def contextMenuEvent(self, e):
        menu = self.createStandardContextMenu(e.pos())
        clicked = self.cursorForPosition(e.pos())
        if not self.textCursor().hasSelection():
            self.setTextCursor(clicked)
        first = menu.actions()[0] if menu.actions() else None
        items = []
        for p in [p for p in self.problems_at(clicked.blockNumber() + 1, clicked.positionInBlock()) if p.fix][:4]:
            a = QAction(icon("sparkle", "yellow"), f"Quick fix: {p.fix[0]}", menu)
            a.triggered.connect(lambda _=False, p=p: self.apply_fix(p))
            items.append(a)
        items += [a for a in self.extra_context_actions if a.isEnabled()]
        for a in items:
            menu.insertAction(first, a)
        if items and first is not None:
            menu.insertSeparator(first)
        menu.exec(e.globalPos())

    # ------------------------------------------------------------------ hover help / go to definition
    def _in_code(self, line, col):
        """False if (line, col) is inside a comment or text (string)."""
        rev = self.document().revision()
        if self._tok_cache[0] != rev:
            spans = []
            try:
                for tok in tokenize.generate_tokens(io.StringIO(self.toPlainText()).readline):
                    if tok.type in (tokenize.COMMENT, tokenize.STRING) or tok.type in (
                            getattr(tokenize, "FSTRING_MIDDLE", -1), getattr(tokenize, "TSTRING_MIDDLE", -1)):
                        spans.append((tok.start, tok.end))
            except (tokenize.TokenError, SyntaxError, IndentationError, ValueError):
                spans = None
            self._tok_cache = (rev, spans)
        spans = self._tok_cache[1]
        if spans is None:
            return True
        for (l1, c1), (l2, c2) in spans:
            if (l1, c1) <= (line, col) < (l2, c2):
                return False
        return True

    def _word_at(self, cursor, mouse_pos=None):
        """(start, end, word) of the name at a cursor (absolute positions), or None."""
        block = cursor.block()
        text = block.text()
        i = cursor.positionInBlock()
        for m in re.finditer(r"[A-Za-z_]\w*", text):
            if m.start() <= i <= m.end():
                if m.group(0)[0].isdigit():
                    return None
                start, end = block.position() + m.start(), block.position() + m.end()
                if mouse_pos is not None:
                    r = self._range_rect(start, end)
                    if not r.adjusted(-1, 0, 1, 0).contains(mouse_pos):
                        return None
                if not self._in_code(block.blockNumber() + 1, m.start()):
                    return None
                return start, end, m.group(0)
        return None

    def _range_rect(self, start, end):
        a, b = QTextCursor(self.document()), QTextCursor(self.document())
        a.setPosition(start)
        b.setPosition(end)
        ra, rb = self.cursorRect(a), self.cursorRect(b)
        return QRect(ra.left(), ra.top(), max(2, rb.left() - ra.left()), ra.height())

    def _jedi_pos(self, start, word):
        block = self.document().findBlock(start)
        col = start - block.position()
        return block.blockNumber() + 1, col + (1 if len(word) > 1 else 0)

    def _interp(self):
        try:
            return self._interpreter_getter() if self._interpreter_getter else None
        except Exception:
            return None

    def _intel_colors(self):
        return {"muted": C["muted"], "accent": C["accent"], "text_dim": C["text_dim"],
                "keyword": SYNTAX["keyword"][0], "function": SYNTAX["defname"][0]}

    def _hover_help(self, pos, global_pos):
        if self.settings.get("hover_help") is False or not self.is_python():
            return
        w = self._word_at(self.cursorForPosition(pos), pos)
        if not w:
            return
        start, end, word = w
        key = (self.document().revision(), start)
        if key in self._hover_cache:
            self._show_hover(self._hover_cache[key], start, end)
            return
        self._hover_pending = (key, start, end, word)
        if keyword.iskeyword(word) or code_intel.jedi is None:
            self._on_intel("help", {"word": word, "type": "keyword" if keyword.iskeyword(word) else None,
                                    "full_name": self._dotted_before(start, word)})
            return
        line, col = self._jedi_pos(start, word)
        self.intel.start("help", self.toPlainText(), self.path, self._interp(),
                         lambda s, line=line, col=col, word=word: code_intel.help_info(s, line, col, word))

    def _dotted_before(self, start, word):
        block = self.document().findBlock(start)
        before = block.text()[:start - block.position()]
        m = re.search(r"([A-Za-z_][\w.]*\.)$", before)
        return (m.group(1) + word) if m else ""

    def _show_hover(self, html_text, start, end):
        if not html_text:
            return
        vp = self.viewport().mapFromGlobal(QCursor.pos())
        r = self._range_rect(start, end)
        if not r.adjusted(-2, -2, 2, 2).contains(vp):
            return          # the mouse has moved on
        QToolTip.showText(self.viewport().mapToGlobal(r.bottomLeft()) + QPoint(0, 4), html_text, self.viewport(),
                          r.adjusted(-2, -2, 2, 2))

    def _on_intel(self, kind, result):
        if kind == "help" and self._hover_pending:
            key, start, end, word = self._hover_pending
            self._hover_pending = None
            if result is None:
                result = {"word": word, "type": None, "full_name": self._dotted_before(start, word)}
                if not code_intel.friendly_for(word, result["full_name"]):
                    self._hover_cache[key] = ""
                    return
            text = code_intel.help_html(result, self._intel_colors())
            if len(self._hover_cache) > 300:
                self._hover_cache.clear()
            self._hover_cache[key] = text
            if key[0] == self.document().revision():
                self._show_hover(text, start, end)
        elif kind == "def":
            self._on_definition(result)
        elif kind == "rename":
            word, new = getattr(self, "_rename", ("", ""))
            if not result:
                self._flash_tip(f"Couldn't rename {word}.")
            elif result.get("error"):
                self._flash_tip(result["error"])
            elif not result.get("changes"):
                self._flash_tip(f"Nothing to rename: {word} isn't used anywhere jedi can see.")
            else:
                self.renameReady.emit(word, new, result["changes"])

    def go_to_definition(self, cursor=None):
        """F12 / Ctrl+click: jump to where the name under the cursor is made."""
        c = cursor or self.textCursor()
        w = self._word_at(c)
        if not w or not self.is_python():
            self._flash_tip("Put the cursor on a name (a variable, function or class) first.")
            return
        start, end, word = w
        if keyword.iskeyword(word):
            self._flash_tip(f"{word} is a Python keyword. Hover it to see what it does.")
            return
        self._def_word = word
        line, col = self._jedi_pos(start, word)
        self.intel.start("def", self.toPlainText(), self.path, self._interp(),
                         lambda s, line=line, col=col, py=self._interp(): code_intel.definition(s, line, col, py))

    def _on_definition(self, info):
        word = getattr(self, "_def_word", "it")
        if not info:
            self._flash_tip(f"Couldn't find where {word} is made.")
            return
        if info["builtin"]:
            self._flash_tip(f"{word} is built into Python, so there's no Python code to show. "
                            f"Hover it to see what it does.")
            return
        same = not info["path"] or (self.path and os.path.normcase(os.path.abspath(info["path"])) ==
                                    os.path.normcase(os.path.abspath(self.path)))
        if same:
            here = self.textCursor().blockNumber() + 1
            if info["line"] == here and abs(info["col"] - self.textCursor().positionInBlock()) <= len(word):
                self._flash_tip(f"This is where {word} is made.")
                return
            self.aboutToJump.emit()
            self.goto_line(info["line"], info["col"])
            self._flash_line(info["line"])
        else:
            self.aboutToJump.emit()
            self.definitionFound.emit(info)

    def _flash_tip(self, text):
        QToolTip.showText(self.mapToGlobal(self.cursorRect().bottomLeft() + QPoint(self.viewportMargins().left(), 6)),
                          text, self)

    def _flash_line(self, line):
        self.search_selections_backup = list(self.search_selections)
        sel = self._line_sel(line, C["selection"])
        if sel:
            self.search_selections = self.search_selections + [sel]
            self.refresh_selections()
            QTimer.singleShot(700, self._unflash)

    def _unflash(self):
        self.search_selections = getattr(self, "search_selections_backup", [])
        self.refresh_selections()

    def _set_link(self, rng):
        if rng != self._link:
            self._link = rng
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if rng else Qt.CursorShape.IBeamCursor)
            self.refresh_selections()

    def _update_link(self, pos=None):
        if pos is None:
            pos = self.viewport().mapFromGlobal(QCursor.pos())
        ctrl = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ControlModifier)
        if ctrl and self.is_python() and self.viewport().rect().contains(pos):
            w = self._word_at(self.cursorForPosition(pos), pos)
            if w and not keyword.iskeyword(w[2]):
                self._set_link((w[0], w[1]))
                return
        self._set_link(None)

    def mouseMoveEvent(self, e):
        if e.buttons() == Qt.MouseButton.NoButton:
            self._update_link(e.position().toPoint())
        super().mouseMoveEvent(e)

    def _start_ghost_timer(self, text):
        if self.ghost_client is not None and text and (text.isprintable() or text == "\n") \
                and self.ghost_client.enabled():
            self._ghost_retries = 0
            self._ghost_timer.start()

    def focusOutEvent(self, e):
        if e.reason() != Qt.FocusReason.PopupFocusReason:
            self.clear_ghost()
        super().focusOutEvent(e)

    def mousePressEvent(self, e):
        self.clear_ghost()
        if e.button() == Qt.MouseButton.LeftButton and e.modifiers() & Qt.KeyboardModifier.ControlModifier \
                and self.is_python():
            c = self.cursorForPosition(e.position().toPoint())
            w = self._word_at(c, e.position().toPoint())
            if w:
                self.setTextCursor(c)
                self._set_link(None)
                self.go_to_definition(c)
                e.accept()
                return
        super().mousePressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key.Key_Control:
            self._set_link(None)
        super().keyReleaseEvent(e)

    def leaveEvent(self, e):
        self._set_link(None)
        super().leaveEvent(e)

    # ------------------------------------------------------------------ indentation guides
    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self.viewport())
        guide = QColor(C["text"])
        guide.setAlpha(18)
        pen = QPen(guide)
        pen.setWidth(1)
        p.setPen(pen)
        space = self.fontMetrics().horizontalAdvance(" ")
        step = space * self.tab_size
        x0 = self.contentOffset().x() + self.document().documentMargin()
        block = self.firstVisibleBlock()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        last_indent = 0
        bottom_limit = event.rect().bottom()
        while block.isValid() and top <= bottom_limit:
            h = self.blockBoundingRect(block).height()
            text = block.text()
            if text.strip():
                indent = len(text) - len(text.lstrip(" "))
                last_indent = indent
            else:
                indent = last_indent
            levels = indent // self.tab_size
            for lv in range(levels):
                x = int(x0 + lv * step) + 1
                p.drawLine(x, int(top), x, int(top + h))
            block = block.next()
            top += h
        if self.ghost:
            self._paint_ghost(p)
        p.end()

    # ------------------------------------------------------------------ tidy my code
    def tidy_code(self):
        """Tidy indentation, spacing and blank lines as one undo step. Returns (changed_lines, message)."""
        if not self.is_python():
            return 0, "Tidy works on Python files."
        if self.isReadOnly():
            return 0, "This file is read-only."
        old = self.toPlainText()
        try:
            new = tidy_mod.tidy(old, self.tab_size)
        except tidy_mod.TidyError as e:
            return 0, str(e)
        if new == old:
            return 0, "Your code is already tidy ✔"
        cur = self.textCursor()
        k = _nonspace_before(old, cur.position())
        at_line_end = cur.position() >= len(old) or old[cur.position()] == "\n"
        marks = {_nonspace_before(old, self._line_start_pos(old, line)): (line, cond)
                 for line, cond in self.breakpoints.items()}
        self._replace_lines(old, new)
        # put the cursor and breakpoints back on the same code
        pos = _pos_after_nonspace(new, k, at_line_end)
        c = self.textCursor()
        c.setPosition(min(pos, self.document().characterCount() - 1))
        self.setTextCursor(c)
        if marks:
            self.breakpoints = {new.count("\n", 0, _pos_after_nonspace(new, n, False)) + 1: cond
                                for n, (line, cond) in marks.items()}
            self.breakpointsChanged.emit()
            self.gutter.update()
        changed = tidy_mod.count_changes(old, new)
        return changed, f"Tidied your code ({changed} line{'s' if changed != 1 else ''} changed). Ctrl+Z undoes it."

    def _replace_lines(self, old, new):
        """Change the document from old to new by replacing only the lines that differ (one undo step)."""
        a, b = old.splitlines(keepends=True), new.splitlines(keepends=True)
        offsets = [0]
        for ln in a:
            offsets.append(offsets[-1] + len(ln))
        edit = QTextCursor(self.document())
        edit.beginEditBlock()
        for op, i1, i2, j1, j2 in reversed(difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()):
            if op == "equal":
                continue
            edit.setPosition(offsets[i1])
            edit.setPosition(offsets[i2], QTextCursor.MoveMode.KeepAnchor)
            edit.insertText("".join(b[j1:j2]))
        edit.endEditBlock()

    def set_text_minimal(self, new):
        """Replace the whole text (e.g. after a rename) as one undo step, keeping the cursor's line and column."""
        old = self.toPlainText()
        if new == old:
            return False
        cur = self.textCursor()
        line, col = cur.blockNumber(), cur.positionInBlock()
        bar = self.verticalScrollBar().value()
        self._replace_lines(old, new)
        block = self.document().findBlockByNumber(min(line, self.blockCount() - 1))
        c = QTextCursor(block)
        c.setPosition(block.position() + min(col, block.length() - 1))
        self.setTextCursor(c)
        self.verticalScrollBar().setValue(bar)
        return True

    # ------------------------------------------------------------------ rename everywhere
    def rename_symbol(self):
        """F2: rename the variable / function / class under the cursor in every file that uses it."""
        if not self.is_python():
            return
        w = self._word_at(self.textCursor())
        if not w:
            self._flash_tip("Put the cursor on a name (a variable, function or class) to rename it.")
            return
        start, end, word = w
        if keyword.iskeyword(word):
            self._flash_tip(f"{word} is a Python keyword, so it can't be renamed.")
            return
        if code_intel.jedi is None:
            self._flash_tip("Rename needs jedi, which isn't installed.")
            return
        new, ok = QInputDialog.getText(self, "Rename everywhere", f"Rename “{word}” everywhere to:", text=word)
        new = (new or "").strip()
        if not ok or not new or new == word:
            return
        if not new.isidentifier() or keyword.iskeyword(new):
            self._flash_tip(f"“{new}” can't be a name: use letters, digits and _ (not starting with a digit), "
                            f"and not a Python keyword.")
            return
        self._rename = (word, new)
        line, col = self._jedi_pos(start, word)
        self.intel.start("rename", self.toPlainText(), self.path, self._interp(),
                         lambda s, line=line, col=col, new=new, word=word, py=self._interp():
                         _rename_job(s, line, col, word, new, py))

    @staticmethod
    def _line_start_pos(text, line):
        """Position of the first non-space character on a 1-based line."""
        pos = 0
        for _ in range(line - 1):
            nxt = text.find("\n", pos)
            if nxt < 0:
                break
            pos = nxt + 1
        while pos < len(text) and text[pos] in " \t":
            pos += 1
        return pos

    # ------------------------------------------------------------------ Gemini ghost text
    def _ghost_allowed(self):
        c = self.ghost_client
        if c is None or not c.enabled() or not self.is_python() or self.isReadOnly() or not self.hasFocus():
            return False
        cur = self.textCursor()
        if cur.hasSelection() or self.completer.popup().isVisible():
            return False
        text, col = cur.block().text(), cur.positionInBlock()
        if not re.fullmatch(r"[)\]}'\"]*\s*", text[col:]):
            return False               # only at the end of a line
        before = text[:col]
        if not before.strip():
            prev = cur.block().previous()
            if not prev.isValid() or not prev.text().strip():
                return False           # an empty line after an empty line: nothing to go on
        if "#" in re.sub(r"\"[^\"]*\"|'[^']*'", "", before):
            return False               # writing a comment
        return True

    def _request_ghost(self):
        if not self._ghost_allowed():
            return
        text = self.toPlainText()
        pos = self.textCursor().position()
        self._ghost_req = next(_GHOST_IDS)
        self._ghost_req_at = (pos, self.document().revision())
        if not self.ghost_client.request(self._ghost_req, text[:pos], text[pos:], self.display_name()):
            if self._ghost_retries < 4:            # too soon after the last one: try again shortly
                self._ghost_retries += 1
                self._ghost_timer.start(1500)

    def _on_ghost(self, req_id, text):
        if req_id != self._ghost_req or not text:
            return
        cur = self.textCursor()
        if (cur.position(), self.document().revision()) != self._ghost_req_at or cur.hasSelection() \
                or self.completer.popup().isVisible() or not self.hasFocus():
            return
        self.ghost = text
        self._ghost_pos = cur.position()
        self.viewport().update()

    def clear_ghost(self):
        self._ghost_timer.stop()
        if self.ghost:
            self.ghost = ""
            self._ghost_pos = -1
            self.viewport().update()

    def accept_ghost(self, word=False):
        """Tab: insert the whole suggestion. Ctrl+→: just its next word."""
        g = self.ghost
        if not g:
            return
        piece = g
        if word:
            m = re.match(r"\s*(\w+|[^\w\s]+)", g)
            piece = m.group(0) if m else g
        self._ghost_typing = True
        try:
            cur = self.textCursor()
            cur.beginEditBlock()       # its own undo step, not merged with the typing before it
            cur.insertText(piece)
            cur.endEditBlock()
            self.setTextCursor(cur)
        finally:
            self._ghost_typing = False
        rest = g[len(piece):]
        if rest:
            self.ghost = rest
            self._ghost_pos = self.textCursor().position()
            self.viewport().update()
        else:
            self.clear_ghost()

    def _type_into_ghost(self, text):
        """The user typed the next letter of the suggestion: keep showing the rest."""
        self._ghost_typing = True
        try:
            cur = self.textCursor()
            cur.insertText(text)
            self.setTextCursor(cur)
        finally:
            self._ghost_typing = False
        self.ghost = self.ghost[len(text):]
        self._ghost_pos = self.textCursor().position()
        if not self.ghost.strip():
            self.clear_ghost()
        else:
            self.viewport().update()

    def _paint_ghost(self, p):
        doc = self.document()
        if not (0 <= self._ghost_pos < doc.characterCount()):
            return
        cur = QTextCursor(doc)
        cur.setPosition(self._ghost_pos)
        r = self.cursorRect(cur)
        block = cur.block()
        fm = self.fontMetrics()
        line_h = r.height() if r.height() >= fm.height() else fm.lineSpacing()
        baseline = r.top() + int((line_h - fm.height()) / 2) + fm.ascent()
        lines = self.ghost.split("\n")
        after = block.text()[cur.positionInBlock():]
        bg, grey = qc("bg2"), QColor(C["muted"])
        italic = QFont(self.font())
        italic.setItalic(True)
        x = r.left() + 1
        first_w = fm.horizontalAdvance(lines[0])
        if after:   # the ")" etc. after the cursor moves right of the suggestion
            p.fillRect(QRect(x, r.top(), fm.horizontalAdvance(after) + 4, line_h), bg)
        p.setFont(italic)
        p.setPen(grey)
        p.drawText(x, baseline, lines[0])
        if after:
            p.setFont(self.font())
            p.setPen(qc("text"))
            p.drawText(x + first_w, baseline, after)
        end_x, end_y = x + first_w + (fm.horizontalAdvance(after) if after else 0), baseline
        if len(lines) > 1:
            x0 = int(self.contentOffset().x() + doc.documentMargin())
            top = r.top() + line_h
            p.fillRect(QRect(0, top, self.viewport().width(), line_h * (len(lines) - 1) + 2), bg)
            p.setFont(italic)
            p.setPen(grey)
            for i, ln in enumerate(lines[1:]):
                y = top + i * line_h + int((line_h - fm.height()) / 2) + fm.ascent()
                p.drawText(x0, y, ln)
            end_x, end_y = x0 + fm.horizontalAdvance(lines[-1]), top + (len(lines) - 2) * line_h + \
                int((line_h - fm.height()) / 2) + fm.ascent()
        # a small "Tab" hint after the suggestion
        small = QFont(self.font())
        small.setPointSizeF(max(6.0, self.font().pointSizeF() * 0.72))
        small.setItalic(False)
        sfm = QFontMetrics(small)
        label = "Tab ↹"
        w, h = sfm.horizontalAdvance(label) + 10, sfm.height() + 2
        box = QRect(end_x + 10, end_y - fm.ascent() + int((fm.height() - h) / 2), w, h)
        p.setFont(small)
        p.setPen(QColor(C["border"]))
        p.setBrush(qc("bg3"))
        p.drawRoundedRect(box, 3, 3)
        p.setPen(QColor(C["text_dim"]))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, label)

    # ------------------------------------------------------------------ editing helpers
    def _indent_unit(self):
        return " " * self.tab_size

    def keyPressEvent(self, e):
        key, mods, text = e.key(), e.modifiers(), e.text()
        popup = self.completer.popup()
        if popup.isVisible():
            if key in (Qt.Key.Key_Enter, Qt.Key.Key_Return, Qt.Key.Key_Tab, Qt.Key.Key_Escape, Qt.Key.Key_Backtab):
                e.ignore()
                return
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        cur = self.textCursor()

        if key == Qt.Key.Key_Control:
            self._update_link()
        if self.ghost:
            plain = not (mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier |
                                 Qt.KeyboardModifier.MetaModifier))
            if key == Qt.Key.Key_Tab and mods == Qt.KeyboardModifier.NoModifier:
                self.accept_ghost()
                return
            if key == Qt.Key.Key_Right and ctrl and not (mods & Qt.KeyboardModifier.ShiftModifier):
                self.accept_ghost(word=True)
                return
            if key == Qt.Key.Key_Escape:
                self.clear_ghost()
                return
            if plain and text and text.isprintable() and self.ghost.startswith(text):
                self._type_into_ghost(text)
                return
            if key not in (Qt.Key.Key_Shift, Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_Meta):
                self.clear_ghost()
        if ctrl and key == Qt.Key.Key_Space:
            self._request_completion(force=True)
            return
        if ctrl and key == Qt.Key.Key_Slash:
            self.toggle_comment()
            return
        if ctrl and key == Qt.Key.Key_D:
            self.duplicate_line()
            return
        if ctrl and shift and key == Qt.Key.Key_K:
            self.delete_line()
            return
        if alt and key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.move_lines(-1 if key == Qt.Key.Key_Up else 1)
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not ctrl:
            self._newline_with_indent()
            self._ensure_visible()
            self._start_ghost_timer("\n")
            return
        if key == Qt.Key.Key_Tab and not ctrl:
            if cur.hasSelection() and " " in cur.selectedText():
                self.indent_lines(1)
            else:
                col = cur.positionInBlock()
                cur.insertText(" " * (self.tab_size - col % self.tab_size))
            return
        if key == Qt.Key.Key_Backtab:
            self.indent_lines(-1)
            return
        if key == Qt.Key.Key_Backspace and not cur.hasSelection() and not ctrl:
            col = cur.positionInBlock()
            before = cur.block().text()[:col]
            after = cur.block().text()[col:col + 1]
            if col and before.strip() == "" and before.endswith(" "):
                remove = (col - 1) % self.tab_size + 1
                remove = min(remove, len(before) - len(before.rstrip(" ")))
                cur.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.KeepAnchor, remove)
                cur.removeSelectedText()
                return
            if before and after and PAIRS.get(before[-1]) == after:
                cur.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.MoveAnchor)
                cur.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, 2)
                cur.removeSelectedText()
                return
        if key == Qt.Key.Key_Home and not ctrl:
            col = cur.positionInBlock()
            text_line = cur.block().text()
            first = len(text_line) - len(text_line.lstrip())
            target = 0 if col == first else first
            mode = QTextCursor.MoveMode.KeepAnchor if shift else QTextCursor.MoveMode.MoveAnchor
            cur.setPosition(cur.block().position() + target, mode)
            self.setTextCursor(cur)
            return
        if text and text in PAIRS and not ctrl:
            if self._auto_pair(text):
                return
        if text and text in CLOSERS and not cur.hasSelection():
            nxt = self.document().characterAt(cur.position())
            if nxt == text:
                cur.movePosition(QTextCursor.MoveOperation.Right)
                self.setTextCursor(cur)
                return

        super().keyPressEvent(e)
        self._start_ghost_timer(text)

        if text and (text.isalnum() or text in "_."):
            self._complete_timer.start()
        elif popup.isVisible() and key == Qt.Key.Key_Backspace:
            self._complete_timer.start()
        elif popup.isVisible() and text and not (text.isalnum() or text == "_"):
            popup.hide()

    def _ensure_visible(self):
        self.ensureCursorVisible()

    def _auto_pair(self, ch):
        cur = self.textCursor()
        close = PAIRS[ch]
        if cur.hasSelection():
            sel = cur.selectedText()
            if " " in sel:  # multi-line selection: just type normally
                return False
            cur.insertText(ch + sel + close)
            return True
        nxt = self.document().characterAt(cur.position())
        prev = self.document().characterAt(cur.position() - 1) if cur.position() else ""
        if ch in "\"'":
            if nxt == ch:
                cur.movePosition(QTextCursor.MoveOperation.Right)
                self.setTextCursor(cur)
                return True
            if prev and (prev.isalnum() or prev == ch):
                return False
        if nxt and not (nxt.isspace() or nxt in ")]}:,;" or nxt == " "):
            return False
        cur.insertText(ch + close)
        cur.movePosition(QTextCursor.MoveOperation.Left)
        self.setTextCursor(cur)
        return True

    def _newline_with_indent(self):
        cur = self.textCursor()
        line = cur.block().text()
        col = cur.positionInBlock()
        before = line[:col]
        lead = line[:len(line) - len(line.lstrip())]
        indent = lead if col >= len(lead) else line[:col]
        code = re.sub(r"\s*#[^'\"]*$", "", before.rstrip())
        extra = ""
        first_word = re.match(r"\s*(\w*)", before).group(1)
        if code.endswith(":"):
            extra = self._indent_unit()
        elif first_word in DEDENT_STARTERS:
            indent = indent[:-self.tab_size] if len(indent) >= self.tab_size else ""
        nxt = line[col:col + 1]
        prev = before[-1:] if before else ""
        cur.beginEditBlock()
        if prev in "([{" and nxt and PAIRS.get(prev) == nxt:
            cur.insertText("\n" + indent + self._indent_unit() + "\n" + indent)
            cur.movePosition(QTextCursor.MoveOperation.Up)
            cur.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        else:
            if prev in "([{" and not extra:
                extra = self._indent_unit()
            cur.insertText("\n" + indent + extra)
        cur.endEditBlock()
        self.setTextCursor(cur)

    def _selected_blocks(self):
        cur = self.textCursor()
        doc = self.document()
        start = doc.findBlock(cur.selectionStart())
        end = doc.findBlock(cur.selectionEnd())
        if cur.hasSelection() and end.blockNumber() > start.blockNumber() and cur.selectionEnd() == end.position():
            end = end.previous()
        blocks = []
        b = start
        while b.isValid():
            blocks.append(b)
            if b == end:
                break
            b = b.next()
        return blocks

    def _reselect(self, blocks):
        cur = self.textCursor()
        cur.setPosition(blocks[0].position())
        last = blocks[-1]
        cur.setPosition(last.position() + len(last.text()), QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(cur)

    def indent_lines(self, direction):
        blocks = self._selected_blocks()
        cur = self.textCursor()
        cur.beginEditBlock()
        for b in blocks:
            c = QTextCursor(b)
            if direction > 0:
                if b.text().strip():
                    c.insertText(self._indent_unit())
            else:
                text = b.text()
                n = min(self.tab_size, len(text) - len(text.lstrip(" ")))
                if n:
                    c.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, n)
                    c.removeSelectedText()
        cur.endEditBlock()
        if len(blocks) > 1:
            self._reselect(blocks)

    def toggle_comment(self):
        blocks = self._selected_blocks()
        lines = [b.text() for b in blocks]
        non_empty = [l for l in lines if l.strip()]
        if not non_empty:
            return
        all_commented = all(l.lstrip().startswith("#") for l in non_empty)
        min_indent = min(len(l) - len(l.lstrip()) for l in non_empty)
        cur = self.textCursor()
        cur.beginEditBlock()
        for b in blocks:
            text = b.text()
            if not text.strip():
                continue
            c = QTextCursor(b)
            if all_commented:
                i = text.index("#")
                n = 2 if text[i:i + 2] == "# " else 1
                c.setPosition(b.position() + i)
                c.setPosition(b.position() + i + n, QTextCursor.MoveMode.KeepAnchor)
                c.removeSelectedText()
            else:
                c.setPosition(b.position() + min_indent)
                c.insertText("# ")
        cur.endEditBlock()
        if len(blocks) > 1:
            self._reselect(blocks)

    def duplicate_line(self):
        cur = self.textCursor()
        if cur.hasSelection():
            text = cur.selectedText()
            end = cur.selectionEnd()
            c = QTextCursor(self.document())
            c.setPosition(end)
            c.insertText(text.replace(" ", "\n"))
            return
        block = cur.block()
        col = cur.positionInBlock()
        c = QTextCursor(block)
        c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        c.insertText("\n" + block.text())
        cur.setPosition(block.next().position() + col)
        self.setTextCursor(cur)

    def delete_line(self):
        blocks = self._selected_blocks()
        cur = self.textCursor()
        cur.beginEditBlock()
        cur.setPosition(blocks[0].position())
        last = blocks[-1]
        if last.next().isValid():
            cur.setPosition(last.next().position(), QTextCursor.MoveMode.KeepAnchor)
        else:
            if blocks[0].previous().isValid():
                cur.setPosition(blocks[0].previous().position() + len(blocks[0].previous().text()))
            cur.setPosition(last.position() + len(last.text()), QTextCursor.MoveMode.KeepAnchor)
        cur.removeSelectedText()
        cur.endEditBlock()

    def move_lines(self, direction):
        blocks = self._selected_blocks()
        first, last = blocks[0], blocks[-1]
        if direction < 0 and not first.previous().isValid():
            return
        if direction > 0 and not last.next().isValid():
            return
        text = "\n".join(b.text() for b in blocks)
        cur = self.textCursor()
        cur.beginEditBlock()
        if direction < 0:
            other = first.previous()
            c = QTextCursor(self.document())
            c.setPosition(other.position())
            c.setPosition(last.position() + len(last.text()), QTextCursor.MoveMode.KeepAnchor)
            c.insertText(text + "\n" + other.text())
            start = other.position()
        else:
            other = last.next()
            c = QTextCursor(self.document())
            c.setPosition(first.position())
            c.setPosition(other.position() + len(other.text()), QTextCursor.MoveMode.KeepAnchor)
            c.insertText(other.text() + "\n" + text)
            start = first.position() + len(other.text()) + 1
        cur.endEditBlock()
        c = self.textCursor()
        c.setPosition(start)
        c.setPosition(start + len(text), QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(c)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = 1 if e.angleDelta().y() > 0 else -1
            self.set_font_size(self.font().pointSize() + delta)
            return
        super().wheelEvent(e)

    # ------------------------------------------------------------------ completion
    def _collect_words(self):
        text = self.toPlainText()
        if len(text) > 500_000:
            return
        self._doc_words = sorted(set(WORD_RE.findall(text)))

    def _current_prefix(self):
        cur = self.textCursor()
        before = cur.block().text()[:cur.positionInBlock()]
        m = re.search(r"[A-Za-z_]\w*$", before)
        return (m.group(0) if m else ""), before

    def _request_completion(self, force=False):
        prefix, before = self._current_prefix()
        stripped = before.rstrip()
        in_comment_or_str = "#" in before or before.count('"') % 2 or before.count("'") % 2
        if in_comment_or_str and not force:
            self.completer.popup().hide()
            return
        after_dot = before.endswith(".") or bool(re.search(r"\.[A-Za-z_]\w*$", before))
        if not force and not after_dot and len(prefix) < 2:
            self.completer.popup().hide()
            return
        self._comp_prefix = prefix
        self._req_id += 1
        if jedi is not None and self.is_python():
            cur = self.textCursor()
            interp = self._interpreter_getter() if self._interpreter_getter else None
            job = _JediJob(self._req_id, self.toPlainText(), cur.blockNumber() + 1, cur.positionInBlock(),
                           self.path, interp, self._comp_signals)
            code_intel.JEDI_POOL.start(job)   # jedi isn't thread-safe: all jedi work shares one thread
        else:
            self._on_completions(self._req_id, ["__fallback__"])

    def _word_candidates(self, prefix, before):
        if re.search(r"\.[A-Za-z_]*$", before):
            return []
        if re.match(r"\s*(import|from)\s+\w*$", before):
            pool = COMMON_MODULES
        else:
            pool = sorted(set(STATIC_WORDS) | set(self._doc_words))
        low = prefix.lower()
        starts = [w for w in pool if w.lower().startswith(low) and w != prefix]
        return starts[:60]

    def _on_completions(self, req_id, names):
        if req_id != self._req_id:
            return
        prefix, before = self._current_prefix()
        if prefix != self._comp_prefix and not prefix.startswith(self._comp_prefix):
            return
        if names == ["__fallback__"]:
            names = self._word_candidates(prefix, before)
        else:
            low = prefix.lower()
            names = [n for n in names if n.lower().startswith(low) and n != prefix]
            if not names and not before.rstrip().endswith("."):
                names = self._word_candidates(prefix, before)
        if not names:
            self.completer.popup().hide()
            return
        self._comp_prefix = prefix
        self.clear_ghost()             # the completion list wins over a Gemini suggestion
        self._comp_model.setStringList(names)
        popup = self.completer.popup()
        popup.setCurrentIndex(self._comp_model.index(0, 0))
        rect = self.cursorRect()
        rect.translate(self.viewportMargins().left(), 4)
        rect.setWidth(max(220, popup.sizeHintForColumn(0) + popup.verticalScrollBar().sizeHint().width() + 24))
        self.completer.complete(rect)

    def _insert_completion(self, completion):
        cur = self.textCursor()
        prefix, _ = self._current_prefix()
        cur.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.KeepAnchor, len(prefix))
        cur.insertText(completion)
        self.setTextCursor(cur)


# --------------------------------------------------------------------------- find / replace bar
class FindBar(QFrame):
    def __init__(self, editor: CodeEditor, parent=None):
        super().__init__(parent)
        self.editor = editor
        self.setObjectName("findBar")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 6, 10, 6)
        outer.setSpacing(5)

        row = QHBoxLayout()
        row.setSpacing(4)
        self.find_edit = QLineEdit(placeholderText="Find")
        self.find_edit.setClearButtonEnabled(True)
        self.find_edit.textChanged.connect(self.update_matches)
        self.find_edit.returnPressed.connect(lambda: self.find(True))
        self.count = QLabel("")
        self.count.setObjectName("muted")
        self.count.setMinimumWidth(70)
        self.case = self._toggle("Aa", "Match case")
        self.word = self._toggle("ab", "Whole word")
        self.regex = self._toggle(".*", "Regular expression")
        prev_btn = self._button("up", "Previous match (Shift+F3)", lambda: self.find(False))
        next_btn = self._button("down", "Next match (F3)", lambda: self.find(True))
        self.replace_toggle = self._toggle("⇄", "Show replace")
        self.replace_toggle.toggled.connect(self._show_replace)
        close_btn = self._button("close", "Close (Esc)", self.close_bar)
        row.addWidget(self.find_edit, 1)
        for w in (self.count, self.case, self.word, self.regex, prev_btn, next_btn, self.replace_toggle, close_btn):
            row.addWidget(w)
        outer.addLayout(row)

        self.replace_row = QWidget()
        rrow = QHBoxLayout(self.replace_row)
        rrow.setContentsMargins(0, 0, 0, 0)
        rrow.setSpacing(4)
        self.replace_edit = QLineEdit(placeholderText="Replace")
        self.replace_edit.returnPressed.connect(self.replace_one)
        rb = QToolButton(text="Replace")
        rb.clicked.connect(self.replace_one)
        rab = QToolButton(text="Replace all")
        rab.clicked.connect(self.replace_all)
        rrow.addWidget(self.replace_edit, 1)
        rrow.addWidget(rb)
        rrow.addWidget(rab)
        outer.addWidget(self.replace_row)
        self.replace_row.hide()
        for t in (self.case, self.word, self.regex):
            t.toggled.connect(self.update_matches)
        self.hide()

    def _toggle(self, text, tip):
        b = QToolButton(text=text)
        b.setCheckable(True)
        b.setToolTip(tip)
        b.setFixedWidth(30)
        return b

    def _button(self, ic, tip, slot):
        b = QToolButton()
        b.setIcon(icon(ic))
        b.setToolTip(tip)
        b.clicked.connect(slot)
        return b

    def _show_replace(self, on):
        self.replace_row.setVisible(on)

    def show_bar(self, replace=False):
        sel = self.editor.textCursor().selectedText()
        if sel and " " not in sel:
            self.find_edit.setText(sel)
        self.replace_toggle.setChecked(replace)
        self.show()
        (self.replace_edit if replace and self.find_edit.text() else self.find_edit).setFocus()
        self.find_edit.selectAll()
        self.update_matches()

    def close_bar(self):
        self.hide()
        self.editor.search_selections = []
        self.editor.refresh_selections()
        self.editor.setFocus()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.close_bar()
            return
        super().keyPressEvent(e)

    def pattern(self):
        text = self.find_edit.text()
        if not text:
            return None
        pat = text if self.regex.isChecked() else re.escape(text)
        if self.word.isChecked():
            pat = rf"\b{pat}\b"
        try:
            return re.compile(pat, 0 if self.case.isChecked() else re.IGNORECASE)
        except re.error:
            return None

    def _qregex(self, pat):
        rx = QRegularExpression(pat.pattern)
        if pat.flags & re.IGNORECASE:
            rx.setPatternOptions(QRegularExpression.PatternOption.CaseInsensitiveOption)
        return rx

    def update_matches(self, *_):
        pat = self.pattern()
        self.editor.search_selections = []
        if not pat:
            self.count.setText("No results" if self.find_edit.text() else "")
            self.editor.refresh_selections()
            return
        fmt = QTextCharFormat()
        fmt.setBackground(QColor(255, 203, 107, 70))
        text = self.editor.toPlainText()
        sels = []
        for i, m in enumerate(pat.finditer(text)):
            if i >= 3000 or m.end() == m.start():
                break
            c = QTextCursor(self.editor.document())
            c.setPosition(m.start())
            c.setPosition(m.end(), QTextCursor.MoveMode.KeepAnchor)
            sels.append(self.editor._sel(c, fmt))
        self.editor.search_selections = sels
        self.editor.refresh_selections()
        self._update_count(len(sels))

    def _update_count(self, total=None):
        if total is None:
            total = len(self.editor.search_selections)
        if not total:
            self.count.setText("No results")
            return
        pos = self.editor.textCursor().selectionStart()
        idx = next((i + 1 for i, s in enumerate(self.editor.search_selections) if s.cursor.selectionStart() == pos), None)
        self.count.setText(f"{idx} of {total}" if idx else f"{total} found")

    def find(self, forward=True):
        pat = self.pattern()
        if not pat:
            return
        doc = self.editor.document()
        rx = self._qregex(pat)
        cur = self.editor.textCursor()
        flags = QTextDocument.FindFlag(0) if forward else QTextDocument.FindFlag.FindBackward
        found = doc.find(rx, cur, flags)
        if found.isNull():
            start = QTextCursor(doc)
            if not forward:
                start.movePosition(QTextCursor.MoveOperation.End)
            found = doc.find(rx, start, flags)
        if not found.isNull():
            self.editor.setTextCursor(found)
            self.editor.centerCursor()
        self._update_count()

    def replace_one(self):
        pat = self.pattern()
        if not pat:
            return
        cur = self.editor.textCursor()
        sel = cur.selectedText()
        if sel and pat.fullmatch(sel):
            repl = self.replace_edit.text()
            new = pat.sub(repl if self.regex.isChecked() else repl.replace("\\", "\\\\"), sel, count=1)
            cur.insertText(new)
        self.find(True)
        self.update_matches()

    def replace_all(self):
        pat = self.pattern()
        if not pat:
            return
        text = self.editor.toPlainText()
        repl = self.replace_edit.text()
        new, n = pat.subn(repl if self.regex.isChecked() else repl.replace("\\", "\\\\"), text)
        if n:
            cur = self.editor.textCursor()
            cur.beginEditBlock()
            cur.select(QTextCursor.SelectionType.Document)
            cur.insertText(new)
            cur.endEditBlock()
        self.count.setText(f"Replaced {n}")
        self.editor.search_selections = []
        self.editor.refresh_selections()


class EditorTab(QWidget):
    """A tab page: find bar on top of a code editor."""

    def __init__(self, settings, path=None, interpreter_getter=None, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.editor = CodeEditor(settings, path, self, interpreter_getter=interpreter_getter)
        self.find_bar = FindBar(self.editor, self)
        lay.addWidget(self.find_bar)
        lay.addWidget(self.editor, 1)
