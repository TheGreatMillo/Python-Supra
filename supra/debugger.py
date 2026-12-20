"""IDE side of the debugger: socket session + the Debug panel (variables, watch, call stack, breakpoints)."""
import json
import os

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtNetwork import QHostAddress, QTcpServer
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QSplitter, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, QMenu)

from .icons import icon
from .theme import C, SYNTAX, mono_font

RUNNER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "debug_runner.py")


class DebugSession(QObject):
    """Owns the TCP server that the debug runner connects back to."""
    connected = Signal(str)          # python version
    paused = Signal(dict)
    variables = Signal(dict)
    evalResult = Signal(dict)
    resumed = Signal()
    exited = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.server = QTcpServer(self)
        self.server.newConnection.connect(self._on_connection)
        self.sock = None
        self._buf = b""
        self.init_payload = {}
        self.active = False
        self.is_paused = False

    def listen(self):
        if not self.server.isListening():
            self.server.listen(QHostAddress.SpecialAddress.LocalHost, 0)
        return self.server.serverPort()

    def begin(self, breakpoints, watches, stop_on_entry=False):
        self.close_socket()
        self.init_payload = {"cmd": "init", "breakpoints": breakpoints, "watches": watches,
                             "stopOnEntry": stop_on_entry}
        self.active = True
        self.is_paused = False
        return self.listen()

    def runner_args(self, port, script, args=()):
        return ["-u", RUNNER, str(port), script, *args]

    def _on_connection(self):
        sock = self.server.nextPendingConnection()
        if self.sock is not None or not self.active:
            sock.close()
            return
        self.sock = sock
        self._buf = b""
        sock.readyRead.connect(self._read)
        sock.disconnected.connect(self._disconnected)

    def _read(self):
        self._buf += bytes(self.sock.readAll())
        while b"\n" in self._buf:
            line, self._buf = self._buf.split(b"\n", 1)
            try:
                msg = json.loads(line.decode("utf-8"))
            except ValueError:
                continue
            self._handle(msg)

    def _handle(self, msg):
        ev = msg.get("event")
        if ev == "hello":
            self.send(self.init_payload)
            self.connected.emit(msg.get("python", ""))
        elif ev == "paused":
            self.is_paused = True
            self.paused.emit(msg)
        elif ev == "variables":
            self.variables.emit(msg)
        elif ev == "evalResult":
            self.evalResult.emit(msg)
        elif ev == "running":
            self.is_paused = False
            self.resumed.emit()
        elif ev == "exited":
            self.is_paused = False
            self.exited.emit(int(msg.get("code", 0)))

    def _disconnected(self):
        self.sock = None
        self.is_paused = False

    def send(self, obj):
        if self.sock is not None:
            self.sock.write((json.dumps(obj) + "\n").encode("utf-8"))
            self.sock.flush()

    def command(self, cmd, **kw):
        if cmd in ("continue", "step", "next", "out"):
            self.is_paused = False
        self.send({"cmd": cmd, **kw})

    def close_socket(self):
        if self.sock is not None:
            try:
                self.sock.disconnected.disconnect(self._disconnected)
            except (RuntimeError, TypeError):
                pass
            self.sock.abort()
            self.sock = None

    def end(self):
        self.active = False
        self.is_paused = False
        self.close_socket()


class DebugPanel(QWidget):
    action = Signal(str)              # continue / pause / step / next / out / stop / restart / start
    frameSelected = Signal(int)
    watchesChanged = Signal(list)
    evaluate = Signal(str)
    openLocation = Signal(str, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        bar = QFrame()
        bar.setObjectName("panelHeader")
        h = QHBoxLayout(bar)
        h.setContentsMargins(6, 3, 6, 3)
        h.setSpacing(1)
        self.buttons = {}
        for key, ic, color, tip in (
            ("start", "debug", "green", "Start debugging (F6)"),
            ("continue", "continue", "green", "Continue (F8)"),
            ("pause", "pause", "yellow", "Pause"),
            ("next", "step_over", "accent", "Step over (F10)"),
            ("step", "step_into", "accent", "Step into (F11)"),
            ("out", "step_out", "accent", "Step out (Shift+F11)"),
            ("restart", "restart", "green", "Restart"),
            ("stop", "stop", "red", "Stop (Shift+F5)"),
        ):
            b = QToolButton()
            b.setIcon(icon(ic, color))
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, k=key: self.action.emit(k))
            h.addWidget(b)
            self.buttons[key] = b
        h.addStretch(1)
        lay.addWidget(bar)

        self.status = QLabel("Not debugging. Set breakpoints by clicking left of a line number, then press F6.")
        self.status.setWordWrap(True)
        self.status.setContentsMargins(10, 8, 10, 8)
        self.status.setObjectName("muted")
        lay.addWidget(self.status)

        split = QSplitter(Qt.Orientation.Vertical)
        split.setHandleWidth(1)
        lay.addWidget(split, 1)

        # Variables
        self.vars = self._tree(["Name", "Value", "Type"])
        split.addWidget(self._section("VARIABLES", self.vars))

        # Watch
        watch_box = QWidget()
        wl = QVBoxLayout(watch_box)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(0)
        self.watch = self._tree(["Expression", "Value"])
        self.watch.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.watch.customContextMenuRequested.connect(self._watch_menu)
        self.watch_input = QLineEdit(placeholderText="+ Add watch expression (Enter)")
        self.watch_input.returnPressed.connect(self._add_watch)
        self.watch_input.setStyleSheet("border-radius:0; border-left:none; border-right:none;")
        wl.addWidget(self.watch, 1)
        wl.addWidget(self.watch_input)
        split.addWidget(self._section("WATCH", watch_box))

        # Call stack
        self.stack = QListWidget()
        self.stack.setFont(mono_font(9))
        self.stack.currentRowChanged.connect(self._stack_clicked)
        split.addWidget(self._section("CALL STACK", self.stack))

        # Breakpoints
        self.bps = QListWidget()
        self.bps.setFont(mono_font(9))
        self.bps.itemDoubleClicked.connect(self._bp_clicked)
        split.addWidget(self._section("BREAKPOINTS", self.bps))
        split.setSizes([320, 140, 140, 110])

        row = QFrame()
        row.setObjectName("panelHeader")
        r = QHBoxLayout(row)
        r.setContentsMargins(6, 4, 6, 4)
        self.eval_input = QLineEdit(placeholderText="Evaluate in paused frame, e.g. player.x * 2")
        self.eval_input.setFont(mono_font(9))
        self.eval_input.returnPressed.connect(self._eval)
        r.addWidget(self.eval_input)
        lay.addWidget(row)

        self.watches: list[str] = []
        self._suppress_stack = False
        self.set_state("idle")

    def _tree(self, headers):
        t = QTreeWidget()
        t.setHeaderLabels(headers)
        t.setColumnCount(len(headers))
        t.setFont(mono_font(9))
        t.setRootIsDecorated(True)
        t.setUniformRowHeights(True)
        t.setAlternatingRowColors(False)
        t.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        hdr = t.header()
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        if len(headers) > 2:
            hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        t.setColumnWidth(0, 110)
        return t

    def _section(self, title, widget):
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        lab = QLabel(title)
        lab.setObjectName("sectionTitle")
        lab.setContentsMargins(10, 6, 10, 4)
        lab.setStyleSheet(f"font-size: 8pt; border-top: 1px solid {C['border']};")
        v.addWidget(lab)
        v.addWidget(widget, 1)
        return box

    # ------------------------------------------------------------------ state
    def set_state(self, state):
        """idle | running | paused"""
        self.state = state
        b = self.buttons
        b["start"].setVisible(state == "idle")
        b["restart"].setVisible(state != "idle")
        b["stop"].setEnabled(state != "idle")
        b["continue"].setEnabled(state == "paused")
        b["pause"].setEnabled(state == "running")
        for k in ("next", "step", "out"):
            b[k].setEnabled(state == "paused")
        self.eval_input.setEnabled(state == "paused")
        if state == "running":
            self.status.setText("Running… (breakpoints are live — click a line number gutter to add one)")
            self.status.setStyleSheet(f"color: {C['green']};")
            self.vars.setEnabled(False)
        elif state == "idle":
            self.status.setStyleSheet("")
            self.vars.setEnabled(True)
        else:
            self.vars.setEnabled(True)

    def show_paused(self, msg):
        self.set_state("paused")
        reason = msg.get("reason") or "step"
        file = os.path.basename(msg.get("file", ""))
        line = msg.get("line")
        if reason == "exception":
            text = f"⚠ Stopped on exception at {file}:{line}\n{msg.get('exception', '')}"
            self.status.setStyleSheet(f"color: {C['red']};")
        else:
            label = {"breakpoint": "breakpoint", "pause": "pause", "step": "step"}.get(reason, reason)
            text = f"Paused ({label}) at {file}:{line}"
            self.status.setStyleSheet(f"color: {C['yellow']};")
        self.status.setText(text)
        self._fill_stack(msg.get("stack", []), msg.get("frame", 0))
        self.show_variables(msg)

    def _fill_stack(self, stack, current):
        self._suppress_stack = True
        self.stack.clear()
        self._stack_data = stack
        for fr in stack:
            name = fr["name"]
            item = QListWidgetItem(f"{name}   {os.path.basename(fr['file'])}:{fr['line']}")
            item.setToolTip(fr["file"])
            if not fr.get("user"):
                item.setForeground(QColor(C["muted"]))
            self.stack.addItem(item)
        self.stack.setCurrentRow(current)
        self._suppress_stack = False

    def _stack_clicked(self, row):
        if self._suppress_stack or row < 0:
            return
        fr = self._stack_data[row]
        self.frameSelected.emit(row)
        self.openLocation.emit(fr["file"], fr["line"])

    def show_variables(self, msg):
        expanded = {self.vars.topLevelItem(i).text(0) for i in range(self.vars.topLevelItemCount())
                    if self.vars.topLevelItem(i).isExpanded()}
        sub_expanded = set()
        for i in range(self.vars.topLevelItemCount()):
            top = self.vars.topLevelItem(i)
            for j in range(top.childCount()):
                if top.child(j).isExpanded():
                    sub_expanded.add((top.text(0), top.child(j).text(0)))
        self.vars.clear()
        data = msg.get("vars", {})
        groups = [("Locals" if not data.get("module") else "Globals", data.get("locals", []))]
        if data.get("globals"):
            groups.append(("Globals", data["globals"]))
        for gname, items in groups:
            g = QTreeWidgetItem([gname, "", ""])
            g.setForeground(0, QColor(C["text_dim"]))
            f = g.font(0)
            f.setBold(True)
            g.setFont(0, f)
            self.vars.addTopLevelItem(g)
            for var in items:
                it = QTreeWidgetItem([var["name"], var["value"], var["type"]])
                it.setToolTip(1, var["value"])
                it.setForeground(0, QColor(SYNTAX["builtin"][0]))
                it.setForeground(2, QColor(C["muted"]))
                it.setForeground(1, QColor(self._value_color(var["type"])))
                for ch in var.get("children", []):
                    c = QTreeWidgetItem([ch["name"], ch["value"], ch["type"]])
                    c.setToolTip(1, ch["value"])
                    c.setForeground(2, QColor(C["muted"]))
                    c.setForeground(1, QColor(self._value_color(ch["type"])))
                    it.addChild(c)
                g.addChild(it)
                if (gname, var["name"]) in sub_expanded:
                    it.setExpanded(True)
            g.setExpanded(gname != "Globals" or bool(data.get("module")) or gname in expanded)
        self._fill_watches(msg.get("watches", []))

    def _value_color(self, typ):
        if typ in ("int", "float", "complex", "bool"):
            return SYNTAX["number"][0]
        if typ in ("str", "bytes"):
            return SYNTAX["string"][0]
        if typ == "NoneType":
            return SYNTAX["constant"][0]
        return C["text"]

    def _fill_watches(self, results):
        self.watch.clear()
        by_expr = {r["expr"]: r for r in results}
        for expr in self.watches:
            r = by_expr.get(expr)
            if r is None:
                val, color = ("(not paused)" if self.state != "paused" else ""), C["muted"]
            elif "error" in r:
                val, color = r["error"], C["red"]
            else:
                val, color = r["value"], self._value_color(r.get("type", ""))
            it = QTreeWidgetItem([expr, val])
            it.setForeground(0, QColor(C["purple"]))
            it.setForeground(1, QColor(color))
            it.setToolTip(1, val)
            self.watch.addTopLevelItem(it)

    def _add_watch(self):
        expr = self.watch_input.text().strip()
        if expr and expr not in self.watches:
            self.watches.append(expr)
            self.watchesChanged.emit(list(self.watches))
            self._fill_watches([])
        self.watch_input.clear()

    def _watch_menu(self, pos):
        item = self.watch.itemAt(pos)
        if not item:
            return
        m = QMenu(self)
        m.addAction("Remove watch", lambda: self._remove_watch(item.text(0)))
        m.addAction("Remove all watches", lambda: self._remove_watch(None))
        m.exec(self.watch.viewport().mapToGlobal(pos))

    def _remove_watch(self, expr):
        self.watches = [w for w in self.watches if expr is not None and w != expr]
        self.watchesChanged.emit(list(self.watches))
        self._fill_watches([])

    def _eval(self):
        expr = self.eval_input.text().strip()
        if expr:
            self.evaluate.emit(expr)
            self.eval_input.clear()

    def set_breakpoint_list(self, entries):
        """entries: list of (path, line, condition)"""
        self.bps.clear()
        for path, line, cond in entries:
            text = f"● {os.path.basename(path)}:{line}" + (f"   if {cond}" if cond else "")
            it = QListWidgetItem(text)
            it.setData(Qt.ItemDataRole.UserRole, (path, line))
            it.setToolTip(path)
            it.setForeground(QColor(C["err_text"]))
            self.bps.addItem(it)

    def _bp_clicked(self, item):
        path, line = item.data(Qt.ItemDataRole.UserRole)
        self.openLocation.emit(path, line)

    def clear_paused(self):
        self.vars.clear()
        self.stack.clear()
        self._fill_watches([])
