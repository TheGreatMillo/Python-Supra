"""Settings storage (JSON in the user's app-data folder) and interpreter helpers."""
import json
import os
import shutil
import sys
from pathlib import Path

APP_NAME = "Python Supra"
APP_VERSION = "1.2.1"


def config_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    d = Path(base) / "PythonSupra"
    d.mkdir(parents=True, exist_ok=True)
    return d


CONFIG_FILE = config_dir() / "settings.json"

DEFAULTS = {
    "interpreter": "",              # empty = auto-detect
    "font_size": 11,
    "tab_size": 4,
    "save_before_run": True,
    "clear_console_on_run": True,
    "word_wrap": False,
    "last_folder": "",
    "recent_files": [],
    "open_files": [],
    "gemini_api_key": "",
    "gemini_model": "auto",
    "gemini_include_file": True,
    "gemini_models_cache": [],
    "gemini_last_good_model": "",   # the model that answered last time (tried first)
    "gemini_review_edits": True,      # show Gemini's changes for approval before they go in
    "gemini_allow_run": True,         # let Gemini run your program to test it
    "restart_on_save": True,          # saving restarts the program that is running
    "gemini_fast": True,              # ask Gemini for low "thinking": much faster answers
    "gemini_model_cooldown": {},      # models that were slow/failing lately, tried last for a while
    "spot_mistakes": True,            # underline common mistakes as you type
    "hover_help": True,               # hover a name to see what it is / its arguments
    "tidy_on_save": False,            # tidy indentation and spacing on every save
    "gemini_ghost": True,             # grey Gemini suggestions while typing (Tab accepts)
    "theme": "Supra Grey",
    "editor_font": "",                # empty = first available of the default code fonts
    "challenges_done": [],
    "ursina_interpreter": "",         # Python set up for ursina (e.g. 3.13) - used for ursina files
    "ursina_python_version": "",
    "window_geometry": "",
    "window_state": "",
}


class Settings:
    def __init__(self):
        self.data = dict(DEFAULTS)
        try:
            if CONFIG_FILE.exists():
                loaded = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self.data.update(loaded)
        except (OSError, ValueError):
            pass

    def get(self, key, default=None):
        return self.data.get(key, DEFAULTS.get(key, default))

    def set(self, key, value, save=True):
        self.data[key] = value
        if save:
            self.save()

    def save(self):
        try:
            tmp = CONFIG_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
            os.replace(tmp, CONFIG_FILE)
        except OSError:
            pass

    def add_recent(self, path: str):
        recent = [p for p in self.get("recent_files") if os.path.normcase(p) != os.path.normcase(path)]
        recent.insert(0, path)
        self.set("recent_files", recent[:12])


def _installed_pythons():
    """python.exe of installed Pythons in the usual per-user / machine places, newest first."""
    import re
    out = []
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    for p in (local / "Python").glob("pythoncore-3.*"):
        m = re.match(r"pythoncore-3\.(\d+)", p.name)
        if m and (p / "python.exe").exists():
            out.append((int(m.group(1)), str(p / "python.exe")))
    for base in (local / "Programs" / "Python", Path(os.environ.get("ProgramFiles", r"C:\Program Files"))):
        for p in base.glob("Python3*"):
            m = re.match(r"Python3(\d+)$", p.name)
            if m and (p / "python.exe").exists():
                out.append((int(m.group(1)), str(p / "python.exe")))
    return [p for _, p in sorted(out, reverse=True)]


def default_interpreter() -> str:
    """The Python that runs user code. Prefers python.exe next to the running interpreter."""
    exe = Path(sys.executable)
    if getattr(sys, "frozen", False):   # PythonSupra.exe: use an installed Python
        found = _installed_pythons()
        if found:
            return found[0]
        for name in ("python", "py"):
            w = shutil.which(name)
            if w and "windowsapps" not in w.lower():   # skip the Microsoft Store placeholder
                return w
        return shutil.which("py") or shutil.which("python") or "python"
    if exe.name.lower() == "pythonw.exe":
        candidate = exe.with_name("python.exe")
        if candidate.exists():
            return str(candidate)
    return str(exe)


def interpreter(settings: Settings) -> str:
    chosen = (settings.get("interpreter") or "").strip()
    return chosen if chosen else default_interpreter()


def find_interpreters() -> list[str]:
    """Pythons we can see on this machine (PATH plus the running one)."""
    found = []
    candidates = [default_interpreter()]
    for name in ("python", "python3", "py"):
        p = shutil.which(name)
        if p:
            candidates.append(p)
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Python"
    if local.exists():
        candidates += [str(p / "python.exe") for p in sorted(local.glob("Python3*"))]
    pyroot = Path(os.environ.get("LOCALAPPDATA", "")) / "Python"
    if pyroot.exists():
        candidates += [str(p / "python.exe") for p in sorted(pyroot.glob("*")) if (p / "python.exe").exists()]
    for c in candidates:
        if c and os.path.exists(c) and not any(os.path.normcase(c) == os.path.normcase(f) for f in found):
            found.append(c)
    return found
