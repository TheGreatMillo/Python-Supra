"""Code understanding with jedi: hover help, go to definition, rename everywhere.

jedi isn't thread-safe, so every jedi call in the app runs on one background thread (JEDI_POOL)."""
import html
import json
import os
import re
import subprocess
import sys
import sysconfig
import threading

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

try:
    import jedi  # type: ignore
except Exception:  # pragma: no cover
    jedi = None

JEDI_POOL = QThreadPool()
JEDI_POOL.setMaxThreadCount(1)
JEDI_POOL.setExpiryTimeout(-1)

_env_cache = {}
_env_lock = threading.Lock()


def environment(interpreter):
    """jedi environment for the Python that will run the file (cached: one helper process each)."""
    if jedi is None or not interpreter:
        return None
    with _env_lock:
        env = _env_cache.get(interpreter)
        if env is None:
            try:
                env = jedi.create_environment(interpreter, safe=False)
            except Exception:
                env = jedi.get_default_environment()
            _env_cache[interpreter] = env
        return env


class _Signals(QObject):
    done = Signal(int, object)


class Job(QRunnable):
    """Runs fn(script) on the jedi thread and emits (req_id, result) — result is None if jedi failed."""

    def __init__(self, req_id, code, path, interpreter, fn, signals):
        super().__init__()
        self.req_id, self.code, self.path, self.interpreter = req_id, code, path, interpreter
        self.fn, self.signals = fn, signals

    def run(self):
        try:
            script = jedi.Script(self.code, path=self.path or None, environment=environment(self.interpreter))
            result = self.fn(script)
        except Exception:
            result = None
        try:
            self.signals.done.emit(self.req_id, result)
        except RuntimeError:     # the editor was closed meanwhile
            pass


class Runner(QObject):
    """One per editor: start jedi jobs and get only the newest answer back."""
    done = Signal(str, object)     # kind, result

    def __init__(self, parent=None):
        super().__init__(parent)
        self._sig = _Signals()
        self._sig.done.connect(self._on_done)
        self._req = 0
        self._kinds = {}

    def start(self, kind, code, path, interpreter, fn):
        if jedi is None:
            self.done.emit(kind, None)
            return
        self._req += 1
        self._kinds = {k: v for k, v in self._kinds.items() if v != kind}
        self._kinds[self._req] = kind
        JEDI_POOL.start(Job(self._req, code, path, interpreter, fn, self._sig))

    def _on_done(self, req_id, result):
        kind = self._kinds.pop(req_id, None)
        if kind is not None:
            self.done.emit(kind, result)


# --------------------------------------------------------------------------- plain-English help
FRIENDLY = {
    # keywords
    "if": "Runs the indented code below only when the condition is true.",
    "elif": "“else if”: checked only when the if (and elifs) above were false.",
    "else": "Runs when none of the if / elif conditions above were true.",
    "for": "Repeats the indented code once for each item: for fruit in fruits:   or   for i in range(10):",
    "while": "Repeats the indented code as long as the condition stays true. Make sure something inside changes it "
             "(or use break), or it runs forever.",
    "break": "Leaves the loop straight away.",
    "continue": "Skips the rest of this turn of the loop and starts the next one.",
    "def": "Creates a function: a named block of code you can run again and again by calling it.",
    "return": "Ends the function and hands a value back to whoever called it.",
    "class": "Creates a class: a blueprint for making objects that have their own data and functions.",
    "import": "Loads a module so you can use it: import random   then   random.randint(1, 6)",
    "from": "Loads just some names from a module: from random import randint   then   randint(1, 6)",
    "as": "Gives something a shorter name: import pygame as pg",
    "in": "Checks if something is inside a list or text (\"a\" in \"cat\"), or picks each item in a for loop.",
    "not": "Flips True to False and False to True.",
    "and": "True only if both sides are true.",
    "or": "True if either side is true. Careful: x == \"a\" or \"b\" is always true; write x in (\"a\", \"b\").",
    "is": "Checks if two things are the very same object. To compare values (numbers, text) use == instead.",
    "True": "The yes / on value.",
    "False": "The no / off value.",
    "None": "Means “nothing here”. Functions that don't return anything give back None.",
    "try": "Runs the code below; if it causes an error, the except part runs instead of crashing.",
    "except": "Runs when the code in try causes an error.",
    "finally": "Always runs at the end of a try, error or not.",
    "with": "Opens something and closes it again for you when the block ends: with open(\"f.txt\") as f:",
    "pass": "Does nothing. Use it where Python needs some code but you have none yet.",
    "lambda": "A tiny function without a name: lambda x: x * 2",
    "global": "Lets a function change a variable that was made outside it.",
    "self": "Inside a class, self is the object the function was called on (self.name is this object's name).",
    "raise": "Causes an error on purpose.",
    "del": "Deletes a variable, or an item from a list or dictionary.",
    "assert": "Stops with an error if the condition is false. Handy for checking your assumptions.",
    # built-in functions
    "print": "Shows text in the Output panel. Separate several things with commas: print(\"Score:\", score)",
    "input": "Waits for the user to type something and gives it back as text. For a number use "
             "int(input(\"How many? \")).",
    "int": "Turns text or a decimal into a whole number: int(\"42\") gives 42.",
    "float": "Turns text or a whole number into a decimal number: float(\"3.5\") gives 3.5.",
    "str": "Turns anything into text: str(42) gives \"42\". Useful for \"Score: \" + str(score).",
    "bool": "Turns a value into True or False.",
    "len": "How many items are in a list, or letters in a text: len(\"cat\") gives 3.",
    "range": "A run of numbers for loops: range(5) is 0,1,2,3,4 and range(1, 7) is 1 to 6.",
    "list": "Makes a list: an ordered collection of items, like [\"rock\", \"paper\", \"scissors\"].",
    "dict": "Makes a dictionary: values looked up by a key, like {\"name\": \"Sam\", \"age\": 12}.",
    "set": "Makes a set: a collection with no duplicates.",
    "tuple": "Makes a tuple: like a list, but it can't be changed.",
    "abs": "The number without its minus sign: abs(-5) gives 5.",
    "round": "Rounds a number: round(3.7) gives 4, round(3.14159, 2) gives 3.14.",
    "min": "The smallest item: min(3, 1, 2) gives 1.",
    "max": "The biggest item: max(3, 1, 2) gives 3.",
    "sum": "Adds up all the numbers in a list.",
    "sorted": "A new list with the items in order.",
    "reversed": "The items in reverse order.",
    "type": "Tells you what kind of value something is: type(5) is int.",
    "open": "Opens a file to read or write: with open(\"save.txt\", \"w\") as f:  f.write(\"hi\")",
    "enumerate": "Loops with a counter: for i, item in enumerate(items):",
    "zip": "Pairs up items from two lists: for name, score in zip(names, scores):",
    "isinstance": "Checks the kind of a value: isinstance(x, int)",
    "chr": "The letter for a number code: chr(65) gives \"A\".",
    "ord": "The number code for a letter: ord(\"A\") gives 65.",
    "exit": "Stops the program.",
    "quit": "Stops the program.",
    # methods
    "append": "Adds an item to the end of a list: items.append(\"sword\")",
    "pop": "Removes an item from a list and gives it back (the last one if you don't say which).",
    "remove": "Removes the first matching item from a list.",
    "insert": "Puts an item into a list at a position: items.insert(0, \"first\")",
    "lower": "The same text in lowercase: \"Rock\".lower() gives \"rock\". Great for comparing what users type.",
    "upper": "The same text in capitals: \"rock\".upper() gives \"ROCK\".",
    "strip": "The text without spaces at the start and end.",
    "split": "Cuts text into a list of words: \"a b c\".split() gives [\"a\", \"b\", \"c\"].",
    "join": "Glues a list of texts together: \", \".join(names)",
    "replace": "The text with one part swapped for another: \"cat\".replace(\"c\", \"b\") gives \"bat\".",
    "startswith": "True if the text starts with the given text.",
    "endswith": "True if the text ends with the given text.",
    "isdigit": "True if the text is only digits, e.g. to check input before int().",
    "keys": "All the keys of a dictionary.",
    "values": "All the values of a dictionary.",
    "items": "Key / value pairs of a dictionary: for key, value in d.items():",
    "get": "Looks up a key in a dictionary, giving None (or a default) instead of an error if it's missing.",
    "format": "Fills values into text. f-strings are easier: f\"Score: {score}\"",
    # modules
    "random.randint": "A random whole number between the two numbers, including both: random.randint(1, 6) is a dice roll.",
    "random.choice": "Picks one random item from a list: random.choice([\"rock\", \"paper\", \"scissors\"])",
    "random.random": "A random decimal from 0 up to (not including) 1.",
    "random.shuffle": "Mixes up the order of a list (changes the list itself).",
    "random.uniform": "A random decimal between two numbers.",
    "time.sleep": "Pauses the program for some seconds: time.sleep(0.5)",
    "time.time": "Seconds since 1970 — subtract two of them to time something.",
    "math.sqrt": "Square root: math.sqrt(16) gives 4.0.",
    "math.pi": "The number π (3.14159…).",
    "math.floor": "Rounds down to a whole number.",
    "math.ceil": "Rounds up to a whole number.",
    "os.path.exists": "True if a file or folder exists.",
    "sys.exit": "Stops the program.",
    "pygame.init": "Starts pygame. Call it once at the top, before anything else from pygame.",
    "pygame.quit": "Shuts pygame down. Call it when your game ends.",
    "pygame.display.set_mode": "Opens the game window: screen = pygame.display.set_mode((800, 600))",
    "pygame.display.set_caption": "Sets the text in the window's title bar.",
    "pygame.display.flip": "Shows everything you've drawn this frame. Call it once at the end of each loop.",
    "pygame.display.update": "Shows what you've drawn (like flip).",
    "pygame.event.get": "Gets everything that happened (keys, clicks, closing the window). Call it every frame or "
                        "the window freezes.",
    "pygame.time.Clock": "Makes a clock to control speed: clock = pygame.time.Clock(), then clock.tick(60) each frame.",
    "pygame.draw.rect": "Draws a rectangle: pygame.draw.rect(screen, (255, 0, 0), (x, y, width, height))",
    "pygame.draw.circle": "Draws a circle: pygame.draw.circle(screen, color, (x, y), radius)",
    "pygame.draw.line": "Draws a line: pygame.draw.line(screen, color, (x1, y1), (x2, y2), width)",
    "pygame.image.load": "Loads a picture file: img = pygame.image.load(\"player.png\")",
    "pygame.key.get_pressed": "Which keys are held down right now: keys[pygame.K_LEFT] is True while ← is held.",
    "pygame.Rect": "A rectangle with x, y, width and height — handy for positions and collisions (colliderect).",
    "pygame.font.SysFont": "Picks a font for text: font = pygame.font.SysFont(None, 36)",
    "ursina.Ursina": "Starts an ursina game: app = Ursina() at the top, app.run() at the end.",
    "ursina.Entity": "Anything in your 3D world: Entity(model=\"cube\", color=color.red, position=(0, 1, 0))",
}


def friendly_for(word, full_name):
    """The plain-English line for a name, or ''. full_name is jedi's (e.g. 'builtins.print', 'random.randint')."""
    if full_name:
        fn = full_name
        for prefix in ("builtins.", "ursina.main.", "ursina.entity."):
            if fn.startswith(prefix):
                fn = fn[len(prefix):]
        fn = re.sub(r"^pygame\.(display|event|time|draw|image|key|font|rect)\.\1\b", r"pygame.\1", fn)
        if fn in FRIENDLY:
            return FRIENDLY[fn]
        if full_name.startswith("builtins.") and word in FRIENDLY:
            return FRIENDLY[word]
        for k in FRIENDLY:
            if "." in k and full_name.endswith("." + k.split(".", 1)[1]) and full_name.split(".")[0] == k.split(".")[0]:
                return FRIENDLY[k]
        return ""
    return FRIENDLY.get(word, "")


def _split_top(s, sep):
    out, depth, cur = [], 0, ""
    quote = None
    for ch in s:
        if quote:
            cur += ch
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == sep and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return out


def plain_signature(sig):
    """'randint(a: int, b: int) -> int'  ->  ('randint(a, b)', 'int')"""
    m = re.match(r"^([\w.]+)\((.*)\)(?:\s*->\s*(.+))?$", sig.strip(), re.S)
    if not m:
        return sig, ""
    name, params, ret = m.group(1), m.group(2), (m.group(3) or "").strip()
    out = []
    for p in _split_top(params, ","):
        p = p.strip()
        if not p or p == "/":
            continue
        default = ""
        parts = _split_top(p, "=")
        if len(parts) > 1:
            default = "=" + "=".join(parts[1:]).strip()
        pname = _split_top(parts[0], ":")[0].strip()
        out.append(pname + default)
    if ret in ("None", "NoReturn") or len(ret) > 40:
        ret = ""
    ret = {"LiteralString": "str"}.get(ret, ret)
    return f"{name}({', '.join(out)})", ret


def _short_doc(doc, limit=420):
    doc = (doc or "").strip()
    if not doc:
        return ""
    para = re.split(r"\n\s*\n", doc)[0]
    para = re.sub(r"\s*\n\s*", " ", para)
    return para if len(para) <= limit else para[:limit - 1].rstrip() + "…"


KIND_WORDS = {"function": "function", "class": "class", "module": "module", "instance": "value",
              "statement": "variable", "param": "parameter", "keyword": "Python keyword", "property": "property"}


def help_info(script, line, col, word):
    """Hover help as a plain dict (runs on the jedi thread)."""
    names = script.help(line, col)
    if not names:
        return None
    n = names[0]
    info = {"word": word, "type": n.type, "full_name": n.full_name or "", "sigs": [], "ret": "", "doc": "",
            "types": [], "where": "", "builtin": False}
    try:
        info["builtin"] = n.in_builtin_module()
    except Exception:
        pass
    if n.type == "keyword":
        return info
    try:
        seen = set()
        for s in n.get_signatures()[:3]:
            sig, ret = plain_signature(s.to_string())
            names = tuple(re.findall(r"[(,]\s*\**(\w+)", sig))
            if names in seen:          # an overload that only differs in types/defaults
                continue
            seen.add(names)
            info["sigs"].append(sig)
            info["ret"] = info["ret"] or ret
    except Exception:
        pass
    try:
        info["doc"] = _short_doc(n.docstring(raw=True))
    except Exception:
        pass
    if n.type in ("statement", "param", "instance"):
        try:
            types = []
            for t in n.infer()[:3]:
                tn = t.name if t.type == "instance" else f"{t.type} {t.name}"
                if tn not in types:
                    types.append(tn)
            info["types"] = types
        except Exception:
            pass
    try:
        if n.module_path and not info["builtin"]:
            info["where"] = f"{os.path.basename(str(n.module_path))} line {n.line}"
    except Exception:
        pass
    return info


TYPE_WORDS = {"str": "text", "int": "a whole number", "float": "a decimal number", "bool": "True / False",
              "list": "a list", "dict": "a dictionary", "tuple": "a tuple", "set": "a set", "NoneType": "None",
              "function": "a function"}


def help_html(info, colors):
    """The tooltip for help_info()'s result (or for a word jedi didn't know, info=None)."""
    word = info["word"]
    friendly = friendly_for(word, info.get("full_name"))
    muted, accent, kw, fn = colors["muted"], colors["accent"], colors["keyword"], colors["function"]
    rows = []
    kind = info.get("type")
    if kind == "keyword":
        head = f"<b style='color:{kw}'>{html.escape(word)}</b>  <span style='color:{muted}'>Python keyword</span>"
        rows.append(head)
        if friendly:
            rows.append(html.escape(friendly))
        elif info.get("doc"):
            rows.append(html.escape(info["doc"]))
        return _wrap(rows)
    sigs = info.get("sigs") or []
    if sigs:
        head = "<br>".join(f"<b style='color:{fn}'>{html.escape(s)}</b>" for s in sigs[:2])
        if info.get("ret"):
            head += f"  <span style='color:{muted}'>→ gives back {html.escape(TYPE_WORDS.get(info['ret'], info['ret']))}</span>"
    else:
        head = f"<b>{html.escape(word)}</b>"
        if info.get("types"):
            t = ", ".join(TYPE_WORDS.get(x, x) for x in info["types"])
            head += f"  <span style='color:{muted}'>holds {html.escape(t)}</span>"
    label = KIND_WORDS.get(kind, kind or "")
    if sigs and kind in ("statement", "instance"):
        label = "function"
    where = info.get("where")
    if info.get("full_name") and "." in info["full_name"] and info.get("builtin") is False and kind == "module":
        label = "module"
    meta = " · ".join(x for x in (label, where) if x)
    if meta:
        head += f"<br><span style='color:{muted}'>{html.escape(meta)}</span>"
    rows.append(head)
    if friendly:
        rows.append(f"<span style='color:{accent}'>✦</span> {html.escape(friendly)}")
    if info.get("doc") and (not friendly or kind in ("function", "class") and not info.get("builtin")):
        rows.append(f"<span style='color:{colors['text_dim']}'>{html.escape(info['doc'])}</span>")
    if where:
        rows.append(f"<span style='color:{muted}'>F12 or Ctrl+click: go to where it's made</span>")
    return _wrap(rows)


def _wrap(rows):
    return "<div style='max-width:520px'>" + "<br>".join(rows) + "</div>"


# --------------------------------------------------------------------------- go to definition
def _python_lib_dirs():
    dirs = []
    for key in ("stdlib", "platstdlib", "purelib", "platlib"):
        try:
            d = sysconfig.get_paths().get(key)
            if d:
                dirs.append(os.path.normcase(os.path.abspath(d)))
        except Exception:
            pass
    return dirs


_lib_cache = {}
_LIB_QUERY = ("import json, sys, sysconfig; p = sysconfig.get_paths(); "
              "print(json.dumps([p.get(k) for k in ('stdlib', 'platstdlib', 'purelib', 'platlib')] + [sys.base_prefix]))")


def python_lib_dirs(interpreter=None):
    """Folders of Python itself and of installed packages, for the Python that runs the user's code (cached).

    That Python has to be asked: in the installed app this process is a bundled runtime with other folders."""
    key = interpreter or ""
    dirs = _lib_cache.get(key)
    if dirs is not None:
        return dirs
    found = set(_python_lib_dirs())
    if interpreter:
        try:
            out = subprocess.run([interpreter, "-I", "-c", _LIB_QUERY], capture_output=True, text=True, timeout=30,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            for d in json.loads(out.stdout.strip().splitlines()[-1]):
                if d:
                    found.add(os.path.normcase(os.path.abspath(d)))
        except Exception:
            pass
    dirs = sorted(found)
    _lib_cache[key] = dirs
    return dirs


def is_library_path(path, interpreter=None):
    """True for files that belong to Python or an installed package (never edited or renamed in)."""
    if not path:
        return False
    low = os.path.normcase(os.path.abspath(path))
    return "site-packages" in low or any(low == d or low.startswith(d.rstrip("\\/") + os.sep)
                                         for d in python_lib_dirs(interpreter))


def definition(script, line, col, interpreter=None):
    """Where the name at (line, col) is made: dict(path, line, col, kind, name, library, builtin) or None."""
    try:
        names = script.goto(line, col, follow_imports=True, follow_builtin_imports=False)
    except Exception:
        names = []
    if not names:
        try:
            names = script.infer(line, col)
        except Exception:
            names = []
    if not names:
        return None
    n = names[0]
    path = str(n.module_path) if n.module_path else ""
    try:
        builtin = n.in_builtin_module() or path.endswith(".pyi")
    except Exception:
        builtin = path.endswith(".pyi")
    library = is_library_path(path, interpreter)
    return {"path": path, "line": n.line or 1, "col": n.column or 0, "kind": n.type, "name": n.name,
            "builtin": builtin, "library": library and not builtin}


# --------------------------------------------------------------------------- rename
def rename_changes(script, line, col, new_name):
    """{path: new_text} for renaming the name at (line, col) everywhere jedi can see it."""
    refactoring = script.rename(line, col, new_name=new_name)
    out = {}
    for path, change in refactoring.get_changed_files().items():
        out[str(path)] = change.get_new_code()
    return out


def references(script, line, col):
    """[(path, line, col)] of every place the name is used (in this project)."""
    out = []
    for n in script.get_references(line, col, include_builtins=False):
        if n.module_path:
            out.append((str(n.module_path), n.line, n.column))
        else:
            out.append(("", n.line, n.column))
    return out
