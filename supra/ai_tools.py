"""Tools Gemini can call: read, list, edit and create files, and run the user's program.

Edits go into the editor (not straight to disk) as one undo step, so the user sees every change at once,
can undo it with Ctrl+Z, and saves when they're happy. With "review edits" on, each change is shown as a
red/green diff first and only applied when the user presses Accept. Only files that are open in the editor,
or that live in the project folder (or the folder of an open file), can be touched.
"""
import os
import re
import tempfile
import time

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal
from PySide6.QtGui import QTextCursor

from . import history
from .explorer import is_text_file

MAX_READ_CHARS = 120_000
MAX_FILE_BYTES = 2_000_000
MAX_OUTPUT_CHARS = 12_000
RUN_TIMEOUT, RUN_MAX_TIMEOUT = 8, 30
SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "env", "node_modules", ".idea", ".vscode", "build", "dist"}

_PATH = {"type": "STRING",
         "description": "File name or path relative to the project folder. Leave empty for the file the user "
                        "has open right now."}

DECLARATIONS = [
    {"name": "read_file",
     "description": "Read the current text of a file, including unsaved changes in the editor. "
                    "Leave path empty for the file the user is looking at.",
     "parameters": {"type": "OBJECT", "properties": {
         "path": _PATH,
         "start_line": {"type": "INTEGER", "description": "Optional first line to read (1-based)."},
         "end_line": {"type": "INTEGER", "description": "Optional last line to read (inclusive)."}}}},
    {"name": "list_files",
     "description": "List the files in the user's project folder and the files open in the editor."},
    {"name": "edit_file",
     "description": "Change part of a file by replacing an exact piece of its text. old_text must match the "
                    "file's current text exactly (same indentation and spacing) and appear exactly once - include "
                    "a few surrounding lines if needed. The change appears in the editor and can be undone with "
                    "Ctrl+Z.",
     "parameters": {"type": "OBJECT", "properties": {
         "path": _PATH,
         "old_text": {"type": "STRING", "description": "The exact text to replace."},
         "new_text": {"type": "STRING", "description": "The text to put in its place (empty to delete it)."}},
         "required": ["old_text", "new_text"]}},
    {"name": "write_file",
     "description": "Replace the whole content of a file, or create a new file in the project folder. Use it "
                    "for big rewrites or new files; prefer edit_file for small changes.",
     "parameters": {"type": "OBJECT", "properties": {
         "path": _PATH,
         "content": {"type": "STRING", "description": "The complete new content of the file."}},
         "required": ["content"]}},
]

RUN_DECLARATION = {
    "name": "run_program",
    "description": "Run a Python file (with the editor's unsaved changes) and get back everything it printed, "
                   "including any error traceback. Use it to check that code works or to see an error for "
                   "yourself. There is no screen or sound: pygame/ursina windows are invisible, and games keep "
                   "running until the time limit stops them, which is normal when nothing went wrong. Anything "
                   "the program asks for with input() is answered from input_lines, in order; when they run out "
                   "the program gets EOFError.",
    "parameters": {"type": "OBJECT", "properties": {
        "path": _PATH,
        "input_lines": {"type": "ARRAY", "items": {"type": "STRING"},
                        "description": "Lines to type into the program's input(), in order."},
        "timeout_seconds": {"type": "INTEGER",
                            "description": f"Stop the program after this many seconds (default {RUN_TIMEOUT}, "
                                           f"at most {RUN_MAX_TIMEOUT})."}}}}

# Runs the editor's text as if it were the real file: same __file__, folder, imports and traceback lines.
HARNESS = r'''
import linecache, os, sys
path, src_file = sys.argv[1], sys.argv[2]
with open(src_file, encoding="utf-8") as f:
    src = f.read()
try:
    os.remove(src_file)
except OSError:
    pass
sys.argv = [path]
folder = os.path.dirname(path)
sys.path[0] = folder
linecache.cache[path] = (len(src), None, src.splitlines(True), path)
if "ursina" in src:
    try:
        from panda3d.core import loadPrcFileData
        loadPrcFileData("", "window-type offscreen\naudio-library-name null")
    except Exception:
        pass
code = compile(src, path, "exec")
g = {"__name__": "__main__", "__file__": path, "__builtins__": __builtins__}
del linecache, src, src_file, f, folder
exec(code, g)
'''


_HARNESS_FRAME = re.compile(r'  File "<string>", line \d+, in <module>\n(?:    [^\n]*\n)*')


class ToolError(Exception):
    def __init__(self, message, summary):
        super().__init__(message)
        self.summary = summary


def _qt_pos(text, index):
    """Python string index -> QTextDocument position (Qt counts UTF-16 code units)."""
    return len(text[:index].encode("utf-16-le")) // 2


def _lines_label(first, last):
    return f"line {first}" if last <= first else f"lines {first}–{last}"


def replace_text(editor, new_text):
    """Make the editor's text `new_text` as ONE undo step, touching only the part that differs
    (so the cursor, scroll position and breakpoints elsewhere stay put)."""
    old = editor.toPlainText()
    if old == new_text:
        return
    start = 0
    limit = min(len(old), len(new_text))
    while start < limit and old[start] == new_text[start]:
        start += 1
    end_old, end_new = len(old), len(new_text)
    while end_old > start and end_new > start and old[end_old - 1] == new_text[end_new - 1]:
        end_old -= 1
        end_new -= 1
    FileTools._replace(editor, old, start, end_old, new_text[start:end_new])


class Proposal:
    """A change Gemini wants to make, waiting for the user to accept or reject it."""

    def __init__(self, name, kwargs, plan):
        self.name = name
        self.kwargs = kwargs
        self.plan = plan
        self.label = plan["label"]
        self.before = plan["before"]
        self.after = plan["after"]
        self.created = plan["mode"] in ("create", "untitled")

    def title(self):
        if self.created:
            return f"Gemini wants to create {self.label}"
        return f"Gemini wants to change {self.label}"


class ProgramRun(QObject):
    """Runs a program for Gemini in the background. Emits done(result, summary, kind)."""
    done = Signal(object, str, str)

    def __init__(self, python, path, source, cwd, label, input_lines, timeout, parent=None):
        super().__init__(parent)
        self.python, self.path, self.source, self.cwd = python, path, source, cwd
        self.label = label
        self.input_lines = [str(x) for x in (input_lines or [])]
        self.timeout = timeout
        self.output = []
        self.size = 0
        self.timed_out = False
        self.stopped = False
        self.started = 0.0
        self.proc = None
        self._src_file = None
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self._time_up)

    def start(self):
        fd, self._src_file = tempfile.mkstemp(prefix="supra_run_", suffix=".py")
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(self.source)
        self.proc = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        for k, v in (("PYTHONUNBUFFERED", "1"), ("PYTHONIOENCODING", "utf-8"), ("SDL_VIDEODRIVER", "dummy"),
                     ("SDL_AUDIODRIVER", "dummy"), ("PYGAME_HIDE_SUPPORT_PROMPT", "1")):
            env.insert(k, v)
        self.proc.setProcessEnvironment(env)
        self.proc.setWorkingDirectory(self.cwd)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(self._finished)
        self.proc.errorOccurred.connect(self._error)
        self.started = time.monotonic()
        self.proc.start(self.python, ["-u", "-c", HARNESS, self.path, self._src_file])
        if self.input_lines:
            self.proc.write(("\n".join(self.input_lines) + "\n").encode("utf-8"))
        self.proc.closeWriteChannel()
        self._timer.start(int(self.timeout * 1000))

    def is_running(self):
        return self.proc is not None and self.proc.state() != QProcess.ProcessState.NotRunning

    def stop(self):
        """Stopped by the user: no result is sent."""
        self.stopped = True
        self._timer.stop()
        if self.is_running():
            self.proc.kill()
            self.proc.waitForFinished(2000)
        self._cleanup()

    def _read(self):
        data = bytes(self.proc.readAllStandardOutput()).decode("utf-8", "replace").replace("\r\n", "\n")
        self.output.append(data)
        self.size += len(data)
        if self.size > 400_000 and self.is_running():   # flooding the output: stop early
            self.timed_out = True
            self.proc.kill()

    def _time_up(self):
        if self.is_running():
            self.timed_out = True
            self.proc.kill()

    def _error(self, err):
        if err == QProcess.ProcessError.FailedToStart and not self.stopped:
            self._timer.stop()
            self._cleanup()
            msg = f"Couldn't start Python ({self.python})."
            self.done.emit({"error": msg}, f"Couldn't run {self.label}: Python didn't start", "fail")

    def _finished(self, code, status):
        self._timer.stop()
        if self.stopped:
            return
        self._read_rest()
        self._cleanup()
        secs = time.monotonic() - self.started
        out = self.clean_output()
        if len(out) > MAX_OUTPUT_CHARS:
            half = MAX_OUTPUT_CHARS // 2
            out = out[:half] + f"\n… ({len(out) - MAX_OUTPUT_CHARS} characters cut) …\n" + out[-half:]
        result = {"file": self.label, "seconds": round(secs, 1), "output": out}
        crashed = "Traceback (most recent call last)" in out
        if self.timed_out:
            result["timed_out"] = True
            result["note"] = (f"Still running after {self.timeout}s, so it was stopped. For a game or other "
                              "program with a main loop this is normal if no error was printed.")
            summary = f"Ran {self.label}: still running after {self.timeout}s, stopped" + (
                " (it printed an error)" if crashed else "")
            kind = "fail" if crashed else "run"
        else:
            result["exit_code"] = code
            if code == 0 and not crashed:
                summary, kind = f"Ran {self.label}: finished OK ({secs:.1f}s)", "run"
            else:
                summary, kind = f"Ran {self.label}: it crashed (exit code {code})", "fail"
        self.done.emit(result, summary, kind)

    def _read_rest(self):
        if self.proc is not None:
            rest = bytes(self.proc.readAllStandardOutput()).decode("utf-8", "replace").replace("\r\n", "\n")
            if rest:
                self.output.append(rest)

    def _cleanup(self):
        if self._src_file and os.path.exists(self._src_file):
            try:
                os.remove(self._src_file)
            except OSError:
                pass
        self._src_file = None

    def clean_output(self):
        """Everything printed, minus the runner's own traceback frame, with paths shortened to names relative
        to the program's folder (shorter, and keeps the user's folder names out of what is sent to Gemini)."""
        out = _HARNESS_FRAME.sub("", "".join(self.output))
        folder = os.path.dirname(self.path)
        if folder:
            out = re.sub(re.escape(folder + os.sep), "", out, flags=re.IGNORECASE)
        return out

    def tail(self, n=12):
        lines = self.clean_output().rstrip("\n").split("\n")
        return "\n".join(lines[-n:]) if any(lines) else ""


class FileTools:
    def __init__(self, window):
        self.w = window

    def _setting(self, key, default=True):
        settings = getattr(self.w, "settings", None)
        val = settings.get(key) if settings is not None else None
        return default if val is None else bool(val)

    def review_edits(self):
        return self._setting("gemini_review_edits")

    def can_run(self):
        return self._setting("gemini_allow_run")

    def declarations(self):
        return DECLARATIONS + ([RUN_DECLARATION] if self.can_run() else [])

    def run(self, name, args, review=None):
        """-> (result for Gemini, one-line summary for the chat, kind: 'read' | 'edit' | 'fail'),
        or a Proposal (an edit waiting for approval), or a ProgramRun (not started yet)."""
        fn = {"read_file": self.read_file, "list_files": self.list_files,
              "edit_file": self.edit_file, "write_file": self.write_file,
              "run_program": self.run_program}.get(name)
        if fn is None or (name == "run_program" and not self.can_run()):
            return {"error": f"Unknown tool: {name}"}, f"Gemini asked for an unknown tool ({name})", "fail"
        allowed = fn.__code__.co_varnames[1:fn.__code__.co_argcount]
        kwargs = {k: v for k, v in (args or {}).items() if k in allowed}
        if review is None:
            review = self.review_edits()
        try:
            if name in ("edit_file", "write_file") and review:
                plan = (self._plan_edit if name == "edit_file" else self._plan_write)(**kwargs)
                if plan["before"] == plan["after"] and plan["mode"] not in ("create", "untitled"):
                    return ({"ok": True, "file": plan["label"], "note": "No change: the text was already like that."},
                            f"No change needed in {plan['label']}", "read")
                return Proposal(name, kwargs, plan)
            return fn(**kwargs)
        except ToolError as e:
            return {"error": str(e)}, e.summary, "fail"
        except TypeError as e:
            return {"error": f"Bad arguments for {name}: {e}"}, f"Gemini called {name} wrongly", "fail"
        except OSError as e:
            return {"error": str(e)}, f"{name} failed: {e.strerror or e}", "fail"

    def apply(self, proposal):
        """The user accepted: make the change. -> (result, summary, kind)"""
        plan = proposal.plan
        tab = plan.get("tab")
        try:
            stale = (plan["mode"] in ("edit", "rewrite") and
                     (tab is None or self.w.tabs.indexOf(tab) < 0 or tab.editor.toPlainText() != plan["before"]))
            if stale:   # the file changed while waiting: work it out again from the current text
                plan = (self._plan_edit if proposal.name == "edit_file" else self._plan_write)(**proposal.kwargs)
            return self._apply_plan(plan)
        except ToolError as e:
            return {"error": str(e)}, e.summary, "fail"
        except OSError as e:
            return {"error": str(e)}, f"Couldn't change {proposal.label}: {e.strerror or e}", "fail"

    # ------------------------------------------------------------------ helpers
    def _project(self):
        root = getattr(self.w.explorer, "root", "") or ""
        return os.path.abspath(root) if root else ""

    def _roots(self):
        roots = [self._project()] if self._project() else []
        for t in self.w.editor_tabs():
            if t.editor.path:
                roots.append(os.path.dirname(t.editor.path))
        return roots

    def _inside(self, path):
        p = os.path.normcase(os.path.realpath(path))
        for r in self._roots():
            r = os.path.normcase(os.path.realpath(r))
            try:
                if os.path.commonpath([p, r]) == r:
                    return True
            except ValueError:  # different drives
                pass
        return False

    def _label(self, full):
        root = self._project()
        if root:
            try:
                rel = os.path.relpath(full, root)
                if not rel.startswith(".."):
                    return rel.replace("\\", "/")
            except ValueError:
                pass
        return os.path.basename(full)

    def _find(self, path):
        """-> (tab or None, absolute path or None, label)"""
        path = (path or "").strip().strip('"').strip("'")
        if not path:
            tab = self.w.current_tab()
            if tab is None:
                raise ToolError("No file is open in the editor.", "No file is open in the editor")
            return tab, tab.editor.path, tab.editor.display_name()
        for t in self.w.editor_tabs():
            ed = t.editor
            if path == ed.display_name() or (ed.path and os.path.normcase(os.path.abspath(path)) == os.path.normcase(ed.path)):
                return t, ed.path, ed.display_name()
        base = self._project()
        if not base:
            cur = self.w.current_tab()
            base = os.path.dirname(cur.editor.path) if cur and cur.editor.path else ""
        if not os.path.isabs(path):
            if not base:
                raise ToolError("No project folder is open, so only files open in the editor can be used.",
                                f"Couldn't find {path}")
            path = os.path.join(base, path)
        full = os.path.abspath(path)
        if not self._inside(full):
            raise ToolError(f"{path} is outside the project folder, so it can't be used.",
                            f"Refused {os.path.basename(full)}: outside the project folder")
        return self.w.find_tab(full), full, self._label(full)

    def _tab_for_edit(self, path):
        tab, full, label = self._find(path)
        if tab is None:
            if not full or not os.path.isfile(full):
                raise ToolError(f"{label} doesn't exist. Use write_file to create it.", f"Couldn't edit {label}: not found")
            if not is_text_file(full) or os.path.getsize(full) > MAX_FILE_BYTES:
                raise ToolError(f"{label} isn't a text file that can be edited.", f"Couldn't edit {label}")
            tab = self.w.open_file(full)
            if tab is None:
                raise ToolError(f"Couldn't open {label}.", f"Couldn't open {label}")
        self.w.tabs.setCurrentWidget(tab)
        return tab, label

    @staticmethod
    def _replace(editor, text, start, end, new):
        cur = QTextCursor(editor.document())
        cur.beginEditBlock()
        cur.setPosition(_qt_pos(text, start))
        cur.setPosition(_qt_pos(text, end), QTextCursor.MoveMode.KeepAnchor)
        cur.insertText(new)
        cur.endEditBlock()
        show = QTextCursor(editor.document())
        show.setPosition(cur.position())
        editor.setTextCursor(show)
        editor.centerCursor()

    # ------------------------------------------------------------------ planning and applying changes
    def _plan_edit(self, old_text, new_text, path=""):
        if not old_text:
            raise ToolError("old_text is empty. Use write_file to replace a whole file.", "Edit skipped: nothing to replace")
        tab, label = self._tab_for_edit(path)
        text = tab.editor.toPlainText()
        old = old_text.replace("\r\n", "\n")
        new = (new_text or "").replace("\r\n", "\n")
        count = text.count(old)
        if count == 0:
            raise ToolError(f"old_text was not found in {label}. Call read_file to get its exact current text, "
                            "then try again.", f"Couldn't edit {label}: text not found")
        if count > 1:
            raise ToolError(f"old_text appears {count} times in {label}. Include more surrounding lines so it "
                            "matches exactly one place.", f"Couldn't edit {label}: text matches {count} places")
        idx = text.index(old)
        first = text.count("\n", 0, idx) + 1
        return {"mode": "edit", "tab": tab, "label": label, "before": text,
                "after": text[:idx] + new + text[idx + len(old):], "first": first, "last": first + new.count("\n")}

    def _plan_write(self, content, path=""):
        content = (content or "").replace("\r\n", "\n")
        if not (path or "").strip() and self.w.current_tab() is None:
            return {"mode": "untitled", "tab": None, "label": "a new file", "before": "", "after": content}
        tab, full, label = self._find(path)
        if tab is None and full and not os.path.exists(full):
            return {"mode": "create", "tab": None, "full": full, "label": label, "before": "", "after": content}
        tab, label = self._tab_for_edit(path)
        return {"mode": "rewrite", "tab": tab, "label": label, "before": tab.editor.toPlainText(), "after": content}

    def _apply_plan(self, plan):
        mode, label, after = plan["mode"], plan["label"], plan["after"]
        n = after.count("\n") + 1
        if mode == "untitled":
            tab = self.w.new_file(after)
            label = tab.editor.display_name()
            return {"ok": True, "file": label, "created": True}, f"Created {label} ({n} lines)", "edit"
        if mode == "create":
            full = plan["full"]
            if os.path.exists(full):
                raise ToolError(f"{label} already exists now. Read it and try again.", f"Couldn't create {label}")
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8", newline="") as f:
                f.write(after)
            self.w.open_file(full)
            return {"ok": True, "file": label, "created": True}, f"Created {label} ({n} lines)", "edit"
        ed = plan["tab"].editor
        self.w.tabs.setCurrentWidget(plan["tab"])
        if ed.path:
            history.snapshot(ed.path, plan["before"], "gemini")
        replace_text(ed, after)
        if mode == "edit":
            where = _lines_label(plan["first"], plan["last"])
            return ({"ok": True, "file": label, "changed": where},
                    f"Edited {label}, {where} (Ctrl+Z to undo)", "edit")
        return ({"ok": True, "file": label, "lines": n}, f"Rewrote {label} ({n} lines, Ctrl+Z to undo)", "edit")

    # ------------------------------------------------------------------ tools
    def read_file(self, path="", start_line=None, end_line=None):
        tab, full, label = self._find(path)
        if tab is not None:
            text = tab.editor.toPlainText()
        else:
            if not full or not os.path.isfile(full):
                raise ToolError(f"{label} doesn't exist.", f"Couldn't read {label}: not found")
            if not is_text_file(full):
                raise ToolError(f"{label} isn't a text file.", f"Couldn't read {label}: not a text file")
            if os.path.getsize(full) > MAX_FILE_BYTES:
                raise ToolError(f"{label} is too big to read.", f"Couldn't read {label}: too big")
            with open(full, encoding="utf-8", errors="replace") as f:
                text = f.read().replace("\r\n", "\n")
        lines = text.split("\n")
        total = len(lines)
        s = max(1, int(start_line or 1))
        e = min(total, int(end_line or total))
        content = "\n".join(lines[s - 1:e])
        result = {"file": label, "total_lines": total, "start_line": s, "end_line": e, "content": content}
        if len(content) > MAX_READ_CHARS:
            result["content"] = content[:MAX_READ_CHARS]
            result["note"] = "Content was cut off; read a smaller range of lines."
        part = f", {_lines_label(s, e)}" if (start_line or end_line) else ""
        return result, f"Read {label}{part} ({total} lines)", "read"

    def list_files(self):
        root = self._project()
        files = []
        if root and os.path.isdir(root):
            for dirpath, dirnames, filenames in os.walk(root):
                rel_dir = os.path.relpath(dirpath, root)
                depth = 0 if rel_dir == "." else rel_dir.count(os.sep) + 1
                dirnames[:] = [] if depth >= 3 else sorted(
                    d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
                for fn in sorted(filenames):
                    files.append(fn if rel_dir == "." else f"{rel_dir}/{fn}".replace("\\", "/"))
                if len(files) >= 300:
                    break
        cur = self.w.current_tab()
        result = {"project_folder": os.path.basename(root) if root else None,
                  "files": files[:300],
                  "open_in_editor": [t.editor.display_name() for t in self.w.editor_tabs()],
                  "current_file": cur.editor.display_name() if cur else None}
        where = os.path.basename(root) if root else "the editor"
        return result, f"Listed {len(result['files'])} files in {where}", "read"

    def edit_file(self, old_text, new_text, path=""):
        return self._apply_plan(self._plan_edit(old_text, new_text, path))

    def write_file(self, content, path=""):
        return self._apply_plan(self._plan_write(content, path))

    def run_program(self, path="", input_lines=None, timeout_seconds=None):
        tab, full, label = self._find(path)
        if tab is not None:
            source = tab.editor.toPlainText()
            full = tab.editor.path
        else:
            if not full or not os.path.isfile(full):
                raise ToolError(f"{label} doesn't exist.", f"Couldn't run {label}: not found")
            if not is_text_file(full) or os.path.getsize(full) > MAX_FILE_BYTES:
                raise ToolError(f"{label} isn't a Python file that can be run.", f"Couldn't run {label}")
            with open(full, encoding="utf-8", errors="replace") as f:
                source = f.read()
        if full:
            cwd = os.path.dirname(full)
        else:   # never saved: run it from a scratch folder
            cwd = os.path.join(tempfile.gettempdir(), "PythonSupra-run")
            os.makedirs(cwd, exist_ok=True)
            full = os.path.join(cwd, label if label.endswith(".py") else "untitled.py")
        if isinstance(input_lines, str):
            input_lines = input_lines.split("\n")
        try:
            timeout = int(timeout_seconds or RUN_TIMEOUT)
        except (TypeError, ValueError):
            timeout = RUN_TIMEOUT
        timeout = max(1, min(RUN_MAX_TIMEOUT, timeout))
        python = self.w.interpreter_for(full, source)[0]
        return ProgramRun(python, full, source, cwd, label, input_lines, timeout)
