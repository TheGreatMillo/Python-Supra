"""The Problems tab: every mistake the spotter found in the current file. Click one to jump to it."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from . import mistakes
from .theme import C

_DOTS = {}


def dot_icon(severity):
    if severity not in _DOTS:
        color = {mistakes.ERROR: C["red"], mistakes.WARNING: C["yellow"]}.get(severity, C["muted"])
        pm = QPixmap(14, 14)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        if severity == mistakes.HINT:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QColor(color))
        p.drawEllipse(3, 3, 8, 8)
        p.end()
        _DOTS[severity] = QIcon(pm)
    return _DOTS[severity]


class ProblemsPanel(QWidget):
    openLocation = Signal(int, int)       # line (1-based), column (0-based)
    countChanged = Signal(int)            # errors + warnings

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        bar = QFrame()
        bar.setObjectName("panelHeader")
        h = QHBoxLayout(bar)
        h.setContentsMargins(10, 4, 10, 4)
        self.title = QLabel("Problems")
        self.title.setObjectName("muted")
        h.addWidget(self.title, 1)
        tip = QLabel("Hover an underline for details  ·  Ctrl+. quick-fixes it")
        tip.setObjectName("muted")
        h.addWidget(tip)
        lay.addWidget(bar)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(2)
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setWordWrap(False)
        self.tree.itemClicked.connect(self._clicked)
        self.tree.itemActivated.connect(self._clicked)
        lay.addWidget(self.tree, 1)
        self.empty = QLabel("No problems found in this file.")
        self.empty.setObjectName("muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.empty, 1)
        self.show_problems([], "")

    def show_problems(self, problems, name):
        self.tree.clear()
        serious = [p for p in problems if p.severity != mistakes.HINT]
        for p in problems:
            item = QTreeWidgetItem([f"Ln {p.line}", p.message + (f"   (Ctrl+. → {p.fix[0]})" if p.fix else "")])
            item.setIcon(0, dot_icon(p.severity))
            item.setToolTip(1, p.message + (f"\n\nPython says: {p.detail}" if p.detail else ""))
            item.setData(0, Qt.ItemDataRole.UserRole, (p.line, p.col))
            if p.severity == mistakes.HINT:
                item.setForeground(1, QColor(C["text_dim"]))
            self.tree.addTopLevelItem(item)
        self.tree.resizeColumnToContents(0)
        self.tree.setVisible(bool(problems))
        self.empty.setVisible(not problems)
        self.empty.setText(f"No problems found in {name}." if name else "Open a Python file to check it for mistakes.")
        self.title.setText(f"{name}: " + (mistakes.summary(problems) or "no errors or warnings") if name
                           else "Problems")
        self.countChanged.emit(len(serious))

    def _clicked(self, item, _col=0):
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if data:
            self.openLocation.emit(*data)
