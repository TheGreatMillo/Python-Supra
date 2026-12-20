"""Mistake spotter: finds common bugs before you run, explains them in plain English and offers quick fixes.

Uses only Python's own `ast` module, so it works offline, instantly and with any Python version.
check(source) -> [Problem] sorted by line. Severity: "error" (will crash), "warning" (probably wrong), "hint".
"""
import ast
import builtins
import difflib
import re
import warnings
from dataclasses import dataclass, field

ERROR, WARNING, HINT = "error", "warning", "hint"
RANK = {ERROR: 0, WARNING: 1, HINT: 2}
MAX_PROBLEMS = 150
MAX_SOURCE = 2_000_000       # bigger files aren't checked at all
MAX_FULL = 150_000           # bigger files get the syntax check only (keeps typing smooth)

BUILTIN_NAMES = set(dir(builtins)) | {
    "__file__", "__name__", "__doc__", "__builtins__", "__spec__", "__loader__", "__package__", "__path__",
    "__annotations__", "__dict__", "__module__", "__qualname__", "__class__", "__debug__", "WindowsError"}

# modules people use without importing: "random isn't imported" instead of "random isn't defined"
KNOWN_MODULES = {
    "random", "math", "time", "os", "sys", "json", "re", "string", "datetime", "turtle", "pygame", "ursina",
    "tkinter", "csv", "pathlib", "itertools", "collections", "functools", "copy", "statistics", "socket",
    "threading", "subprocess", "sqlite3", "shutil", "glob", "pickle", "typing", "dataclasses", "decimal",
    "fractions", "calendar", "platform", "uuid", "hashlib", "base64", "textwrap", "pprint", "timeit", "numpy",
    "requests", "PIL", "winsound", "webbrowser", "urllib", "secrets", "array", "heapq", "bisect", "enum", "abc",
}

# (fewest, most) positional values, and an example. Checked only when the name means the real thing.
KNOWN_CALLS = {
    "input": (0, 1, 'input() takes one message, e.g. input("Rock, paper or scissors? ")'),
    "len": (1, 1, None), "abs": (1, 1, None), "int": (0, 2, None), "float": (0, 1, None), "bool": (0, 1, None),
    "str": (0, 3, None), "chr": (1, 1, None), "ord": (1, 1, None), "round": (1, 2, None), "sum": (1, 2, None),
    "range": (1, 3, "range(stop), range(start, stop) or range(start, stop, step)"),
    "divmod": (2, 2, None), "pow": (2, 3, None), "isinstance": (2, 2, None), "list": (0, 1, None),
    "tuple": (0, 1, None), "set": (0, 1, None), "sorted": (1, 1, None), "reversed": (1, 1, None),
    "enumerate": (1, 2, None), "any": (1, 1, None), "all": (1, 1, None), "hex": (1, 1, None), "bin": (1, 1, None),
    "random.randint": (2, 2, "random.randint(lowest, highest), e.g. random.randint(1, 3)"),
    "random.randrange": (1, 3, None),
    "random.choice": (1, 1, 'random.choice takes one list, e.g. random.choice(["rock", "paper", "scissors"])'),
    "random.random": (0, 0, None), "random.uniform": (2, 2, None), "random.shuffle": (1, 1, None),
    "random.sample": (2, 2, None), "random.seed": (0, 2, None),
    "time.sleep": (1, 1, "time.sleep(seconds), e.g. time.sleep(0.5)"), "time.time": (0, 0, None),
    "math.sqrt": (1, 1, None), "math.floor": (1, 1, None), "math.ceil": (1, 1, None), "math.sin": (1, 1, None),
    "math.cos": (1, 1, None), "math.tan": (1, 1, None), "math.radians": (1, 1, None),
    "math.degrees": (1, 1, None), "math.atan2": (2, 2, None), "math.pow": (2, 2, None),
    "math.factorial": (1, 1, None), "math.dist": (2, 2, None), "math.log": (1, 2, None),
    "pygame.init": (0, 0, None), "pygame.quit": (0, 0, None), "pygame.display.flip": (0, 0, None),
    "pygame.display.set_caption": (1, 2, None), "pygame.time.Clock": (0, 0, None),
}
# functions that are useless (or wrong) without (): `choice = input`, `pygame.display.flip`
CALL_ME = {"input", "print", "len", "str", "int", "float", "range", "sorted", "sum", "max", "min", "abs",
           "round", "list", "open", "exit", "quit"}
SHADOWED = {"list", "str", "int", "float", "dict", "set", "input", "print", "len", "sum", "max", "min",
            "range", "sorted", "round", "type", "open", "tuple", "bool", "abs"}
EXIT_CALLS = {"exit", "quit", "sys.exit", "os._exit", "pygame.quit_and_exit"}


@dataclass
class Problem:
    line: int                 # 1-based
    col: int                  # 0-based, in characters
    end_line: int
    end_col: int
    severity: str
    message: str
    fix: tuple = None         # (label, [(line, col, end_line, end_col, new_text), ...]) 1-based lines
    detail: str = ""          # Python's own wording, for syntax errors
    key: tuple = field(default=(), repr=False)


# --------------------------------------------------------------------------- syntax errors in plain English
def _friendly_syntax(msg, line_text):
    m = msg or "invalid syntax"
    rules = [
        (r"Maybe you meant '==' or ':=' instead of '='", "To compare, use two equals signs ==. One = is for "
                                                          "setting a value (score = 5)."),
        (r"expected ':'", "Add a colon : at the end of this line (after if / for / while / def / else …)."),
        (r"unterminated triple-quoted string", 'A """ text block is never closed: add the closing """.'),
        (r"unterminated string literal", "This text is missing its closing quote."),
        (r"'(\(|\[|\{)' was never closed", "This {0} is never closed: add the matching {1}."),
        (r"unmatched '(\)|\]|\})'", "There's an extra {0} here with no opening bracket to match."),
        (r"closing parenthesis '(.)' does not match opening parenthesis '(.)'",
         "The {0} doesn't match the {1} it closes. Check which kind of bracket you meant."),
        (r"expected an indented block after '?(\w+)'? (?:statement|definition|block)? ?on line (\d+)",
         "The code that belongs to the {0} on line {1} must be indented (4 spaces in)."),
        (r"expected an indented block", "This block needs indented code under it (4 spaces in). Use pass if "
                                        "it should do nothing yet."),
        (r"unexpected indent", "This line is indented but shouldn't be: remove the extra spaces at the start."),
        (r"unindent does not match any outer indentation level",
         "The spaces at the start of this line don't line up with the lines above. Tip: Shift+Alt+F tidies it."),
        (r"inconsistent use of tabs and spaces", "This line mixes tabs and spaces. Shift+Alt+F (Tidy) fixes it."),
        (r"Missing parentheses in call to 'print'", 'print needs brackets in Python 3: print("hi")'),
        (r"invalid character '(.)' \(U\+201[CDEF89]\)", "This line has a curly quote {0}. Use a straight quote "
                                                        "(\" or ') instead (they often come from copying text)."),
        (r"invalid character '(.)'", "The character {0} can't be used in code here."),
        (r"invalid non-printable character", "There's an invisible character on this line (often from copied "
                                             "text). Delete and retype the line."),
        (r"cannot assign to function call", "You can only put a name on the left of =, like result = f(x)."),
        (r"cannot assign to (literal|expression)", "Only a name can go on the left of =, like score = 5. To "
                                                   "compare, use ==."),
        (r"invalid decimal literal", "Names can't start with a number (use place_2nd, not 2nd_place)."),
        (r"'return' outside function", "return can only be used inside a def function."),
        (r"'break' outside loop", "break only works inside a for or while loop."),
        (r"'continue' not properly in loop", "continue only works inside a for or while loop."),
        (r"expected 'except' or 'finally' block", "A try: needs an except: (or finally:) block after it."),
        (r"invalid syntax\. Perhaps you forgot a comma", "Looks like a comma is missing between two values."),
        (r"'(\w+)' is an illegal expression for augmented assignment", "Only a name can go before += or -=."),
        (r"unicodeescape", "A backslash in text starts a special code (like \\U or \\n). For file paths use a raw "
                           "string r\"C:\\Users\\…\" or forward slashes \"C:/Users/…\"."),
        (r"f-string", "There's a problem inside this f-string's { } part."),
        (r"^invalid syntax$", "Python can't understand this line. Check for a missing bracket, quote, comma or "
                              "colon, or a misspelled keyword."),
    ]
    closers = {"(": ")", "[": "]", "{": "}"}
    for pat, text in rules:
        mm = re.search(pat, m)
        if mm:
            groups = list(mm.groups())
            if "{1}" in text and len(groups) == 1:
                groups.append(closers.get(groups[0], ""))
            try:
                return text.format(*groups)
            except (IndexError, KeyError):
                return text
    return m[0].upper() + m[1:] if m else "Python can't understand this line."


# --------------------------------------------------------------------------- helpers
def _dotted(node):
    """`pygame.display.flip` for Attribute chains on a Name, else None."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _is_str(node):
    return isinstance(node, (ast.Constant,)) and isinstance(node.value, str) or isinstance(node, ast.JoinedStr)


def _is_num(node):
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        node = node.operand
    return isinstance(node, ast.Constant) and type(node.value) in (int, float)


class _Checker:
    def __init__(self, source):
        self.src = source
        self.lines = source.split("\n")
        self._enc = {}
        self.out = []
        self.seen = set()

    # positions ---------------------------------------------------------------
    def cc(self, lineno, bcol):
        """ast columns are UTF-8 byte offsets; convert to characters."""
        if not 1 <= lineno <= len(self.lines):
            return bcol
        s = self.lines[lineno - 1]
        if s.isascii():
            return bcol
        b = self._enc.get(lineno)
        if b is None:
            b = self._enc[lineno] = s.encode("utf-8")
        return len(b[:bcol].decode("utf-8", "ignore"))

    def span(self, node):
        end_line = getattr(node, "end_lineno", None) or node.lineno
        end_col = getattr(node, "end_col_offset", None)
        end_col = self.cc(end_line, end_col) if end_col is not None else len(self.lines[node.lineno - 1])
        return node.lineno, self.cc(node.lineno, node.col_offset), end_line, end_col

    def seg(self, node):
        return ast.get_source_segment(self.src, node) or ""

    def add(self, node, severity, message, fix=None, key=None, first_line_only=False):
        line, col, end_line, end_col = self.span(node) if not isinstance(node, tuple) else node
        if first_line_only and end_line != line:
            end_line, end_col = line, len(self.lines[line - 1])
        k = key or (line, col, message)
        if k in self.seen or len(self.out) >= MAX_PROBLEMS:
            return
        self.seen.add(k)
        self.out.append(Problem(line, col, end_line, end_col, severity, message, fix))

    def replace_fix(self, label, node, text):
        line, col, end_line, end_col = self.span(node)
        return label, [(line, col, end_line, end_col, text)]

    # main --------------------------------------------------------------------
    def run(self, tree):
        self.tree = tree
        self.parents = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                self.parents[child] = node
        self._collect()
        for check in (self.undefined_names, self.used_before_defined, self.missing_brackets,
                      self.always_true_or, self.pointless_compare, self.is_literal, self.endless_loops,
                      self.call_arguments, self.text_maths, self.method_self, self.shadowing,
                      self.input_as_number, self.unreachable, self.unused_imports, self.frozen_game_loop):
            try:
                check()
            except Exception:   # a rule must never break the editor
                pass
        return self.out

    def _collect(self):
        tree = self.tree
        self.bound, self.star = set(), False
        self.bind_count = {}
        self.imports = {}          # local name -> module path ("random", "random.randint" for from-imports)
        self.import_nodes = []
        self.globals_declared = set()
        self.loads = set()
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Name):
                if isinstance(node.ctx, (ast.Store, ast.Del)):
                    names.append(node.id)
                else:
                    self.loads.add(node.id)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.append(node.name)
                names += [p.name for p in getattr(node, "type_params", []) or []]
            elif isinstance(node, ast.arg):
                names.append(node.arg)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                self.import_nodes.append(node)
                for a in node.names:
                    if a.name == "*":
                        self.star = True
                        continue
                    local = a.asname or a.name.split(".")[0]
                    names.append(local)
                    if isinstance(node, ast.Import):
                        self.imports[local] = a.name if a.asname else local
                    elif node.module and not node.level:
                        self.imports[local] = f"{node.module}.{a.name}"
            elif isinstance(node, ast.ExceptHandler) and node.name:
                names.append(node.name)
            elif isinstance(node, (ast.Global, ast.Nonlocal)):
                names += node.names
                self.globals_declared.update(node.names)
            elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
                names.append(node.name)
            elif isinstance(node, ast.MatchMapping) and node.rest:
                names.append(node.rest)
            elif type(node).__name__ in ("TypeVar", "ParamSpec", "TypeVarTuple"):
                names.append(node.name)
            for n in names:
                self.bound.add(n)
                self.bind_count[n] = self.bind_count.get(n, 0) + 1
        # top-level functions and classes (for argument checks and exit detection)
        self.funcs, self.classes = {}, {}
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and self.bind_count.get(node.name) == 1:
                self.funcs[node.name] = node
            elif isinstance(node, ast.ClassDef) and self.bind_count.get(node.name) == 1:
                self.classes[node.name] = node
        self.exit_funcs = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and self._has_exit(node.body, loop=False):
                self.exit_funcs.add(node.name)

    def real(self, dotted):
        """'random.randint' if this name really means that (imported and not reused), else None."""
        if not dotted:
            return None
        head, _, rest = dotted.partition(".")
        if head in self.imports:
            if self.bind_count.get(head, 0) != 1:
                return None
            full = self.imports[head]
            return full + ("." + rest if rest else "")
        if not rest and head in BUILTIN_NAMES and head not in self.bound:
            return head
        return None

    # rules -------------------------------------------------------------------
    def undefined_names(self):
        if self.star:
            return
        candidates = sorted((self.bound | BUILTIN_NAMES) - {"_"})
        for node in ast.walk(self.tree):
            if not (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)):
                continue
            name = node.id
            if name in self.bound or name in BUILTIN_NAMES:
                continue
            parent = self.parents.get(node)
            fix = None
            if name in KNOWN_MODULES and isinstance(parent, ast.Attribute):
                msg = f"{name} isn't imported yet. Add  import {name}  at the top of the file."
                fix = (f"Add 'import {name}' at the top", [self._import_edit(f"import {name}")])
            else:
                close = difflib.get_close_matches(name, candidates, n=1, cutoff=0.75)
                if close:
                    msg = f"{name} isn't defined. Did you mean {close[0]}?"
                    fix = (f"Change to {close[0]}", [(*self.span(node)[:4], close[0])])
                elif re.fullmatch(r"[A-Za-z]+", name) and self._is_value_position(node) and self._looks_like_word(
                        node):
                    msg = (f"{name} isn't defined. If you meant the word {name}, put it in quotes: \"{name}\"")
                    fix = (f'Put "{name}" in quotes', [(*self.span(node)[:4], f'"{name}"')])
                else:
                    msg = f"{name} isn't defined. Python only knows names you've created first (with =, def or " \
                          f"import)."
            self.add(node, ERROR, msg, fix)

    def _looks_like_word(self, node):
        """`rock` meant as the word "rock": it also appears in the program's text, or sits next to text."""
        if not hasattr(self, "_strings"):
            self._strings = " ".join(n.value.lower() for n in ast.walk(self.tree)
                                     if isinstance(n, ast.Constant) and isinstance(n.value, str))
        if re.search(r"\b" + re.escape(node.id.lower()) + r"\b", self._strings):
            return True
        p = self.parents.get(node)
        if isinstance(p, ast.Call) and _dotted(p.func) in ("input", "print"):
            return True
        if isinstance(p, ast.Compare):
            if not hasattr(self, "_text_names"):     # names that hold text: x = "…" / x = input(…).lower()
                self._text_names = set()
                for n in ast.walk(self.tree):
                    if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                        v = n.value
                        while isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute):
                            v = v.func.value          # input(...).lower().strip()
                        if _is_str(v) or (isinstance(v, ast.Call) and _dotted(v.func) == "input"):
                            self._text_names.add(n.targets[0].id)
            return any(_is_str(s) or (isinstance(s, ast.Name) and s.id in self._text_names)
                       for s in [p.left] + p.comparators)
        return False

    def _is_value_position(self, node):
        p = self.parents.get(node)
        return isinstance(p, (ast.Compare, ast.Assign, ast.Call, ast.List, ast.Tuple, ast.Set, ast.Return,
                              ast.keyword, ast.Dict))

    def _import_edit(self, line):
        body = self.tree.body
        insert_line = 1
        i = 0
        if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
                and isinstance(body[0].value.value, str):
            insert_line = body[0].end_lineno + 1
            i = 1
        while i < len(body) and isinstance(body[i], (ast.Import, ast.ImportFrom)):
            insert_line = body[i].end_lineno + 1
            i += 1
        if insert_line == 1:
            # keep a shebang / encoding line first
            while insert_line <= len(self.lines) and self.lines[insert_line - 1].startswith("#!"):
                insert_line += 1
        return insert_line, 0, insert_line, 0, line + "\n"

    def used_before_defined(self):
        first_bind = {}
        for i, stmt in enumerate(self.tree.body):
            for n in self._module_bindings(stmt):
                first_bind.setdefault(n, i)
        for i, stmt in enumerate(self.tree.body):
            for node in self._module_loads(stmt):
                j = first_bind.get(node.id)
                if j is not None and j > i and node.id not in BUILTIN_NAMES and node.id not in self.globals_declared:
                    later = self.tree.body[j].lineno
                    self.add(node, ERROR, f"{node.id} is used here, but it's only created on line {later}. Python "
                                          f"runs from top to bottom, so move that code above this line.")

    def _module_bindings(self, stmt):
        out = []
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return [stmt.name]
        for node in self._walk_no_defs(stmt):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                out.append(node.id)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                out += [a.asname or a.name.split(".")[0] for a in node.names]
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                out.append(node.name)
            elif isinstance(node, ast.ExceptHandler) and node.name:
                out.append(node.name)
        return out

    def _module_loads(self, stmt):
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            nodes = [d for d in stmt.decorator_list] + list(stmt.args.defaults) + \
                    [d for d in stmt.args.kw_defaults if d is not None]
            out = []
            for n in nodes:
                out += [x for x in ast.walk(n) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load)]
            return out
        return [n for n in self._walk_no_defs(stmt) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)]

    def _walk_no_defs(self, node):
        """Walk a statement without going into function / lambda bodies (they run later)."""
        stack = [node]
        while stack:
            n = stack.pop()
            yield n
            for child in ast.iter_child_nodes(n):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                    yield child
                    continue
                stack.append(child)

    def _callable_name(self, node, include_user=False):
        d = _dotted(node)
        if not d:
            return None
        if isinstance(node, ast.Name):
            if d in CALL_ME and d not in self.bound:
                return d
            if include_user and d in self.funcs:
                return d
            return None
        real = self.real(d)
        if real and (real in KNOWN_CALLS or real.startswith("pygame.") or real.split(".")[0] in
                     ("random", "math", "time", "os", "sys")):
            if real in KNOWN_CALLS or d.split(".")[-1] in ("flip", "update", "quit", "init", "get", "tick",
                                                         "time", "random", "exit"):
                return d
        return None

    def missing_brackets(self):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                name = self._callable_name(node.value)
                if name:
                    target = self.seg(node.targets[0]) or "it"
                    what = "what the user types" if name == "input" else "the answer"
                    msg = (f"{name} needs brackets to run: {name}(). Without them, {target} holds the function "
                           f"itself, not {what}.")
                    self.add(node.value, WARNING, msg, (f"Add () after {name}", [self._after(node.value, "()")]))
            elif isinstance(node, ast.Compare):
                for side in [node.left] + node.comparators:
                    name = self._callable_name(side)
                    if name:
                        self.add(side, WARNING, f"{name} needs brackets to run: {name}(). Comparing the function "
                                                f"itself never matches.",
                                 (f"Add () after {name}", [self._after(side, "()")]))
            elif isinstance(node, ast.Expr) and isinstance(node.value, (ast.Name, ast.Attribute)):
                d = _dotted(node.value)
                if not d:
                    continue
                name = self._callable_name(node.value, include_user=True)
                if name:
                    self.add(node.value, WARNING, f"This line does nothing: to run {d}, add brackets: {d}()",
                             (f"Add () after {d}", [self._after(node.value, "()")]))
                elif isinstance(node.value, ast.Attribute):
                    self.add(node.value, WARNING, f"This line does nothing. If {d} is a function, add brackets to "
                                                  f"run it: {d}()   To show a value, use print({d}).",
                             (f"Add () after {d}", [self._after(node.value, "()")]))
                elif isinstance(node.value, ast.Name) and node.value.id in self.bound:
                    self.add(node.value, WARNING, f"This line just mentions {d} and does nothing. To show it, use "
                                                  f"print({d}).",
                             (f"Change to print({d})", [(*self.span(node.value)[:4], f"print({d})")]))

    def _after(self, node, text):
        _, _, end_line, end_col = self.span(node)
        return end_line, end_col, end_line, end_col, text

    def always_true_or(self):
        for node in ast.walk(self.tree):
            if not (isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or)):
                continue
            first = node.values[0]
            if not (isinstance(first, ast.Compare) and len(first.ops) == 1 and isinstance(first.ops[0], ast.Eq)):
                continue
            left = self.seg(first.left)
            options = [self.seg(first.comparators[0])]
            bad = None
            simple = True
            for v in node.values[1:]:
                if isinstance(v, ast.Constant) and v.value not in (None, False, 0, "", b""):
                    bad = bad or v
                    options.append(self.seg(v))
                elif isinstance(v, ast.Compare) and len(v.ops) == 1 and isinstance(v.ops[0], ast.Eq) \
                        and self.seg(v.left) == left:
                    options.append(self.seg(v.comparators[0]))
                else:
                    simple = False
            if bad is None:
                continue
            word = self.seg(bad)
            msg = (f"This is always true: {word} on its own counts as True. Write {left} == "
                   f"{options[0]} or {left} == {word}, or {left} in ({', '.join(options)})")
            fix = None
            if simple and left:
                fix = (f"Change to {left} in (…)", [(*self.span(node)[:4], f"{left} in ({', '.join(options)})")])
            self.add(node, WARNING, msg, fix)

    def pointless_compare(self):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Compare):
                cmp = node.value
                fix = None
                if len(cmp.ops) == 1 and isinstance(cmp.ops[0], ast.Eq) and \
                        isinstance(cmp.left, (ast.Name, ast.Attribute, ast.Subscript)):
                    text = self.seg(cmp)
                    left = self.seg(cmp.left)
                    rest = text[len(left):]
                    if rest.lstrip().startswith("=="):
                        new = left + rest.replace("==", "=", 1)
                        fix = ("Change == to =", [(*self.span(cmp)[:4], new)])
                self.add(cmp, WARNING, "This line compares but doesn't do anything with the answer. To set a value "
                                       "use one = (score = 5); to check something use if score == 5:", fix)

    def is_literal(self):
        for node in ast.walk(self.tree):
            if not isinstance(node, ast.Compare):
                continue
            sides = [node.left] + node.comparators
            for i, op in enumerate(node.ops):
                if not isinstance(op, (ast.Is, ast.IsNot)):
                    continue
                a, b = sides[i], sides[i + 1]
                lit = [s for s in (a, b) if isinstance(s, ast.Constant) and not isinstance(s.value, bool)
                       and s.value is not None and s.value is not Ellipsis]
                if lit:
                    eq = "!=" if isinstance(op, ast.IsNot) else "=="
                    word = "is not" if isinstance(op, ast.IsNot) else "is"
                    text = self.seg(node)
                    left = self.seg(a)
                    fix = None
                    pos = text.find(f" {word} ", len(self.seg(node.left)) if i == 0 else 0)
                    if pos != -1 and len(node.ops) == 1:
                        fix = (f"Change {word} to {eq}", [(*self.span(node)[:4],
                                                          text[:pos] + f" {eq} " + text[pos + len(word) + 2:])])
                    self.add(node, WARNING, f"Use {eq} to compare values. '{word}' checks whether two things are the "
                                            f"very same object, which isn't reliable for text and numbers.", fix)

    def _has_exit(self, body, loop=True, depth=0):
        """Does this code contain a way out: break (for this loop), return, raise, sys.exit()…?"""
        for stmt in body:
            for node in self._walk_loop_level(stmt, loop):
                if loop and isinstance(node, ast.Break):
                    return True
                if isinstance(node, (ast.Return, ast.Raise)):
                    return True
                if isinstance(node, ast.Call):
                    d = _dotted(node.func) or ""
                    exits = getattr(self, "exit_funcs", ())
                    if d in EXIT_CALLS or d.endswith("sys.exit") or d.endswith("._exit") or d.split(".")[-1] in exits:
                        return True
        return False

    def _walk_loop_level(self, stmt, loop):
        """Walk, but don't count `break` inside inner loops (they only end the inner loop), nor go into defs."""
        stack = [(stmt, False)]
        while stack:
            n, inner = stack.pop()
            if isinstance(n, ast.Break) and inner:
                continue
            yield n
            for child in ast.iter_child_nodes(n):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                    continue
                stack.append((child, inner or (loop and isinstance(n, (ast.For, ast.While, ast.AsyncFor))
                                               and child in n.body + n.orelse)))

    def endless_loops(self):
        for node in ast.walk(self.tree):
            if not isinstance(node, ast.While) or node.orelse:
                continue
            body_nodes = [n for s in node.body for n in self._walk_loop_level(s, True)]
            if self._has_exit(node.body):
                continue
            calls = [n for n in body_nodes if isinstance(n, ast.Call)]
            waits = any((_dotted(c.func) or "").split(".")[-1] in ("input", "sleep", "get", "wait", "tick", "run",
                                                                   "mainloop", "update", "flip")
                        for c in calls)
            test = node.test
            is_true = isinstance(test, ast.Constant) and bool(test.value) is True
            if is_true:
                if any((_dotted(c.func) or "") == "input" for c in calls):
                    continue        # waits for the user each time; they can stop it
                if waits:
                    continue        # games / timers: an endless loop is the point
                self.add((node.lineno, self.cc(node.lineno, node.col_offset), node.lineno,
                          self.cc(node.lineno, node.col_offset) + 5), WARNING,
                         "This loop never ends: there's no break inside it. Your program will repeat this forever "
                         "(and print nonstop if it prints). Add a break for when it should stop.")
                continue
            names = {n.id for n in ast.walk(test) if isinstance(n, ast.Name)}
            if not names or any(isinstance(n, (ast.Attribute, ast.Subscript, ast.Call)) for n in ast.walk(test)):
                continue
            changed = False
            for n in body_nodes:
                if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)) and n.id in names:
                    changed = True
                elif isinstance(n, ast.Call):
                    if isinstance(n.func, ast.Attribute) and _dotted(n.func.value) in names:
                        changed = True      # e.g. items.pop()
                    elif isinstance(n.func, ast.Name) and n.func.id in self.funcs:
                        changed = True      # a function might change it (global)
                    elif any(isinstance(a, ast.Name) and a.id in names for a in n.args) and not (
                            isinstance(n.func, ast.Name) and n.func.id in BUILTIN_NAMES and n.func.id not in self.bound
                            and n.func.id not in ("next", "setattr", "delattr", "exec", "eval")):
                        changed = True      # passed to a function that might change it (print() can't)
                elif isinstance(n, ast.NamedExpr) and n.target.id in names:
                    changed = True
            if not changed and not waits:
                name = sorted(names)[0]
                self.add((node.lineno, self.cc(node.lineno, node.col_offset), node.lineno,
                          self.cc(node.lineno, node.col_offset) + 5), WARNING,
                         f"This loop never ends: {name} never changes inside it, so the condition stays the same "
                         f"forever. Change {name} inside the loop (e.g. {name} += 1).")

    def call_arguments(self):
        for node in ast.walk(self.tree):
            if not isinstance(node, ast.Call):
                continue
            if any(isinstance(a, ast.Starred) for a in node.args) or any(k.arg is None for k in node.keywords):
                continue
            d = _dotted(node.func)
            sig = None
            if isinstance(node.func, ast.Name) and d in self.funcs:
                sig = self._sig(self.funcs[d].args), d
            elif isinstance(node.func, ast.Name) and d in self.classes:
                cls = self.classes[d]
                if cls.decorator_list or cls.keywords:
                    continue
                init = next((b for b in cls.body if isinstance(b, ast.FunctionDef) and b.name == "__init__"), None)
                if init is not None:
                    sig = self._sig(init.args, drop_first=True), d
                elif not cls.bases:
                    sig = ((0, 0, [], set(), False), d)
            elif isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) \
                    and node.func.value.id == "self":
                cls = self._enclosing_class(node)
                if cls is not None and not cls.bases:
                    meth = next((b for b in cls.body if isinstance(b, ast.FunctionDef) and b.name == node.func.attr
                                 and not b.decorator_list), None)
                    if meth is not None:
                        sig = self._sig(meth.args, drop_first=True), node.func.attr
            if sig:
                self._check_sig(node, *sig)
                continue
            real = self.real(d)
            if real in KNOWN_CALLS:
                lo, hi, example = KNOWN_CALLS[real]
                n = len(node.args)
                label = d
                if n > hi:
                    if real == "input":
                        msg = (f"input() takes one message, but you gave {n}. Join them into one, e.g. "
                               f"input(\"Rock, paper or scissors? \")")
                    else:
                        msg = f"{label}() takes {self._count(hi)} but you gave {n}." + (f" Use {example}" if example
                                                                                         else "")
                    self.add(node, ERROR, msg, first_line_only=True)
                elif n < lo and not node.keywords:
                    msg = f"{label}() needs {self._count(lo)} but you gave {n}." + (f" Use {example}" if example
                                                                                   else "")
                    self.add(node, ERROR, msg, first_line_only=True)

    @staticmethod
    def _count(n):
        return "no values" if n == 0 else "1 value" if n == 1 else f"{n} values"

    def _enclosing_class(self, node):
        p = self.parents.get(node)
        while p is not None and not isinstance(p, ast.ClassDef):
            p = self.parents.get(p)
        return p

    @staticmethod
    def _sig(args, drop_first=False):
        pos = list(args.posonlyargs) + list(args.args)
        n_def = len(args.defaults)
        if drop_first and pos:
            pos = pos[1:]
        required = max(0, len(pos) - n_def)
        max_pos = None if args.vararg else len(pos)
        names = [a.arg for a in pos]
        kw_names = {a.arg for a in args.kwonlyargs}
        return required, max_pos, names, kw_names, args.kwarg is not None

    def _check_sig(self, call, sig, name):
        required, max_pos, names, kw_names, has_kwargs = sig
        n = len(call.args)
        kws = [k.arg for k in call.keywords]
        listing = f" ({', '.join(names)})" if names else ""
        if max_pos is not None and n > max_pos:
            if max_pos == 0:
                msg = f"{name}() doesn't take any values, but you gave {n}."
            else:
                msg = f"{name}() takes {self._count(max_pos)}{listing} but you gave {n}."
            self.add(call, ERROR, msg, first_line_only=True)
            return
        filled = set(names[:n]) | {k for k in kws if k in names}
        missing = [p for p in names[:required] if p not in filled]
        if missing:
            self.add(call, ERROR, f"{name}() needs {self._count(required)}{listing} but you gave "
                                  f"{len(filled)}. Missing: {', '.join(missing)}.", first_line_only=True)
            return
        if not has_kwargs:
            for k in kws:
                if k not in names and k not in kw_names:
                    close = difflib.get_close_matches(k, names + sorted(kw_names), n=1)
                    self.add(call, ERROR, f"{name}() has no option called {k}." +
                             (f" Did you mean {close[0]}?" if close else ""), first_line_only=True)

    def text_maths(self):
        verbs = {ast.Sub: "subtract", ast.Div: "divide", ast.FloorDiv: "divide", ast.Pow: "raise", ast.Mult: "multiply"}
        for node in ast.walk(self.tree):
            if not isinstance(node, ast.BinOp):
                continue
            a, b = node.left, node.right
            if isinstance(node.op, ast.Div):
                parent = self.parents.get(node)
                if isinstance(parent, ast.BinOp) and isinstance(parent.op, ast.Div):
                    continue            # the whole "A"/"B"/"C" chain is reported once, from the top
                parts = self._flatten_div(node)
                if len(parts) > 1 and all(_is_str(x) for x in parts):
                    items = ", ".join(self.seg(x) for x in parts)
                    self.add(node, ERROR, f"You can't divide text by text. To list choices, use a list: [{items}]",
                             ("Make it a list", [(*self.span(node)[:4], f"[{items}]")]))
                    continue
            if _is_str(a) and _is_str(b) and type(node.op) in verbs and not isinstance(node.op, ast.Div):
                self.add(node, ERROR, f"You can't {verbs[type(node.op)]} text by text.")
            elif isinstance(node.op, ast.Add) and ((_is_str(a) and _is_num(b)) or (_is_num(a) and _is_str(b))):
                num = self.seg(b if _is_num(b) else a)
                self.add(node, ERROR, f"You can't add text and a number. Turn the number into text with "
                                      f"str({num}), or use an f-string like f\"Score: {{score}}\".")

    def _flatten_div(self, node):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            return self._flatten_div(node.left) + self._flatten_div(node.right)
        return [node]

    def method_self(self):
        for cls in ast.walk(self.tree):
            if not isinstance(cls, ast.ClassDef):
                continue
            for fn in cls.body:
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                if any(_dotted(d) == "staticmethod" for d in fn.decorator_list):
                    continue
                a = fn.args
                if not (a.posonlyargs or a.args or a.vararg):
                    line = self.lines[fn.lineno - 1]
                    m = re.search(r"def\s+" + re.escape(fn.name) + r"\s*\(", line)
                    fix = None
                    if m:
                        col = m.end()
                        fix = ("Add self", [(fn.lineno, col, fn.lineno, col, "self" if line[col:col + 1] == ")"
                                             else "self, ")])
                    first = "cls" if any(_dotted(d) == "classmethod" for d in fn.decorator_list) else "self"
                    self.add((fn.lineno, self.cc(fn.lineno, fn.col_offset), fn.lineno, len(line.rstrip())), ERROR,
                             f"Methods inside a class need {first} first: def {fn.name}({first}):", fix)

    def shadowing(self):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node.id in SHADOWED:
                self.add(node, WARNING, f"Naming something {node.id} hides Python's own {node.id}(), so using "
                                        f"{node.id}() later breaks. Pick another name, like my_{node.id}.",
                         key=("shadow", node.id))

    def input_as_number(self):
        texts = {}
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                name = node.targets[0].id
                v = node.value
                if isinstance(v, ast.Call) and _dotted(v.func) == "input" and "input" not in self.bound:
                    texts.setdefault(name, []).append(v)
                else:
                    texts.setdefault(name, []).append(None)
            elif isinstance(node, (ast.AugAssign, ast.AnnAssign)) and isinstance(node.target, ast.Name):
                texts.setdefault(node.target.id, []).append(None)
            elif isinstance(node, (ast.For, ast.comprehension)):
                for n in ast.walk(node.target):
                    if isinstance(n, ast.Name):
                        texts.setdefault(n.id, []).append(None)
        text_vars = {k: v[0] for k, v in texts.items() if v and all(x is not None for x in v)
                     and self.bind_count.get(k, 0) == len(v)}
        if not text_vars:
            return

        def fix_for(name):
            call = text_vars[name]
            line, col, end_line, end_col = self.span(call)
            return (f"Use int(input(…)) for {name}", [(end_line, end_col, end_line, end_col, ")"),
                                                     (line, col, line, col, "int(")])

        for node in ast.walk(self.tree):
            if isinstance(node, ast.Compare):
                sides = [node.left] + node.comparators
                for i, op in enumerate(node.ops):
                    a, b = sides[i], sides[i + 1]
                    var = next((s.id for s in (a, b) if isinstance(s, ast.Name) and s.id in text_vars), None)
                    num = any(_is_num(s) for s in (a, b))
                    if not (var and num):
                        continue
                    if isinstance(op, (ast.Lt, ast.Gt, ast.LtE, ast.GtE)):
                        self.add(node, ERROR, f"{var} is text, because input() always gives text, so it can't be "
                                              f"compared with a number. Use {var} = int(input(…)).", fix_for(var))
                    elif isinstance(op, (ast.Eq, ast.NotEq)):
                        self.add(node, WARNING, f"{var} is text (input() always gives text), so it never equals a "
                                                f"number. Use {var} = int(input(…)).", fix_for(var))
            elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Div, ast.FloorDiv,
                                                                       ast.Mod, ast.Pow)):
                a, b = node.left, node.right
                var = next((s.id for s in (a, b) if isinstance(s, ast.Name) and s.id in text_vars), None)
                if var and any(_is_num(s) for s in (a, b)) and not (isinstance(node.op, ast.Mod) and _is_str(a)):
                    self.add(node, ERROR, f"{var} is text (input() always gives text), so you can't do maths with "
                                          f"it. Use {var} = int(input(…)).", fix_for(var))
            elif isinstance(node, ast.Call) and _dotted(node.func) == "range" and "range" not in self.bound:
                for arg in node.args:
                    if isinstance(arg, ast.Name) and arg.id in text_vars:
                        self.add(arg, ERROR, f"{arg.id} is text (input() always gives text), but range() needs a "
                                             f"whole number. Use {arg.id} = int(input(…)).", fix_for(arg.id))

    def unreachable(self):
        for node in ast.walk(self.tree):
            for fieldname in ("body", "orelse", "finalbody"):
                body = getattr(node, fieldname, None)
                if not isinstance(body, list):
                    continue
                for i, stmt in enumerate(body[:-1]):
                    if isinstance(stmt, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
                        nxt = body[i + 1]
                        word = {ast.Return: "return", ast.Raise: "raise", ast.Break: "break",
                                ast.Continue: "continue"}[type(stmt)]
                        self.add(nxt, HINT, f"This line never runs: the {word} above always happens first.",
                                 first_line_only=True)
                        break

    def unused_imports(self):
        used = set(self.loads)
        if "__all__" in self.src:
            used |= set(re.findall(r"[\"'](\w+)[\"']", self.src))
        for node in self.import_nodes:
            if isinstance(node, ast.ImportFrom) and node.module == "__future__":
                continue
            if isinstance(self.parents.get(node), ast.Try) or any(isinstance(self.parents.get(node), t)
                                                                 for t in (ast.ExceptHandler,)):
                continue
            for a in node.names:
                if a.name == "*":
                    continue
                local = a.asname or a.name.split(".")[0]
                if local not in used:
                    self.add(node, HINT, f"{local} is imported but never used.", key=("unused", local),
                             first_line_only=True)

    def frozen_game_loop(self):
        for node in ast.walk(self.tree):
            if not isinstance(node, ast.While):
                continue
            calls = [n for s in node.body for n in ast.walk(s) if isinstance(n, ast.Call)]
            names = [(_dotted(c.func) or "") for c in calls]
            draws = any(n.endswith("display.flip") or n.endswith("display.update") for n in names)
            events = any(n.split(".")[-1] in ("get", "poll", "wait", "pump") and "event" in n for n in names)
            other = any(n in self.funcs or n.split(".")[-1] in {"handle_events", "update", "run"} for n in names
                        if not n.endswith("display.update"))
            if draws and not events and not other:
                self.add((node.lineno, self.cc(node.lineno, node.col_offset), node.lineno,
                          self.cc(node.lineno, node.col_offset) + 5), WARNING,
                         "This game loop never reads pygame.event.get(), so the window freezes (\"Not responding\") "
                         "and can't be closed. Add: for event in pygame.event.get(): …")


def check(source, filename="<file>"):
    """All problems found in `source`, errors first within each line."""
    if not source.strip() or len(source) > MAX_SOURCE:
        return []
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            tree = ast.parse(source, filename)
            compile(tree, filename, "exec", dont_inherit=True)
    except SyntaxError as e:
        line = e.lineno or 1
        lines = source.split("\n")
        text = lines[line - 1] if 0 < line <= len(lines) else ""
        col = max(0, (e.offset or 1) - 1)
        if col >= len(text.rstrip()):
            col = len(text) - len(text.lstrip())
        end_line = getattr(e, "end_lineno", None) or line
        end_col = (getattr(e, "end_offset", None) or 0) - 1
        if end_line != line or end_col <= col:
            end_line, end_col = line, max(len(text), col + 1)
        msg = f"{type(e).__name__}: {e.msg}"
        return [Problem(line, col, end_line, end_col, ERROR, _friendly_syntax(e.msg, text), None, detail=msg)]
    except (ValueError, RecursionError, MemoryError, OverflowError):
        return []
    if len(source) > MAX_FULL:
        return []
    c = _Checker(source)
    for w in caught:
        text = str(w.message)
        if issubclass(w.category, SyntaxWarning) and getattr(w, "lineno", None) and '"is" with' not in text:
            line = w.lineno
            if "invalid escape sequence" in text:
                esc = re.search(r"'(\\.)'", text)
                seq = esc.group(1) if esc else "\\"
                friendly = (f"{seq} isn't a real escape in text. Use a raw string r\"…\" or write \\{seq} "
                            f"(e.g. file paths: r\"C:\\Users\\…\").")
            else:
                friendly = text[0].upper() + text[1:]
            ln = c.lines[line - 1] if 0 < line <= len(c.lines) else ""
            c.add((line, len(ln) - len(ln.lstrip()), line, len(ln)), WARNING, friendly)
    problems = c.run(tree)
    problems.sort(key=lambda p: (p.line, RANK[p.severity], p.col))
    return problems


def summary(problems):
    errors = sum(p.severity == ERROR for p in problems)
    warns = sum(p.severity == WARNING for p in problems)
    parts = []
    if errors:
        parts.append(f"{errors} error{'s' if errors > 1 else ''}")
    if warns:
        parts.append(f"{warns} warning{'s' if warns > 1 else ''}")
    return ", ".join(parts)
