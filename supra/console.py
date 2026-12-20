"""Run console: process runner, colourised output (ANSI aware), clickable tracebacks, stdin input, Python shell."""
import codecs
import os
import re

import time

from PySide6.QtCore import QCoreApplication, QObject, QProcess, QProcessEnvironment, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QKeyEvent, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
                               QToolButton, QVBoxLayout, QWidget)

from .icons import icon
from .theme import C, mono_font

TB_FILE = re.compile(r'File "(.+?)", line (\d+)')
MISSING = re.compile(r"ModuleNotFoundError: No module named '([\w.]+)'")
ANSI = re.compile(r"\x1b\[([0-9;?]*)([A-Za-z])")

# A program that prints nonstop (e.g. an endless loop) can produce tens of MB a second. Everything it prints is
# read right away, but only what a person could still scroll back to is kept, so memory stays small and the IDE
# (and the rest of Windows) stays responsive.
FLUSH_MS = 30                 # how often new output is drawn
DRAW_CHUNK = 128 * 1024       # most characters drawn per tick (the rest waits for the next tick)
MAX_PENDING = 1024 * 1024     # most characters waiting to be drawn; older ones are skipped
MAX_LINE = 4000               # a longer line is wrapped, so old output can be dropped line by line
MAX_DOC_CHARS = 3_000_000     # most characters kept in the console
MAX_ERR_CHARS = 200_000       # stderr kept for "Fix error"

ANSI_COLORS = {
    30: C["muted"], 31: C["red"], 32: C["green"], 33: C["yellow"], 34: C["accent"], 35: C["purple"], 36: C["cyan"],
    37: C["text"],
    90: "#8a919c", 91: "#ff8a8a", 92: "#a5e8b0", 93: "#ffe08a", 94: "#8cc4ff", 95: "#ddb6f5", 96: "#b3ecff", 97: "#ffffff",
}
KIND_COLORS = {"out": C["text"], "err": C["err_text"], "fail": C["err_text"], "sys": C["muted"], "input": C["green"], "ok": C["green"],
               "warn": C["yellow"], "prompt": C["accent"], "info": C["accent"]}


def _xterm256(n):
    if n < 16:
        base = [30, 31, 32, 33, 34, 35, 36, 37, 90, 91, 92, 93, 94, 95, 96, 97][n]
        return ANSI_COLORS[base]
    if n < 232:
        n -= 16
        r, g, b = n // 36, (n // 6) % 6, n % 6
        conv = lambda v: 0 if v == 0 else 55 + v * 40
        return "#%02x%02x%02x" % (conv(r), conv(g), conv(b))
    v = 8 + (n - 232) * 10
    return "#%02x%02x%02x" % (v, v, v)


class ProcessRunner(QObject):
    output = Signal(str, str)      # text, kind ("out" / "err" / "sys")
    started = Signal()
    finished = Signal(int)
    flooding = Signal()            # once per run: output came faster than it can be shown

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc = None
        self._pending = []         # [kind, text] waiting to be drawn, oldest first
        self._pending_size = 0
        self._skipped = 0          # characters skipped since the last notice
        self._skipped_total = 0
        self._last_notice = 0.0
        self._stopping = False     # Stop / restart: the backlog isn't worth drawing
        self._flush_timer = QTimer(self, singleShot=True, interval=FLUSH_MS)
        self._flush_timer.timeout.connect(self._flush)

    def is_running(self):
        return self.proc is not None and self.proc.state() != QProcess.ProcessState.NotRunning

    def start(self, program, args, cwd=None, env_extra=None):
        if self.is_running():
            self.kill()
        self._drain(backlog=False)
        self._stopping = False
        self._skipped = self._skipped_total = 0
        self._last_notice = 0.0
        self.proc = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONUNBUFFERED", "1")
        env.insert("PYTHONIOENCODING", "utf-8")
        for k, v in (env_extra or {}).items():
            env.insert(k, v)
        self.proc.setProcessEnvironment(env)
        if cwd:
            self.proc.setWorkingDirectory(cwd)
        proc = self.proc
        dec_out = codecs.getincrementaldecoder("utf-8")("replace")
        dec_err = codecs.getincrementaldecoder("utf-8")("replace")
        proc.readyReadStandardOutput.connect(lambda: self._read(proc, dec_out, "out"))
        proc.readyReadStandardError.connect(lambda: self._read(proc, dec_err, "err"))
        proc.started.connect(self.started)
        proc.finished.connect(lambda code, status: self._finished(proc, dec_out, dec_err, code, status))
        proc.errorOccurred.connect(lambda err: self._error(proc, err))
        proc.start(program, args)

    def _read(self, proc, decoder, kind):
        """Take everything the program has printed so far (so nothing piles up inside Qt), but keep only
        the newest part when it's more than can be shown."""
        data = bytes(proc.readAllStandardOutput() if kind == "out" else proc.readAllStandardError())
        if not data:
            return
        if len(data) > MAX_PENDING:
            self._count_skipped(len(data) - MAX_PENDING)
            data = data[-MAX_PENDING:]
            decoder.reset()
        text = decoder.decode(data)
        if not text:
            return
        if self._pending and self._pending[-1][0] == kind:
            self._pending[-1][1] += text
        else:
            self._pending.append([kind, text])
        self._pending_size += len(text)
        if self._pending_size > MAX_PENDING:
            self._trim(MAX_PENDING)
        if not self._flush_timer.isActive():
            self._flush_timer.start()

    def _count_skipped(self, n):
        if n > 0:
            if not self._skipped_total:
                self.flooding.emit()
            self._skipped += n
            self._skipped_total += n

    def _trim(self, keep):
        """Drop the oldest waiting output so at most `keep` characters remain (starting at a new line)."""
        drop = self._pending_size - keep
        while drop > 0 and self._pending:
            kind, text = self._pending[0]
            if len(text) <= drop:
                self._pending.pop(0)
                drop -= len(text)
                self._pending_size -= len(text)
                self._count_skipped(len(text))
                continue
            cut = drop
            nl = text.find("\n", cut)
            if nl != -1 and nl - cut < 2000:
                cut = nl + 1
            self._pending[0][1] = text[cut:]
            self._pending_size -= cut
            self._count_skipped(cut)
            drop = 0
            if not self._pending[0][1]:
                self._pending.pop(0)

    def _flush(self, everything=False):
        """Draw up to DRAW_CHUNK characters of waiting output (all of it when the program has ended)."""
        now = time.monotonic()
        if self._skipped and (everything or now - self._last_notice >= 1.0):
            self.output.emit(f"… {_size(self._skipped)} of output skipped: your program is printing faster than "
                             f"it can be shown. Stuck in an endless loop? Press Stop (Shift+F5) …\n", "warn")
            self._skipped = 0
            self._last_notice = now
        budget = self._pending_size if everything else DRAW_CHUNK
        while self._pending and budget > 0:
            kind, text = self._pending[0]
            if len(text) <= budget:
                self._pending.pop(0)
            else:
                nl = text.rfind("\n", 0, budget)
                cut = nl + 1 if nl > 0 else budget
                self._pending[0][1] = text[cut:]
                text = text[:cut]
            budget -= len(text)
            self._pending_size -= len(text)
            self.output.emit(text, kind)
        if self._pending or self._skipped:
            self._flush_timer.start()

    def _drain(self, backlog=True):
        """Show what's still waiting before the run's end is reported. A program that ended by itself gets
        all of it (already capped at MAX_PENDING); after Stop or a restart only the newest part is shown."""
        self._flush_timer.stop()
        if not backlog and self._pending_size > DRAW_CHUNK * 2:
            self._trim(DRAW_CHUNK * 2)
        self._flush(everything=True)

    def _release(self, proc):
        if proc is self.proc:
            self.proc = None
        proc.deleteLater()

    def _finished(self, proc, dec_out, dec_err, code, status):
        self._read(proc, dec_out, "out")
        self._read(proc, dec_err, "err")
        self._drain(backlog=not self._stopping)
        if status == QProcess.ExitStatus.CrashExit and code == 0:
            code = -1
        self._release(proc)
        self.finished.emit(code)

    def _error(self, proc, err):
        if err == QProcess.ProcessError.FailedToStart:
            self.output.emit(f"Couldn't start '{proc.program()}'. Check the Python interpreter in Settings.\n", "err")
            self._release(proc)
            self.finished.emit(-1)

    def write(self, text):
        if self.is_running():
            self.proc.write(text.encode("utf-8"))

    def kill(self):
        if self.is_running():
            self._stopping = True
            proc = self.proc
            proc.kill()
            proc.waitForFinished(2000)


def _size(n):
    return f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{n / 1e3:.0f} KB" if n >= 1e3 else f"{n} characters"


class ConsoleView(QPlainTextEdit):
    openLocation = Signal(str, int)
    missingModule = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("console")
        self.setReadOnly(True)
        self.setFont(mono_font(10))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setMaximumBlockCount(20000)
        self.setUndoRedoEnabled(False)
        self.document().setDocumentMargin(8)
        self.viewport().setMouseTracking(True)
        self.repl_mode = False
        self._ansi_fmt = {}
        self._pending_cr = False
        self._reported_missing = set()
        self.err_text = []
        self._err_size = 0
        self.forward_to = None      # the stdin line edit: typing in the console goes there, like a terminal

    def keyPressEvent(self, e):
        mods = e.modifiers()
        ctrl_or_alt = bool(mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier))
        typing = (e.text() and e.text().isprintable()) or e.key() in (
            Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Backspace, Qt.Key.Key_Up, Qt.Key.Key_Down)
        if self.forward_to is not None and typing and not ctrl_or_alt:
            self.forward_to.setFocus()
            QCoreApplication.sendEvent(self.forward_to, QKeyEvent(e.type(), e.key(), mods, e.text()))
            return
        super().keyPressEvent(e)

    def clear_console(self):
        self.clear()
        self.err_text = []
        self._err_size = 0
        self._reported_missing.clear()
        self._pending_cr = False

    def _fmt(self, kind):
        f = QTextCharFormat()
        f.setForeground(QColor(KIND_COLORS.get(kind, C["text"])))
        if kind in ("sys", "prompt"):
            f.setFontItalic(kind == "sys")
        return f

    def append(self, text, kind="out"):
        if not text:
            return
        sb = self.verticalScrollBar()
        at_bottom = sb.value() >= sb.maximum() - 4
        cur = self.textCursor()
        cur.movePosition(QTextCursor.MoveOperation.End)
        start_block = cur.block().blockNumber()

        if kind == "err":
            self.err_text.append(text)
            self._err_size += len(text)
            if self._err_size > MAX_ERR_CHARS * 2:
                kept = "".join(self.err_text)[-MAX_ERR_CHARS:]
                self.err_text, self._err_size = [kept], len(kept)
            for m in MISSING.finditer(text):
                name = m.group(1).split(".")[0]
                if name not in self._reported_missing:
                    self._reported_missing.add(name)
                    self.missingModule.emit(name)

        prompt_tail = ""
        if self.repl_mode and kind == "err":
            m = re.search(r"((?:>>> |\.\.\. )+)$", text)
            if m:
                prompt_tail = m.group(1)[-4:]
                text = text[:m.start()]

        text = text.replace("\r\n", "\n")
        if len(text) > MAX_LINE or cur.block().length() > MAX_LINE:
            text = self._wrap_long_lines(text, cur.block().length())
        base = self._fmt(kind)
        self._insert_ansi(cur, text, base, kind)
        if prompt_tail:
            cur.insertText(prompt_tail, self._fmt("prompt"))
        self._linkify(start_block)
        self._limit_size()
        if at_bottom:
            sb.setValue(sb.maximum())

    @staticmethod
    def _wrap_long_lines(text, current_len):
        """Break lines longer than MAX_LINE so the console can drop old output line by line."""
        out, run = [], current_len
        for piece in re.split(r"(\n)", text):
            if piece == "\n":
                out.append(piece)
                run = 0
                continue
            while run + len(piece) > MAX_LINE:
                take = max(0, MAX_LINE - run)
                out.append(piece[:take] + "\n")
                piece = piece[take:]
                run = 0
            out.append(piece)
            run += len(piece)
        return "".join(out)

    def _limit_size(self):
        doc = self.document()
        if doc.characterCount() <= MAX_DOC_CHARS:
            return
        block = doc.findBlock(doc.characterCount() - MAX_DOC_CHARS * 3 // 4)   # trim a quarter at once
        if block.isValid() and block.position() > 0:
            c = QTextCursor(doc)
            c.setPosition(0)
            c.setPosition(block.position(), QTextCursor.MoveMode.KeepAnchor)
            c.removeSelectedText()

    def _insert_ansi(self, cur, text, base, kind):
        fmt = QTextCharFormat(self._ansi_fmt.get(kind, base))
        pos = 0
        segments = []
        for m in ANSI.finditer(text):
            segments.append(("t", text[pos:m.start()]))
            if m.group(2) == "m":
                segments.append(("m", m.group(1)))
            pos = m.end()
        segments.append(("t", text[pos:]))
        for typ, val in segments:
            if typ == "m":
                fmt = self._apply_sgr(fmt, base, val)
                continue
            # carriage-return handling (progress bars): overwrite the current line
            parts = val.split("\r")
            if self._pending_cr and parts[0].startswith("\n"):
                self._pending_cr = False
            for i, part in enumerate(parts):
                if i > 0 or self._pending_cr:
                    if part or i < len(parts) - 1:
                        cur.movePosition(QTextCursor.MoveOperation.StartOfBlock, QTextCursor.MoveMode.KeepAnchor)
                        cur.removeSelectedText()
                        self._pending_cr = False
                if part:
                    cur.insertText(part, fmt)
            if val.endswith("\r"):
                self._pending_cr = True
        self._ansi_fmt[kind] = fmt

    def _apply_sgr(self, fmt, base, params):
        codes = [int(p) if p.isdigit() else 0 for p in params.split(";")] if params else [0]
        f = QTextCharFormat(fmt)
        i = 0
        while i < len(codes):
            c = codes[i]
            if c == 0:
                f = QTextCharFormat(base)
            elif c == 1:
                f.setFontWeight(QFont.Weight.Bold)
            elif c == 3:
                f.setFontItalic(True)
            elif c == 4:
                f.setFontUnderline(True)
            elif c == 22:
                f.setFontWeight(QFont.Weight.Normal)
            elif c == 23:
                f.setFontItalic(False)
            elif c == 24:
                f.setFontUnderline(False)
            elif c == 39:
                f.setForeground(base.foreground())
            elif c in ANSI_COLORS:
                f.setForeground(QColor(ANSI_COLORS[c]))
            elif 40 <= c <= 47 or 100 <= c <= 107:
                f.setBackground(QColor(ANSI_COLORS[c - 10]))
            elif c == 49:
                f.clearBackground()
            elif c in (38, 48) and i + 1 < len(codes):
                color = None
                if codes[i + 1] == 5 and i + 2 < len(codes):
                    color = _xterm256(codes[i + 2])
                    i += 2
                elif codes[i + 1] == 2 and i + 4 < len(codes):
                    color = "#%02x%02x%02x" % tuple(max(0, min(255, v)) for v in codes[i + 2:i + 5])
                    i += 4
                if color:
                    (f.setForeground if c == 38 else f.setBackground)(QColor(color))
            i += 1
        return f

    def _linkify(self, start_block):
        doc = self.document()
        block = doc.findBlockByNumber(max(0, start_block))
        link = QTextCharFormat()
        link.setForeground(QColor(C["accent"]))
        link.setFontUnderline(True)
        while block.isValid():
            for m in TB_FILE.finditer(block.text()):
                c = QTextCursor(block)
                c.setPosition(block.position() + m.start())
                c.setPosition(block.position() + m.end(), QTextCursor.MoveMode.KeepAnchor)
                c.mergeCharFormat(link)
            block = block.next()

    def _link_at(self, pos):
        cur = self.cursorForPosition(pos)
        text = cur.block().text()
        col = cur.positionInBlock()
        for m in TB_FILE.finditer(text):
            if m.start() <= col <= m.end():
                return m.group(1), int(m.group(2))
        return None

    def mouseMoveEvent(self, e):
        link = self._link_at(e.position().toPoint())
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if link else Qt.CursorShape.IBeamCursor)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        if e.button() == Qt.MouseButton.LeftButton and not self.textCursor().hasSelection():
            link = self._link_at(e.position().toPoint())
            if link and os.path.exists(link[0]):
                self.openLocation.emit(*link)

    def last_traceback(self):
        text = "".join(self.err_text)
        idx = text.rfind("Traceback (most recent call last)")
        if idx >= 0:
            return text[idx:].strip()
        lines = [l for l in text.strip().splitlines() if l.strip()]
        return "\n".join(lines[-15:])


class HistoryLineEdit(QLineEdit):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.history, self.pos = [], 0

    def push(self, text):
        if text and (not self.history or self.history[-1] != text):
            self.history.append(text)
        self.pos = len(self.history)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Up and self.history:
            self.pos = max(0, self.pos - 1)
            self.setText(self.history[self.pos])
            return
        if e.key() == Qt.Key.Key_Down and self.history:
            self.pos = min(len(self.history), self.pos + 1)
            self.setText(self.history[self.pos] if self.pos < len(self.history) else "")
            return
        super().keyPressEvent(e)


class ConsolePanel(QWidget):
    """Console view + header (status/stop/clear) + stdin row, bound to a ProcessRunner."""
    stopRequested = Signal()

    def __init__(self, title, placeholder, repl=False, parent=None, active_placeholder=None):
        super().__init__(parent)
        self.runner = ProcessRunner(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        bar = QFrame()
        bar.setObjectName("panelHeader")
        h = QHBoxLayout(bar)
        h.setContentsMargins(10, 2, 4, 2)
        h.setSpacing(2)
        self.status = QLabel(title)
        self.status.setObjectName("muted")
        h.addWidget(self.status, 1)
        self.extra_buttons = h
        self.stop_btn = QToolButton()
        self.stop_btn.setIcon(icon("stop", "red"))
        self.stop_btn.setToolTip("Stop")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stopRequested.emit)
        clear_btn = QToolButton()
        clear_btn.setIcon(icon("clear"))
        clear_btn.setToolTip("Clear")
        clear_btn.clicked.connect(lambda: self.view.clear_console())
        h.addWidget(self.stop_btn)
        h.addWidget(clear_btn)
        lay.addWidget(bar)

        self.view = ConsoleView()
        self.view.repl_mode = repl
        lay.addWidget(self.view, 1)

        row = QFrame()
        row.setObjectName("panelHeader")
        r = QHBoxLayout(row)
        r.setContentsMargins(8, 4, 8, 4)
        self.prompt_arrow = QLabel("›")
        self.idle_placeholder = placeholder
        self.active_placeholder = active_placeholder or placeholder
        self.input = HistoryLineEdit(placeholderText=placeholder)
        self.input.setFont(mono_font(10))
        self.input.returnPressed.connect(self._send)
        r.addWidget(self.prompt_arrow)
        r.addWidget(self.input, 1)
        lay.addWidget(row)

        self.view.forward_to = self.input
        self.runner.output.connect(self.view.append)
        self.set_running(False)

    def _send(self):
        text = self.input.text()
        self.input.push(text)
        self.input.clear()
        if not self.runner.is_running():
            self.view.append("(no program is running — press F5 to run)\n", "sys")
            return
        self.view.append(text + "\n", "input")
        self.runner.write(text + "\n")

    def set_running(self, running, label=None):
        self.stop_btn.setEnabled(running)
        if label:
            self.status.setText(label)
        # Make it obvious where to type while a program is running (e.g. waiting for input()).
        self.input.setProperty("active", bool(running))
        self.input.setPlaceholderText(self.active_placeholder if running else self.idle_placeholder)
        self.input.style().unpolish(self.input)
        self.input.style().polish(self.input)
        self.prompt_arrow.setStyleSheet(
            f"color:{C['green'] if running else C['muted']}; font-size: 16px; font-weight: 700;")
