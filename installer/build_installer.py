"""Build "Python Supra Setup.exe".

    python installer/build_installer.py [output folder]

1. Packages the IDE as a folder app (PythonSupra.exe + _internal) with PyInstaller.
2. Zips it as the installer's payload.
3. Packages installer/setup_app.py + payload into one "Python Supra Setup.exe".
"""
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WORK = Path(tempfile.gettempdir()) / "supra_build"   # short path: deep folders break PyInstaller
ASSETS = ROOT / "supra" / "assets"
SITE = Path(sysconfig.get_paths()["purelib"])
sys.path.insert(0, str(ROOT))
from supra.config import APP_VERSION  # noqa: E402

VERSION_FILE = """VSVersionInfo(
  ffi=FixedFileInfo(filevers=({v}, 0), prodvers=({v}, 0), mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Python Supra'),
      StringStruct('FileDescription', '{desc}'),
      StringStruct('FileVersion', '{dotted}'),
      StringStruct('InternalName', '{name}'),
      StringStruct('OriginalFilename', '{name}.exe'),
      StringStruct('ProductName', 'Python Supra'),
      StringStruct('ProductVersion', '{dotted}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
"""


def version_file(name, desc):
    nums = [int(x) for x in APP_VERSION.split(".")] + [0] * 3
    path = WORK / f"{name}_version.txt"
    path.write_text(VERSION_FILE.format(v=", ".join(map(str, nums[:3])), dotted=APP_VERSION, name=name, desc=desc),
                    encoding="utf-8")
    return str(path)


def pyinstaller(args):
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", *args]
    print("\n$", " ".join(cmd[2:])[:300], flush=True)
    t = time.time()
    subprocess.run(cmd, check=True, cwd=str(ROOT))
    print(f"  ({time.time() - t:.0f}s)", flush=True)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out_dir = Path(args[0]) if args else ROOT / "dist"
    setup_only = "--setup-only" in sys.argv and (WORK / "payload.zip").is_file()   # reuse the built app
    if not setup_only:
        shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True, exist_ok=True)
    sep = os.pathsep

    payload = WORK / "payload.zip"
    exe = WORK / "app" / "PythonSupra" / "PythonSupra.exe"
    if not setup_only:
        # 1) the IDE as PythonSupra.exe (a folder app: starts fast, files stay in place for the debugger/jedi)
        pyinstaller([
            "--windowed", "--name", "PythonSupra", "--icon", str(ASSETS / "logo.ico"),
            "--version-file", version_file("PythonSupra", "Python Supra IDE"),
            "--distpath", str(WORK / "app"), "--workpath", str(WORK / "work"), "--specpath", str(WORK),
            "--add-data", f"{ASSETS}{sep}supra/assets",
            "--add-data", f"{ROOT / 'supra' / 'debug_runner.py'}{sep}supra",
            # jedi starts a helper with the user's Python that needs jedi/parso as real .py files
            "--add-data", f"{SITE / 'jedi'}{sep}jedi", "--add-data", f"{SITE / 'parso'}{sep}parso",
            "--collect-submodules", "supra", "--collect-submodules", "jedi", "--collect-submodules", "parso",
            "--hidden-import", "PySide6.QtMultimedia", "--hidden-import", "PySide6.QtSvg",
            "--exclude-module", "tkinter", "--exclude-module", "PySide6.QtWebEngineCore",
            "--exclude-module", "PySide6.Qt3DCore", "--exclude-module", "PySide6.QtQuick",
            str(ROOT / "main.py"),
        ])
        app_dir = WORK / "app" / "PythonSupra"
        exe = app_dir / "PythonSupra.exe"
        assert exe.is_file(), "PythonSupra.exe wasn't built"

        # 2) payload
        payload = WORK / "payload.zip"
        n = size = 0
        with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for p in app_dir.rglob("*"):
                if p.is_file():
                    z.write(p, p.relative_to(app_dir).as_posix())
                    n += 1
                    size += p.stat().st_size
        print(f"\npayload: {n} files, {size / 1e6:.0f} MB -> {payload.stat().st_size / 1e6:.0f} MB zipped", flush=True)

    # 3) the setup wizard, one file
    pyinstaller([
        "--onefile", "--windowed", "--name", "Python Supra Setup", "--icon", str(ASSETS / "logo.ico"),
        "--version-file", version_file("Python Supra Setup", "Python Supra Setup"),
        "--distpath", str(WORK / "setup"), "--workpath", str(WORK / "work_setup"), "--specpath", str(WORK),
        "--add-data", f"{payload}{sep}.", "--add-data", f"{ASSETS / 'logo_256.png'}{sep}.", "--add-data", f"{ASSETS / 'check.svg'}{sep}.",
        "--exclude-module", "tkinter",
        str(HERE / "setup_app.py"),
    ])
    setup = WORK / "setup" / "Python Supra Setup.exe"
    out_dir.mkdir(parents=True, exist_ok=True)
    final = out_dir / "Python Supra Setup.exe"
    shutil.copy2(setup, final)
    print(f"\nBUILT {final}  ({final.stat().st_size / 1e6:.0f} MB)", flush=True)
    print(f"APP {exe}", flush=True)


if __name__ == "__main__":
    main()
