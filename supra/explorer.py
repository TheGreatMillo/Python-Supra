"""File browser panel."""
import os
import subprocess
import sys

from PySide6.QtCore import QDir, QFileInfo, QModelIndex, Qt, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (QAbstractItemView, QFileIconProvider, QFileSystemModel, QFrame, QHBoxLayout,
                               QInputDialog, QLabel, QMenu, QMessageBox, QToolButton, QTreeView, QVBoxLayout,
                               QWidget, QFileDialog)

from .asset_preview import AssetPreview, asset_kind
from .icons import icon

TEXT_EXT = {".py", ".pyw", ".txt", ".md", ".json", ".toml", ".cfg", ".ini", ".csv", ".yml", ".yaml",
            ".html", ".css", ".js", ".xml", ".bat", ".ps1", ".sh", ".gitignore", ".env", ".log", ".rst", ".glsl"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".svg", ".webp"}


class SupraIcons(QFileIconProvider):
    def icon(self, arg):
        if isinstance(arg, QFileInfo):
            if arg.isDir():
                return icon("folder", "folder")
            ext = os.path.splitext(arg.fileName())[1].lower()
            if ext in (".py", ".pyw"):
                return icon("pyfile", "accent")
            if ext in IMAGE_EXT:
                return icon("image", "purple")
            if asset_kind(arg.fileName()) == "sound":
                return icon("volume", "cyan")
            if ext in (".json", ".toml", ".cfg", ".ini", ".yml", ".yaml"):
                return icon("file", "yellow")
            if ext in (".md", ".txt", ".rst"):
                return icon("file", "text_dim")
            return icon("file", "muted")
        return super().icon(arg)


def is_text_file(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in TEXT_EXT or os.path.basename(path).startswith("."):
        return True
    if ext in IMAGE_EXT:
        return False
    try:
        with open(path, "rb") as f:
            chunk = f.read(4096)
        return b"\0" not in chunk
    except OSError:
        return False


class Explorer(QWidget):
    openFile = Signal(str)
    runFile = Signal(str)
    folderChanged = Signal(str)
    fileRenamed = Signal(str, str)
    historyRequested = Signal(str)
    insertAsset = Signal(str, object)    # asset path, sound length (s) or None
    spriteRequested = Signal(str)        # a picture to edit, or a folder to make a new sprite in

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        header = QFrame()
        header.setObjectName("panelHeader")
        h = QHBoxLayout(header)
        h.setContentsMargins(10, 4, 4, 4)
        h.setSpacing(0)
        self.title = QLabel("NO FOLDER")
        self.title.setObjectName("sectionTitle")
        h.addWidget(self.title, 1)
        for ic, tip, slot in (("new_file", "New file", self.new_file), ("new_folder", "New folder", self.new_folder),
                              ("refresh", "Refresh", self.refresh), ("open", "Open folder…", self.choose_folder)):
            b = QToolButton()
            b.setIcon(icon(ic))
            b.setToolTip(tip)
            b.clicked.connect(slot)
            h.addWidget(b)
        lay.addWidget(header)

        self.model = QFileSystemModel(self)
        self.icon_provider = SupraIcons()
        self.model.setIconProvider(self.icon_provider)
        self.model.setReadOnly(False)
        self.model.setFilter(QDir.Filter.AllEntries | QDir.Filter.NoDotAndDotDot)
        self.model.fileRenamed.connect(self._renamed)

        self.tree = QTreeView()
        self.tree.setModel(self.model)
        self.tree.setHeaderHidden(True)
        for col in (1, 2, 3):
            self.tree.hideColumn(col)
        self.tree.setAnimated(True)
        self.tree.setIndentation(14)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.EditKeyPressed)
        self.tree.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.doubleClicked.connect(self._activated)
        self.tree.setUniformRowHeights(True)
        self.tree.selectionModel().currentChanged.connect(self._current_changed)
        lay.addWidget(self.tree, 1)

        self.preview = AssetPreview()
        self.preview.insertRequested.connect(self.insertAsset.emit)
        lay.addWidget(self.preview)

        self.empty = QLabel("Open a folder to browse your project files.")
        self.empty.setObjectName("muted")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setContentsMargins(16, 16, 16, 16)
        lay.addWidget(self.empty)
        self.root = ""
        self.tree.hide()

    # ------------------------------------------------------------------
    def set_root(self, folder):
        if not folder or not os.path.isdir(folder):
            return
        self.root = os.path.abspath(folder)
        idx = self.model.setRootPath(self.root)
        self.tree.setRootIndex(idx)
        self.title.setText(os.path.basename(self.root).upper() or self.root)
        self.title.setToolTip(self.root)
        self.tree.show()
        self.empty.hide()
        self.folderChanged.emit(self.root)

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Open folder", self.root or os.path.expanduser("~"))
        if folder:
            self.set_root(folder)

    def refresh(self):
        if self.root:
            # Re-setting the root makes QFileSystemModel re-read the directory
            self.model.setRootPath("")
            self.set_root(self.root)

    def selected_path(self):
        idx = self.tree.currentIndex()
        return self.model.filePath(idx) if idx.isValid() else None

    def _target_dir(self, path=None):
        path = path or self.selected_path() or self.root
        if not path:
            return None
        return path if os.path.isdir(path) else os.path.dirname(path)

    def _current_changed(self, idx, _prev=None):
        path = self.model.filePath(idx) if idx.isValid() else ""
        if path and asset_kind(path) and os.path.isfile(path):
            self.preview.show_file(path)
        elif self.preview.isVisible() and path and os.path.isfile(path):
            self.preview.close_preview()

    def _activated(self, idx: QModelIndex):
        path = self.model.filePath(idx)
        if os.path.isfile(path):
            if asset_kind(path):
                self.preview.show_file(path)
                if self.preview.play_btn.isVisible():
                    self.preview.toggle_play()
            elif is_text_file(path):
                self.openFile.emit(path)
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _renamed(self, folder, old, new):
        self.fileRenamed.emit(os.path.join(folder, old), os.path.join(folder, new))

    # ------------------------------------------------------------------ actions
    def new_file(self, base=None):
        folder = self._target_dir(base)
        if not folder:
            QMessageBox.information(self, "New file", "Open a folder first.")
            return
        name, ok = QInputDialog.getText(self, "New file", f"File name (in {os.path.basename(folder)}):", text="main.py")
        if not ok or not name.strip():
            return
        path = os.path.join(folder, name.strip())
        if os.path.exists(path):
            QMessageBox.warning(self, "New file", f"{name} already exists.")
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8"):
            pass
        self.openFile.emit(path)

    def new_folder(self, base=None):
        folder = self._target_dir(base)
        if not folder:
            QMessageBox.information(self, "New folder", "Open a folder first.")
            return
        name, ok = QInputDialog.getText(self, "New folder", "Folder name:", text="assets")
        if ok and name.strip():
            try:
                os.makedirs(os.path.join(folder, name.strip()), exist_ok=False)
            except OSError as e:
                QMessageBox.warning(self, "New folder", str(e))

    def rename(self, path):
        old_name = os.path.basename(path)
        name, ok = QInputDialog.getText(self, "Rename", "New name:", text=old_name)
        if not ok or not name.strip() or name == old_name:
            return
        new = os.path.join(os.path.dirname(path), name.strip())
        if os.path.exists(new):
            QMessageBox.warning(self, "Rename", f"{name} already exists.")
            return
        try:
            os.rename(path, new)
            self.fileRenamed.emit(path, new)
        except OSError as e:
            QMessageBox.warning(self, "Rename", str(e))

    def delete(self, path):
        name = os.path.basename(path)
        if QMessageBox.question(self, "Move to Recycle Bin",
                                f"Move '{name}' to the Recycle Bin?") != QMessageBox.StandardButton.Yes:
            return
        from PySide6.QtCore import QFile
        if not QFile.moveToTrash(path):
            QMessageBox.warning(self, "Delete", f"Couldn't move '{name}' to the Recycle Bin.")

    def reveal(self, path):
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))

    def _menu(self, pos):
        idx = self.tree.indexAt(pos)
        path = self.model.filePath(idx) if idx.isValid() else self.root
        if not path:
            return
        m = QMenu(self)
        is_file = os.path.isfile(path)
        if is_file and asset_kind(path):
            m.addAction(icon("image" if asset_kind(path) == "image" else "volume", "accent"), "Preview",
                        lambda: self.preview.show_file(path))
            m.addAction(icon("insert", "accent"), "Insert code for this file",
                        lambda: self.insertAsset.emit(path, None))
            if os.path.splitext(path)[1].lower() in (".png", ".bmp", ".gif"):
                m.addAction(icon("brush", "pink"), "Edit in Pixel Sprite Editor",
                            lambda: self.spriteRequested.emit(path))
            m.addAction(icon("open"), "Open with default app",
                        lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(path)))
            m.addSeparator()
        elif is_file:
            m.addAction(icon("file"), "Open", lambda: self.openFile.emit(path))
            if path.lower().endswith((".py", ".pyw")):
                m.addAction(icon("run", "green"), "Run", lambda: self.runFile.emit(path))
            if is_text_file(path):
                m.addAction(icon("history"), "Show history", lambda: self.historyRequested.emit(path))
            m.addSeparator()
        m.addAction(icon("new_file"), "New file…", lambda: self.new_file(path))
        m.addAction(icon("new_folder"), "New folder…", lambda: self.new_folder(path))
        m.addAction(icon("brush", "pink"), "New pixel sprite…", lambda: self.spriteRequested.emit(self._target_dir(path)))
        m.addSeparator()
        if idx.isValid():
            m.addAction("Rename…", lambda: self.rename(path))
            m.addAction(icon("trash"), "Delete", lambda: self.delete(path))
            m.addSeparator()
        m.addAction(icon("copy"), "Copy path", lambda: QGuiApplication.clipboard().setText(os.path.normpath(path)))
        m.addAction(icon("open"), "Reveal in File Explorer", lambda: self.reveal(path))
        m.exec(self.tree.viewport().mapToGlobal(pos))
