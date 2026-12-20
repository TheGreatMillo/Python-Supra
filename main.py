"""Python Supra — start the IDE.   Usage:  python main.py [file-or-folder ...]"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
FROZEN = getattr(sys, "frozen", False)   # running as PythonSupra.exe


def _fatal(msg):
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, msg, "Python Supra", 0x10)
            return
        except Exception:
            pass
    if sys.stderr:
        print(msg, file=sys.stderr)


def _crash_log_path():
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "PythonSupra" / "crash.log"


def _install_crash_log():
    """Started with pythonw/pyw there is no console, so errors would vanish: write them to crash.log."""
    import traceback

    def hook(exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            import datetime
            path = _crash_log_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"\n--- {datetime.datetime.now():%Y-%m-%d %H:%M:%S} ---\n{text}")
        except Exception:
            pass
        if sys.stderr:
            sys.stderr.write(text)

    sys.excepthook = hook


def build_app(argv):
    """Create the themed QApplication (returns None if PySide6 is missing)."""
    if sys.platform == "win32" and not FROZEN:   # PythonSupra.exe already has its own taskbar identity
        try:  # own taskbar icon instead of Python's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PythonSupra.IDE")
        except Exception:
            pass
    try:
        from PySide6.QtCore import QEvent, QObject, Qt
        from PySide6.QtGui import QColor, QPalette
        from PySide6.QtWidgets import QApplication
    except ImportError:
        _fatal("Python Supra needs PySide6.\n\nInstall it with:\n    python -m pip install -r requirements.txt")
        return None

    from supra import theme as theme_mod
    try:   # the theme and code font must be chosen before any window (or module-level colour) is made
        from supra.config import Settings
        _prefs = Settings()
        theme_mod.apply_theme(_prefs.get("theme"))
        theme_mod.set_editor_family(_prefs.get("editor_font") or "")
    except Exception:
        theme_mod.apply_theme(theme_mod.DEFAULT_THEME)
    from supra.icons import app_icon
    from supra.main_window import MainWindow  # noqa: F401  (imported here so its colours use the theme)
    from supra.theme import C, stylesheet, ui_font

    class DarkTitleBars(QObject):
        """Ask Windows 10/11 for window frames that match the theme (dark or light title bar)."""

        def eventFilter(self, obj, event):
            if event.type() == QEvent.Type.Show and getattr(obj, "isWindow", None) and obj.isWindow():
                try:
                    import ctypes
                    hwnd = int(obj.winId())
                    value = ctypes.c_int(0 if theme_mod.is_light() else 1)
                    for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new / old builds)
                        if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value), 4) == 0:
                            break
                    rgb = QColor(C["bg0"])
                    caption = ctypes.c_int((rgb.blue() << 16) | (rgb.green() << 8) | rgb.red())  # COLORREF 0x00BBGGRR
                    ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption), 4)
                except Exception:
                    pass
            return False

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(argv)
    app.setApplicationName("Python Supra")
    app.setOrganizationName("PythonSupra")
    app.setStyle("Fusion")
    pal = QPalette()
    for role, color in ((QPalette.ColorRole.Window, C["bg1"]), (QPalette.ColorRole.WindowText, C["text"]),
                        (QPalette.ColorRole.Base, C["bg2"]), (QPalette.ColorRole.AlternateBase, C["bg1"]),
                        (QPalette.ColorRole.Text, C["text"]), (QPalette.ColorRole.Button, C["bg3"]),
                        (QPalette.ColorRole.ButtonText, C["text"]), (QPalette.ColorRole.Highlight, C["selection"]),
                        (QPalette.ColorRole.HighlightedText, C["sel_text"]), (QPalette.ColorRole.ToolTipBase, C["bg3"]),
                        (QPalette.ColorRole.ToolTipText, C["text"]), (QPalette.ColorRole.Link, C["accent"]),
                        (QPalette.ColorRole.PlaceholderText, C["muted"])):
        pal.setColor(role, QColor(color))
    app.setPalette(pal)
    app.setFont(ui_font(10))
    app.setStyleSheet(stylesheet())
    app.setWindowIcon(app_icon())
    if sys.platform == "win32":
        app._title_filter = DarkTitleBars(app)
        app.installEventFilter(app._title_filter)
    return app


def main():
    _install_crash_log()
    app = build_app(sys.argv)
    if app is None:
        return 1
    if "--uninstall" in sys.argv:
        from supra.uninstaller import run_uninstall
        return run_uninstall(app)
    if os.environ.get("SUPRA_SELFTEST"):
        from supra.selftest import schedule
        schedule(app, os.environ["SUPRA_SELFTEST"])
    try:
        from supra.main_window import MainWindow
        win = MainWindow([os.path.abspath(a) for a in sys.argv[1:] if not a.startswith("-")])
        win.show()
    except Exception:
        sys.excepthook(*sys.exc_info())
        _fatal(f"Python Supra could not start.\n\nDetails were saved to:\n{_crash_log_path()}")
        return 1
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
