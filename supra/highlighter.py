"""Python syntax colouring.

`scan_line` is a small hand-written scanner shared by the editor's QSyntaxHighlighter
and by the Gemini chat (which renders code blocks as coloured HTML).
"""
import builtins
import html
import keyword
import re

from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat

from .theme import C, SYNTAX

KEYWORDS = set(keyword.kwlist) - {"True", "False", "None"}
SOFT_KEYWORDS = {"match", "case"}
CONSTANTS = {"True", "False", "None", "NotImplemented", "Ellipsis", "__debug__"}
BUILTINS = {n for n in dir(builtins) if not n.startswith("_")} - CONSTANTS
STRUCTURE = {"def", "class", "lambda"}

STRING_START = re.compile(r"""(?i)(rb|br|fr|rf|tr|rt|b|r|u|f|t)?('''|\"\"\"|'|")""")
NUMBER = re.compile(r"0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|(?:\d[\d_]*\.?[\d_]*|\.\d[\d_]*)(?:[eE][+-]?\d+)?[jJ]?")
IDENT = re.compile(r"[^\W\d]\w*")
DECORATOR = re.compile(r"@[\w.]+")
OPERATORS = set("+-*/%=<>!&|^~:")
BRACES = set("()[]{}")

# Block states for multi-line strings: 1 = ''' , 2 = """ ; +10 when it is a docstring
STATE_NONE = 0


def _find_close(text: str, quote: str, start: int) -> int:
    i, n, q = start, len(text), len(quote)
    while i < n:
        if text[i] == "\\":
            i += 2
            continue
        if text.startswith(quote, i):
            return i
        i += 1
    return -1


def _fstring_fields(text: str, start: int, end: int):
    """Yield (pos, length) of {expression} fields inside an f-string body."""
    i = start
    while i < end:
        ch = text[i]
        if ch == "{":
            if i + 1 < end and text[i + 1] == "{":
                i += 2
                continue
            depth, j = 1, i + 1
            while j < end and depth:
                if text[j] == "{":
                    depth += 1
                elif text[j] == "}":
                    depth -= 1
                j += 1
            yield i, j - i
            i = j
            continue
        i += 1


def scan_line(text: str, state: int = STATE_NONE):
    """Return ([(start, length, kind), ...], new_state) for one line of Python."""
    spans = []
    n = len(text)
    i = 0
    if state in (1, 2, 11, 12):
        quote = "'''" if state % 10 == 1 else '"""'
        kind = "docstring" if state > 10 else "string"
        end = _find_close(text, quote, 0)
        if end == -1:
            spans.append((0, n, kind))
            return spans, state
        spans.append((0, end + 3, kind))
        i = end + 3
    stripped = len(text) - len(text.lstrip())
    first_token = stripped if i == 0 else -1
    prev_word = None
    while i < n:
        ch = text[i]
        if ch == "#":
            spans.append((i, n - i, "comment"))
            break
        if ch in "'\"" or (ch.isalpha() and i + 1 < n):
            m = STRING_START.match(text, i)
            if m and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_")):
                prefix, quote = (m.group(1) or "").lower(), m.group(2)
                body_start = m.end()
                end = _find_close(text, quote, body_start)
                is_doc = len(quote) == 3 and i == first_token and not prefix
                kind = "docstring" if is_doc else "string"
                if end == -1:
                    if len(quote) == 3:
                        spans.append((i, n - i, kind))
                        base = 1 if quote == "'''" else 2
                        return spans, base + (10 if is_doc else 0)
                    spans.append((i, n - i, "string"))
                    break
                stop = end + len(quote)
                spans.append((i, stop - i, kind))
                if "f" in prefix or "t" in prefix:
                    for pos, length in _fstring_fields(text, body_start, end):
                        spans.append((pos, length, "fexpr"))
                i = stop
                prev_word = None
                continue
        if ch.isdigit() or (ch == "." and i + 1 < n and text[i + 1].isdigit()):
            if i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_"):
                m = NUMBER.match(text, i)
                if m and m.end() > i:
                    spans.append((i, m.end() - i, "number"))
                    i = m.end()
                    continue
        if ch.isalpha() or ch == "_":
            m = IDENT.match(text, i)
            if m:
                word = m.group(0)
                end = m.end()
                kind = None
                if prev_word == "def":
                    kind = "defname"
                elif prev_word == "class":
                    kind = "classname"
                elif word in KEYWORDS:
                    kind = "control" if word in STRUCTURE else "keyword"
                elif word in SOFT_KEYWORDS and i == first_token:
                    kind = "keyword"
                elif word in ("self", "cls"):
                    kind = "self"
                elif word in CONSTANTS:
                    kind = "constant"
                elif word.startswith("__") and word.endswith("__"):
                    kind = "dunder"
                elif word in BUILTINS:
                    kind = "builtin"
                else:
                    j = end
                    while j < n and text[j] == " ":
                        j += 1
                    if j < n and text[j] == "(":
                        kind = "call"
                if kind:
                    spans.append((i, end - i, kind))
                prev_word = word
                i = end
                continue
        if ch == "@" and i == first_token:
            m = DECORATOR.match(text, i)
            if m:
                spans.append((i, m.end() - i, "decorator"))
                i = m.end()
                continue
        if ch in BRACES:
            spans.append((i, 1, "brace"))
        elif ch in OPERATORS:
            spans.append((i, 1, "operator"))
        if not ch.isspace():
            prev_word = None if ch not in "." else prev_word
        i += 1
    return spans, STATE_NONE


def _formats():
    fmts = {}
    for kind, (color, bold, italic) in SYNTAX.items():
        f = QTextCharFormat()
        f.setForeground(QColor(color))
        if bold:
            f.setFontWeight(QFont.Weight.DemiBold)
        if italic:
            f.setFontItalic(True)
        fmts[kind] = f
    fe = QTextCharFormat()
    fe.setForeground(QColor(C["fexpr"]))
    fmts["fexpr"] = fe
    return fmts


class PythonHighlighter(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self.formats = _formats()

    def highlightBlock(self, text):
        prev = self.previousBlockState()
        spans, state = scan_line(text, prev if prev > 0 else 0)
        for start, length, kind in spans:
            fmt = self.formats.get(kind)
            if fmt is not None:
                self.setFormat(start, length, fmt)
        self.setCurrentBlockState(state)


def code_to_html(code: str) -> str:
    """Colourise Python source as HTML (for the assistant chat)."""
    out_lines = []
    state = STATE_NONE
    for line in code.split("\n"):
        spans, state = scan_line(line, state)
        # Later spans (f-string fields) override earlier ones; build a per-char kind map.
        kinds = [None] * len(line)
        for start, length, kind in spans:
            for k in range(start, min(start + length, len(line))):
                kinds[k] = kind
        parts, cur, buf = [], None, []
        for ch, kind in zip(line, kinds):
            if kind != cur and buf:
                parts.append(_wrap("".join(buf), cur))
                buf = []
            cur = kind
            buf.append(ch)
        if buf:
            parts.append(_wrap("".join(buf), cur))
        out_lines.append("".join(parts))
    return "<br>".join(out_lines)


def _wrap(text: str, kind):
    esc = html.escape(text).replace(" ", "&nbsp;")
    if not kind or kind not in SYNTAX:
        return esc
    color, bold, italic = SYNTAX[kind]
    style = f"color:{color};"
    if bold:
        style += "font-weight:600;"
    if italic:
        style += "font-style:italic;"
    return f'<span style="{style}">{esc}</span>'
