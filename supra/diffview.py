"""Red/green "what changed" view as HTML (used by File History and by Gemini's change approval)."""
import difflib
import html

from .theme import C

ADD_BG, DEL_BG, HUNK_BG = C["diff_add_bg"], C["diff_del_bg"], C["diff_hunk_bg"]
MONO = "'Cascadia Mono', Consolas, 'Courier New', monospace"


def change_counts(old, new):
    """-> (lines added, lines removed)"""
    added = removed = 0
    for line in difflib.unified_diff(old.split("\n"), new.split("\n"), lineterm="", n=0):
        if line.startswith("+") and not line.startswith("+++"):
            added += 1
        elif line.startswith("-") and not line.startswith("---"):
            removed += 1
    return added, removed


def diff_html(old, new, context=3, max_lines=400, font_pt=9):
    """Unified diff of two texts as an HTML table: removed lines red, added lines green, with line numbers."""
    a, b = old.split("\n"), new.split("\n")
    if a == b:
        return f'<p style="color:{C["muted"]};">No differences.</p>'
    rows, shown = [], 0
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for group in matcher.get_grouped_opcodes(context):
        first = group[0]
        rows.append(_row("", "", f"@@ line {first[3] + 1} @@", HUNK_BG, C["muted"]))
        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                for k in range(i2 - i1):
                    rows.append(_row(i1 + k + 1, j1 + k + 1, " " + a[i1 + k], None, C["text_dim"]))
            else:
                for k in range(i1, i2):
                    rows.append(_row(k + 1, "", "-" + a[k], DEL_BG, C["diff_del_fg"]))
                for k in range(j1, j2):
                    rows.append(_row("", k + 1, "+" + b[k], ADD_BG, C["diff_add_fg"]))
            shown = len(rows)
            if shown > max_lines:
                break
        if shown > max_lines:
            rows.append(_row("", "", f"… more changes not shown", HUNK_BG, C["muted"]))
            break
    return (f'<table width="100%" cellspacing="0" cellpadding="0" bgcolor="{C["bg0"]}" '
            f'style="font-family:{MONO}; font-size:{font_pt}pt;">' + "".join(rows) + "</table>")


def _row(n_old, n_new, text, bg, color):
    code = html.escape(text).replace(" ", "&nbsp;") or "&nbsp;"
    bg_attr = f' bgcolor="{bg}"' if bg else ""
    num = f'color:{C["muted"]}; padding:0 6px 0 4px;'
    return (f"<tr{bg_attr}><td style='{num}' align='right'>{n_old}</td><td style='{num}' align='right'>{n_new}</td>"
            f"<td style='color:{color}; padding:0 4px; white-space:pre;'>{code}</td></tr>")
