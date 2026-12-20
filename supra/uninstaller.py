"""Remove an installed Python Supra:  PythonSupra.exe --uninstall  (what Windows "Installed apps" runs)."""
import os
import shutil
import subprocess
import sys
import tempfile

REG_UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\PythonSupra"
REG_CONTEXT = r"Software\Classes\SystemFileAssociations\.py\shell\PythonSupra"
SHORTCUT = "Python Supra.lnk"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _delete_key(path):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_ALL_ACCESS) as k:
            while True:
                try:
                    sub = winreg.EnumKey(k, 0)
                except OSError:
                    break
                _delete_key(path + "\\" + sub)
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
    except OSError:
        pass


def remove_shortcuts(install_dir):
    """Delete the Desktop / Start menu shortcuts that point into install_dir."""
    q = install_dir.replace("'", "''")
    ps = ("$w = New-Object -ComObject WScript.Shell; "
          "foreach ($d in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) { "
          f"$p = Join-Path $d '{SHORTCUT}'; "
          f"if ((Test-Path $p) -and ($w.CreateShortcut($p).TargetPath -like '{q}\\*')) {{ Remove-Item $p -Force }} }}")
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], timeout=60,
                       creationflags=_NO_WINDOW, capture_output=True)
    except Exception:
        pass


def remove_folder_later(folder):
    """The running exe can't delete its own folder: a hidden helper does it a moment after we exit."""
    script = os.path.join(tempfile.gettempdir(), "remove_python_supra.cmd")
    with open(script, "w", encoding="mbcs" if os.name == "nt" else "utf-8") as f:
        f.write("@echo off\r\n"
                "for /l %%i in (1,1,30) do (\r\n"
                "  ping -n 2 127.0.0.1 >nul\r\n"
                f'  rmdir /s /q "{folder}" 2>nul\r\n'
                f'  if not exist "{folder}" goto done\r\n'
                ")\r\n"
                ":done\r\n"
                'del "%~f0"\r\n')
    subprocess.Popen(["cmd", "/c", script], creationflags=_NO_WINDOW | getattr(subprocess, "DETACHED_PROCESS", 0),
                     close_fds=True)


def run_uninstall(app):
    from PySide6.QtWidgets import QCheckBox, QMessageBox

    from .config import config_dir
    from .icons import app_icon

    if not getattr(sys, "frozen", False):
        QMessageBox.information(None, "Uninstall Python Supra", "Only an installed copy of Python Supra can be "
                                "uninstalled. This one runs from its source folder.")
        return 1
    install_dir = os.path.dirname(os.path.abspath(sys.executable))
    box = QMessageBox()
    box.setWindowTitle("Uninstall Python Supra")
    box.setWindowIcon(app_icon())
    box.setIconPixmap(app_icon().pixmap(48, 48))
    box.setText("<b>Remove Python Supra from this PC?</b>")
    box.setInformativeText(f"This removes the app from:\n{install_dir}\n\nYour own Python files are not touched.")
    also = QCheckBox("Also delete my settings, Gemini API key and file history")
    box.setCheckBox(also)
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
    box.button(QMessageBox.StandardButton.Yes).setText("Uninstall")
    if box.exec() != QMessageBox.StandardButton.Yes:
        return 0
    remove_shortcuts(install_dir)
    _delete_key(REG_CONTEXT)
    _delete_key(REG_UNINSTALL)
    if also.isChecked():
        shutil.rmtree(config_dir(), ignore_errors=True)
    remove_folder_later(install_dir)
    done = QMessageBox()
    done.setWindowTitle("Uninstall Python Supra")
    done.setWindowIcon(app_icon())
    done.setText("Python Supra has been removed.")
    done.exec()
    return 0
