"""Tidy my code: consistent indentation, spacing and blank lines (PEP 8 style), using only Python's tokenizer.

Only whitespace changes (plus a space after # in comments). Text in strings is never touched, and the result is
only used if Python reads it as exactly the same program (the parsed trees must match)."""
import ast
import io
import keyword
import re
import tokenize

OPEN, CLOSE = "([{", ")]}"
ALWAYS_SPACED = {"==", "!=", "<", ">", "<=", ">=", "+=", "-=", "*=", "/=", "//=", "%=", "**=", "&=", "|=", "^=",
                 ">>=", "<<=", "@=", "->", ":="}
ARITH = {"+", "-", "*", "/", "//", "%", "@", "&", "|", "^", "<<", ">>"}
UNARY_CAN = {"+", "-", "~", "*", "**", "@"}   # @ also starts a decorator
WORD_OPS = {"and", "or", "not", "in", "is", "if", "else", "for", "lambda", "return", "yield", "import", "from",
            "as", "while", "elif", "assert", "del", "raise", "with", "await", "async", "global", "nonlocal",
            "except", "case", "match", "print_"}
_FSTART = {getattr(tokenize, n) for n in ("FSTRING_START", "TSTRING_START") if hasattr(tokenize, n)}
_FEND = {getattr(tokenize, n) for n in ("FSTRING_END", "TSTRING_END") if hasattr(tokenize, n)}


class TidyError(Exception):
    pass


def _same_program(a, b):
    try:
        return ast.dump(ast.parse(a)) == ast.dump(ast.parse(b))
    except SyntaxError:
        return False


def _is_word(tok):
    return tok.type in (tokenize.NAME, tokenize.NUMBER, tokenize.STRING) or tok.type in _FEND


def _operand_end(tok):
    if tok.type == tokenize.NAME:
        return not keyword.iskeyword(tok.string) or tok.string in ("True", "False", "None")
    return tok.type in (tokenize.NUMBER, tokenize.STRING) or tok.type in _FEND or tok.string in (")", "]", "}")


def _comment(text):
    if re.match(r"#[!:#-]", text) or text == "#" or text.startswith("# "):
        return text.rstrip()
    return ("# " + text[1:].lstrip()).rstrip() if not text.startswith("#\t") else "# " + text[2:].rstrip()


class _Line:
    __slots__ = ("text", "protected", "depth", "logical_start", "blank")

    def __init__(self, text, protected=False, depth=0, logical_start=False):
        self.text, self.protected, self.depth, self.logical_start = text, protected, depth, logical_start
        self.blank = not text.strip() and not protected


def _rebuild(source, unit):
    src_lines = source.splitlines(keepends=True)
    tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    out = []                    # finished lines (_Line)
    cur = []                    # pieces of the line being built
    cur_depth, cur_start = 0, False
    depth = 0
    indent_widths = [0]         # original width of each indent level
    stack = []                  # open brackets: [char, has_colon_in_current_arg]
    prev = None                 # previous significant token
    prev_unary = False
    stmt_delta = 0              # how far the current statement's first line moved (for continuation lines)
    protected_rows = set()
    last_row = 0                # last source row that has been emitted
    i = 0

    def orig(a, b):
        """Original source text between positions a=(row, col) and b."""
        (r1, c1), (r2, c2) = a, b
        if r1 == r2:
            return src_lines[r1 - 1][c1:c2]
        parts = [src_lines[r1 - 1][c1:]] + src_lines[r1:r2 - 1] + [src_lines[r2 - 1][:c2]]
        return "".join(parts)

    def finish_line():
        nonlocal cur, cur_start
        out.append(_Line("".join(cur).rstrip(), False, cur_depth, cur_start))
        cur = []
        cur_start = False

    while i < len(tokens):
        tok = tokens[i]
        tt, ts = tok.type, tok.string
        if tt in (tokenize.ENCODING, tokenize.ENDMARKER):
            i += 1
            continue
        if tt == tokenize.INDENT:
            depth += 1
            indent_widths.append(len(ts.expandtabs(8)))
            i += 1
            continue
        if tt == tokenize.DEDENT:
            depth -= 1
            indent_widths.pop()
            i += 1
            continue
        if tt in (tokenize.NEWLINE, tokenize.NL):
            if cur or tt == tokenize.NL:
                finish_line()
            if not stack:
                prev, prev_unary = None, False
            last_row = tok.start[0]
            i += 1
            continue

        row, col = tok.start
        line_start = row != last_row and not cur
        if row != last_row and cur:
            # backslash continuation: keep "\" and the line break, re-indent the next line
            gap = orig(prev.end, tok.start)
            head, _, _tail = gap.rpartition("\n")
            cur.append(head.rstrip("\n").rstrip() and " " + head.strip() or " \\")
            finish_line()
            line_start = True

        # the token text (f-strings and t-strings are copied exactly as written)
        text, end, j = ts, tok.end, i + 1
        if tt in _FSTART:
            level = 1
            while j < len(tokens) and level:
                if tokens[j].type in _FSTART:
                    level += 1
                elif tokens[j].type in _FEND:
                    level -= 1
                j += 1
            end = tokens[j - 1].end
            text = orig(tok.start, end)
            tok = tokens[j - 1]._replace(start=tok.start)        # behaves like the closing part afterwards
        if "\n" in text:
            for r in range(row + 1, end[0] + 1):
                protected_rows.add(r)

        # ---- whitespace before this token
        if line_start:
            if tt == tokenize.COMMENT and not stack:
                if col > indent_widths[-1]:
                    lvl = depth + 1                    # a comment at the start of a new indented block
                else:
                    lvl = max(k for k, w in enumerate(indent_widths) if w <= col)
                ws = unit * lvl
                cur_depth = lvl
            elif stack or (prev is not None and tt != tokenize.COMMENT):
                ws = " " * max(0, col + stmt_delta)        # continuation line keeps its alignment
                cur_depth = depth
            else:
                ws = unit * depth
                stmt_delta = len(ws) - col
                cur_depth, cur_start = depth, True
            cur.append(ws)
        else:
            cur.append(_gap(prev, tok if tt not in _FSTART else tokens[i], prev_unary, stack,
                            orig(prev.end, tok.start) if prev else ""))

        # ---- the token itself
        if tt == tokenize.COMMENT:
            cur.append(_comment(text))
        else:
            cur.append(text)
        last_row = end[0]

        # ---- state for the next token
        if tt != tokenize.COMMENT:
            unary = ts in UNARY_CAN and tt == tokenize.OP and (prev is None or not _operand_end(prev))
            if ts in OPEN and tt == tokenize.OP:
                stack.append([ts, False])
            elif ts in CLOSE and tt == tokenize.OP and stack:
                stack.pop()
            elif ts == "," and stack:
                stack[-1][1] = False
            elif ts == ":" and stack and stack[-1][0] == "(":
                stack[-1][1] = True
            prev, prev_unary = (tok if tt not in _FSTART else tokens[j - 1]), unary
        i = j
    if cur:
        finish_line()
    return out, protected_rows


def _gap(p, t, p_unary, stack, original):
    """Whitespace between two tokens on the same line."""
    ps, ts = p.string, t.string
    top = stack[-1][0] if stack else None
    if t.type == tokenize.COMMENT:
        return "  "
    if t.type in _FSTART:
        t_is_word = True
    else:
        t_is_word = _is_word(t)
    if ts in CLOSE and t.type == tokenize.OP:
        return ""
    if ps in OPEN and p.type == tokenize.OP:
        return ""
    if ts in (",", ";") and t.type == tokenize.OP:
        return ""
    if ps in (",", ";") and p.type == tokenize.OP:
        return " "
    if ts in ("(", "[") and t.type == tokenize.OP:
        if _operand_end(p):
            return ""                         # call or index: print(x), items[0]
        if p.type == tokenize.NAME:
            return " "                        # keyword: if (x), in [1, 2]
    if ts == "." or ps == ".":
        if p.type == tokenize.NAME and keyword.iskeyword(ps) and ps not in ("True", "False", "None"):
            return " "                        # from . import x
        if t.type == tokenize.NAME and keyword.iskeyword(ts):
            return " "                        # from .. import x
        if ts == "." and p.type == tokenize.NUMBER:
            return original or " "            # 1 .real
        return ""
    if ts == ":" and t.type == tokenize.OP:
        return original if top == "[" else ""
    if ps == ":" and p.type == tokenize.OP:
        return original if top == "[" else " "
    if ts == "=" and t.type == tokenize.OP or ps == "=" and p.type == tokenize.OP:
        if top == "(" and not stack[-1][1]:
            return ""                         # keyword argument / default value: f(x=1)
        return " "
    if p_unary:
        return ""                             # -1, *args, **kwargs
    if t.type == tokenize.OP and ts in UNARY_CAN and not _operand_end(p):
        if p.type == tokenize.NAME or ps in ALWAYS_SPACED or ps in ARITH or ps == "=":
            return " "                        # return -1,  x = -1,  a + -b
        return ""
    if ts in ALWAYS_SPACED or ps in ALWAYS_SPACED:
        return " "
    if ts == "**" or ps == "**":
        return original if original in ("", " ") else " "
    if ts in ARITH and t.type == tokenize.OP or ps in ARITH and p.type == tokenize.OP:
        return " "
    if ts == "@" or ps == "@":
        return ""
    if t_is_word and (_is_word(p) or p.type in _FEND):
        return " "
    if p.type == tokenize.NAME or t.type == tokenize.NAME:
        return " " if original else ""
    return original if original in ("", " ") else " "


def _blank_lines(lines, unit):
    """PEP 8 blank lines: 2 around top-level functions/classes, 1 before methods, never more than 2."""
    result = []
    in_top_block = False          # inside a top-level def/class
    prev_code = None              # previous non-blank line

    def blanks_before(n, force=False):
        # move back over comment lines directly above (they belong to what follows)
        k = len(result)
        while k and result[k - 1].text.lstrip().startswith("#") and not result[k - 1].blank and \
                result[k - 1].depth == 0 and n == 2:
            k -= 1
        if k == 0:
            return
        if result[k - 1].text.lstrip().startswith("@"):
            return
        have = 0
        while k - have - 1 >= 0 and result[k - have - 1].blank:
            have += 1
        if have < n or force:
            for _ in range(n - have):
                result.insert(k, _Line(""))
        elif have > n:
            del result[k - have:k - n]

    for ln in lines:
        if ln.blank:
            # never more than 2 blank lines (1 inside blocks)
            limit = 2 if ln.depth == 0 or (prev_code is not None and prev_code.depth == 0) else 1
            trailing = 0
            k = len(result)
            while k and result[k - 1].blank:
                trailing += 1
                k -= 1
            if trailing < limit and result:
                result.append(ln)
            continue
        stripped = ln.text.lstrip()
        if not ln.protected and ln.logical_start:
            starts_def = bool(re.match(r"(async\s+def|def|class)\b|@", stripped))
            if ln.depth == 0:
                if starts_def and not (prev_code and prev_code.text.lstrip().startswith("@")):
                    blanks_before(2)
                elif in_top_block and not stripped.startswith("#"):
                    blanks_before(2)
                if re.match(r"(async\s+def|def|class)\b", stripped):
                    in_top_block = True
                elif not stripped.startswith("@") and not stripped.startswith("#"):
                    in_top_block = False
            elif starts_def and prev_code is not None and not prev_code.text.rstrip().endswith(":") and \
                    not prev_code.text.lstrip().startswith("@") and prev_code.depth >= ln.depth:
                prev_class = _enclosing_is_class(result, ln.depth)
                if prev_class:
                    blanks_before(1)
        result.append(ln)
        prev_code = ln
    while result and result[-1].blank:
        result.pop()
    while result and result[0].blank:
        result.pop(0)
    return result


def _enclosing_is_class(result, depth):
    for ln in reversed(result):
        if not ln.blank and not ln.protected and ln.logical_start and ln.depth < depth:
            return ln.text.lstrip().startswith("class ")
    return False


def tidy(source, indent=4):
    """The tidied source. Raises TidyError (with a friendly message) if the code can't be tidied."""
    src = source.replace("\r\n", "\n").replace("\r", "\n")
    try:
        ast.parse(src)
    except SyntaxError as e:
        raise TidyError(f"Fix the error on line {e.lineno} first ({e.msg}), then tidy.") from None
    try:
        lines, protected_rows = _rebuild(src if src.endswith("\n") else src + "\n", " " * indent)
    except (tokenize.TokenError, IndentationError, SyntaxError, ValueError, IndexError) as e:
        raise TidyError(f"Couldn't tidy this file ({type(e).__name__}).") from None
    # lines inside multi-line strings must be kept exactly: rebuild them from the token text
    text = _join(lines)
    if not _same_program(src, text):
        raise TidyError("Tidying would have changed what the program does, so nothing was changed.")
    # blank lines (only between statements)
    lines2 = _blank_lines(_mark(text), indent)
    text2 = "\n".join(ln.text for ln in lines2) + "\n"
    if _same_program(src, text2):
        text = text2
    return text


def _join(lines):
    return "\n".join(ln.text for ln in lines) + "\n"


def _mark(text):
    """Split tidied text into _Lines, marking rows inside multi-line strings and statement starts."""
    rows = text.split("\n")[:-1]
    protected, starts, depths = set(), set(), {}
    depth, stack = 0, 0
    prev_nl = True
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.INDENT:
                depth += 1
            elif tok.type == tokenize.DEDENT:
                depth -= 1
            elif tok.type in (tokenize.NEWLINE, tokenize.NL):
                if not stack:
                    prev_nl = True
            elif tok.type in (tokenize.ENDMARKER, tokenize.ENCODING):
                pass
            else:
                if tok.end[0] > tok.start[0]:
                    protected.update(range(tok.start[0] + 1, tok.end[0] + 1))
                if prev_nl and not stack:
                    starts.add(tok.start[0])
                    depths[tok.start[0]] = 0 if tok.type == tokenize.COMMENT and tok.start[1] == 0 else depth
                prev_nl = False
                if tok.type == tokenize.OP:
                    if tok.string in OPEN:
                        stack += 1
                    elif tok.string in CLOSE:
                        stack -= 1
    except tokenize.TokenError:
        pass
    out = []
    last_depth = 0
    for n, t in enumerate(rows, 1):
        d = depths.get(n, last_depth)
        if n in depths:
            last_depth = d
        ln = _Line(t, n in protected, d, n in starts)
        if not t.strip() and n not in protected:
            ln.depth = last_depth
        out.append(ln)
    return out


def count_changes(before, after):
    a, b = before.replace("\r\n", "\n").split("\n"), after.split("\n")
    import difflib
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return sum(max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2 in sm.get_opcodes() if op != "equal")
