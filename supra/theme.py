"""Colours, fonts and the Qt stylesheet for Python Supra's grey developer look."""
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase

ASSET_DIR = (Path(__file__).resolve().parent / "assets").as_posix()

# ---- palette -------------------------------------------------------------
C = {
    "bg0": "#17191c",       # title bars, deepest chrome
    "bg1": "#1e2024",       # side panels
    "bg2": "#25282d",       # editor background
    "bg3": "#2d3137",       # hover / raised surfaces
    "bg4": "#363b42",       # pressed / selection-ish
    "line": "#2a2e34",      # current line
    "border": "#33373e",
    "text": "#d6d9df",
    "text_dim": "#9aa1ac",
    "muted": "#6b7380",
    "accent": "#5aa9ff",
    "accent_dim": "#2f5f8f",
    "green": "#7fd88f",
    "red": "#ff6b6b",
    "yellow": "#ffcb6b",
    "orange": "#f78c6c",
    "purple": "#c792ea",
    "cyan": "#89ddff",
    "selection": "#2f4a66",
    "debug_line": "#4a4120",
    "error_line": "#4a2526",
    # smaller details
    "sel_text": "#ffffff",         # text on a selection
    "on_accent": "#ffffff",        # text on accent-coloured buttons / menu items
    "gutter_num": "#5c636e",
    "scroll": "#3b4048",
    "scroll_hover": "#4b525c",
    "button_hover_border": "#4a5059",
    "accent_hover": "#3a72aa",
    "info_bar": "#26303b",
    "active_input": "#1d2a22",
    "err_text": "#ff8585",
    "diff_add_bg": "#1f3a26",
    "diff_del_bg": "#432226",
    "diff_hunk_bg": "#1e2633",
    "diff_add_fg": "#b4f0c0",
    "diff_del_fg": "#ffb4b4",
    "checker_a": "#2a2d33",
    "checker_b": "#353941",
    "folder": "#8f98a6",
    "gemini": "#8ab4f8",
    "pink": "#f58fc4",
    "fexpr": "#e6e9f0",
    "table_head": "#1a1c20",
    "icon_active": "#c8ccd4",
    "icon_disabled": "#4a5059",
}

# ---- syntax colours ------------------------------------------------------
SYNTAX = {
    "keyword": ("#c792ea", False, False),
    "control": ("#c792ea", True, False),
    "builtin": ("#82aaff", False, False),
    "constant": ("#ff9cac", False, False),
    "self": ("#f07178", False, True),
    "string": ("#c3e88d", False, False),
    "docstring": ("#8fa876", False, True),
    "number": ("#f78c6c", False, False),
    "comment": ("#697283", False, True),
    "decorator": ("#89ddff", False, False),
    "defname": ("#ffcb6b", True, False),
    "classname": ("#ffcb6b", True, False),
    "operator": ("#89ddff", False, False),
    "brace": ("#a6accd", False, False),
    "call": ("#82aaff", False, False),
    "dunder": ("#c3a6ff", False, False),
}


# ---- themes ----------------------------------------------------------------
def _syntax(keyword, builtin, constant, self_, string, docstring, number, comment, decorator, defname, operator,
            brace, call, dunder, classname=None):
    return {"keyword": (keyword, False, False), "control": (keyword, True, False), "builtin": (builtin, False, False),
            "constant": (constant, False, False), "self": (self_, False, True), "string": (string, False, False),
            "docstring": (docstring, False, True), "number": (number, False, False),
            "comment": (comment, False, True), "decorator": (decorator, False, False),
            "defname": (defname, True, False), "classname": (classname or defname, True, False),
            "operator": (operator, False, False), "brace": (brace, False, False), "call": (call, False, False),
            "dunder": (dunder, False, False)}


THEMES = {
    "Supra Grey": {"desc": "Calm grey: the classic Python Supra look", "C": dict(C), "SYNTAX": dict(SYNTAX)},
    "Midnight Blue": {
        "desc": "Deep navy blue, easy on the eyes at night",
        "C": {"bg0": "#0e131f", "bg1": "#131a29", "bg2": "#172033", "bg3": "#1e2940", "bg4": "#27344f",
              "line": "#1c2639", "border": "#25304a", "text": "#d5def0", "text_dim": "#93a2bf", "muted": "#5f6e8c",
              "accent": "#6cb6ff", "accent_dim": "#2c5a8c", "green": "#7ee2a8", "red": "#ff7a85",
              "yellow": "#ffd479", "orange": "#ff9e6b", "purple": "#b4a1ff", "cyan": "#7fdbff",
              "selection": "#29466e", "debug_line": "#3f3a1e", "error_line": "#45212b", "gutter_num": "#4d5b78",
              "scroll": "#2a3652", "scroll_hover": "#36456a", "button_hover_border": "#3a4a6a",
              "accent_hover": "#356ba5", "info_bar": "#1c2a40", "active_input": "#15291f", "err_text": "#ff8f99",
              "diff_add_bg": "#173826", "diff_del_bg": "#3e1d27", "diff_hunk_bg": "#18233a",
              "diff_add_fg": "#b4f0c8", "diff_del_fg": "#ffb8c0", "checker_a": "#1a2335", "checker_b": "#232e45",
              "folder": "#8b9bbb", "fexpr": "#e4ebf8", "table_head": "#111827", "icon_active": "#d5def0",
              "icon_disabled": "#3a4a6a"},
        "SYNTAX": _syntax("#b4a1ff", "#6cb6ff", "#ff9eb1", "#ff7a85", "#a8e6a1", "#7fa38a", "#ff9e6b", "#5f6e8c",
                          "#7fdbff", "#ffd479", "#7fdbff", "#a3b1cf", "#6cb6ff", "#c8b8ff")},
    "Forest Night": {
        "desc": "Dark green, like a forest after sunset",
        "C": {"bg0": "#121814", "bg1": "#171e19", "bg2": "#1c241e", "bg3": "#243027", "bg4": "#2d3b31",
              "line": "#202a23", "border": "#2a352d", "text": "#d8e3d6", "text_dim": "#9fb09f", "muted": "#677a69",
              "accent": "#58c4a8", "accent_dim": "#2a6b5c", "green": "#9be38a", "red": "#ff7f6e",
              "yellow": "#f2d16b", "orange": "#f0a05a", "purple": "#c7a3e0", "cyan": "#7fd6d0",
              "selection": "#2b4d40", "debug_line": "#45401c", "error_line": "#4a2622", "gutter_num": "#56675a",
              "scroll": "#334036", "scroll_hover": "#425246", "button_hover_border": "#45564a",
              "accent_hover": "#348271", "info_bar": "#1f3129", "active_input": "#1b2e22", "err_text": "#ff9585",
              "diff_add_bg": "#1d3b24", "diff_del_bg": "#422422", "diff_hunk_bg": "#1e2a26",
              "diff_add_fg": "#bdf0b4", "diff_del_fg": "#ffbcb0", "checker_a": "#1f2822", "checker_b": "#29342c",
              "folder": "#93a596", "pink": "#f29bc6", "fexpr": "#e6efe4", "table_head": "#141a16",
              "icon_active": "#d8e3d6", "icon_disabled": "#45564a"},
        "SYNTAX": _syntax("#f0a05a", "#7fd6d0", "#e88fae", "#ff7f6e", "#b5dc7e", "#86a37a", "#c7a3e0", "#677a69",
                          "#7fd6d0", "#f2d16b", "#9fc9b8", "#a9b8a8", "#8cc9e8", "#d0b3e8")},
    "Ember": {
        "desc": "Warm brown and orange, cosy like a campfire",
        "C": {"bg0": "#191513", "bg1": "#1f1a17", "bg2": "#26201c", "bg3": "#302823", "bg4": "#3b312b",
              "line": "#2c2520", "border": "#382f29", "text": "#e8ddd3", "text_dim": "#b0a194", "muted": "#7d6e62",
              "accent": "#ff9f5a", "accent_dim": "#8a4f28", "green": "#a9d77a", "red": "#ff6f61",
              "yellow": "#ffcf5c", "orange": "#ff9f5a", "purple": "#d59ad6", "cyan": "#8fd3c8",
              "selection": "#5a3a26", "debug_line": "#4a3f1a", "error_line": "#4d2420", "gutter_num": "#6b5d52",
              "scroll": "#41362f", "scroll_hover": "#52453c", "button_hover_border": "#55473e",
              "accent_hover": "#a35f30", "info_bar": "#33261d", "active_input": "#25301d", "err_text": "#ff8c80",
              "diff_add_bg": "#26371d", "diff_del_bg": "#45221f", "diff_hunk_bg": "#2c241f",
              "diff_add_fg": "#c9eaa8", "diff_del_fg": "#ffb9b0", "checker_a": "#2a231f", "checker_b": "#352c27",
              "folder": "#a8998c", "pink": "#f59ac0", "fexpr": "#f3e9df", "table_head": "#1a1513",
              "icon_active": "#e8ddd3", "icon_disabled": "#55473e"},
        "SYNTAX": _syntax("#e98a6a", "#8fd3c8", "#f59ac0", "#ff6f61", "#c9d77a", "#a09a6e", "#d59ad6", "#7d6e62",
                          "#8fd3c8", "#ffcf5c", "#e0b58f", "#c2b2a4", "#8fc0e8", "#e0b0e0")},
    "Paper Light": {
        "desc": "Light and bright, for sunny rooms",
        "light": True,
        "C": {"bg0": "#e6e8ec", "bg1": "#f2f3f5", "bg2": "#fbfbfc", "bg3": "#e3e6eb", "bg4": "#d5dae1",
              "line": "#eef1f6", "border": "#d0d5dc", "text": "#1f2328", "text_dim": "#4f5966", "muted": "#7c8693",
              "accent": "#1f6fd6", "accent_dim": "#2f74d0", "green": "#1a7f37", "red": "#cf222e",
              "yellow": "#9a6700", "orange": "#bc4c00", "purple": "#8250df", "cyan": "#0a7a8a",
              "selection": "#cfe2ff", "debug_line": "#fff1bf", "error_line": "#ffe0e0", "sel_text": "#1f2328",
              "gutter_num": "#9aa3ae", "scroll": "#c4c9d1", "scroll_hover": "#aeb4be",
              "button_hover_border": "#b9bfc8", "accent_hover": "#2563b8", "info_bar": "#e3edf9",
              "active_input": "#e8f6ec", "err_text": "#c62828", "diff_add_bg": "#dcf5e1", "diff_del_bg": "#fde1e1",
              "diff_hunk_bg": "#e6ecf5", "diff_add_fg": "#116329", "diff_del_fg": "#a40e26",
              "checker_a": "#e6e8ec", "checker_b": "#d5d9df", "folder": "#6b7480", "gemini": "#1a73e8",
              "pink": "#c2367f", "fexpr": "#24292f", "table_head": "#eceef2", "icon_active": "#1f2328",
              "icon_disabled": "#b9bfc8"},
        "SYNTAX": _syntax("#8250df", "#0550ae", "#b0306f", "#953800", "#0a6b2b", "#5c7a5c", "#b35900", "#7c8693",
                          "#0a7a8a", "#6639ba", "#0a7a8a", "#57606a", "#0550ae", "#8250df", classname="#953800")},
    "High Contrast": {
        "desc": "Black and bright: the easiest to read",
        "C": {"bg0": "#000000", "bg1": "#0a0a0a", "bg2": "#000000", "bg3": "#1a1a1a", "bg4": "#2a2a2a",
              "line": "#141414", "border": "#6a6a6a", "text": "#ffffff", "text_dim": "#e0e0e0", "muted": "#b0b0b0",
              "accent": "#4db8ff", "accent_dim": "#0060b0", "green": "#5cff7a", "red": "#ff5c5c",
              "yellow": "#ffe14d", "orange": "#ffa64d", "purple": "#d9a6ff", "cyan": "#5cf2ff",
              "selection": "#00508f", "debug_line": "#5a4a00", "error_line": "#5a0000", "gutter_num": "#9a9a9a",
              "scroll": "#5a5a5a", "scroll_hover": "#7a7a7a", "button_hover_border": "#9a9a9a",
              "accent_hover": "#0a74cc", "info_bar": "#001a33", "active_input": "#002a10", "err_text": "#ff7070",
              "diff_add_bg": "#00401a", "diff_del_bg": "#4d0000", "diff_hunk_bg": "#0a1a33",
              "diff_add_fg": "#a6ffb8", "diff_del_fg": "#ffb0b0", "checker_a": "#1a1a1a", "checker_b": "#2e2e2e",
              "folder": "#d0d0d0", "pink": "#ff8ccf", "fexpr": "#ffffff", "table_head": "#111111",
              "icon_active": "#ffffff", "icon_disabled": "#5a5a5a"},
        "SYNTAX": _syntax("#d9a6ff", "#4db8ff", "#ff8ccf", "#ff8c8c", "#8cff8c", "#b8e0b8", "#ffa64d", "#b0b0b0",
                          "#5cf2ff", "#ffe14d", "#5cf2ff", "#e0e0e0", "#7fcfff", "#e6c6ff")},
}


# ---- more themes, each made from a few base colours ---------------------------
def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _mix(a, b, t):
    """The colour t of the way from a to b."""
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(x + (y - x) * t))) for x, y in zip(_rgb(a), _rgb(b)))


def _contrast(a, b):
    def lum(h):
        vals = [v / 255 for v in _rgb(h)]
        vals = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in vals]
        return 0.2126 * vals[0] + 0.7152 * vals[1] + 0.0722 * vals[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _hover(accent_dim, accent):
    """A slightly lighter accent for hovered buttons, but never so light that white text gets hard to read."""
    for t in (0.18, 0.12, 0.06):
        h = _mix(accent_dim, accent, t)
        if _contrast("#ffffff", h) >= 4.5:
            return h
    return accent_dim


def _made(desc, bg, text, accent, green, red, yellow, orange, purple, cyan, pink, light=False, code=None):
    """A whole theme from its editor background, text and a small palette (code= changes some syntax colours)."""
    k, w = "#000000", "#ffffff"
    if light:
        c = {"bg0": _mix(bg, text, 0.085), "bg1": _mix(bg, text, 0.045), "bg3": _mix(bg, text, 0.09),
             "bg4": _mix(bg, text, 0.16), "line": _mix(bg, accent, 0.07), "accent_dim": _mix(accent, k, 0.2),
             "selection": _mix(bg, accent, 0.22), "sel_text": text, "debug_line": _mix(bg, yellow, 0.2),
             "error_line": _mix(bg, red, 0.12), "diff_add_fg": _mix(green, k, 0.25), "diff_del_fg": _mix(red, k, 0.25),
             "gemini": "#1a73e8"}
    else:
        c = {"bg0": _mix(bg, k, 0.35), "bg1": _mix(bg, k, 0.18), "bg3": _mix(bg, text, 0.07),
             "bg4": _mix(bg, text, 0.13), "line": _mix(bg, text, 0.04), "accent_dim": _mix(accent, k, 0.48),
             "selection": _mix(bg, accent, 0.3), "sel_text": w, "debug_line": _mix(bg, yellow, 0.16),
             "error_line": _mix(bg, red, 0.16), "diff_add_fg": _mix(green, text, 0.35),
             "diff_del_fg": _mix(red, text, 0.35), "gemini": "#8ab4f8"}
    c.update({
        "bg2": bg, "text": text, "text_dim": _mix(text, bg, 0.28), "muted": _mix(text, bg, 0.48),
        "accent": accent, "green": green, "red": red, "yellow": yellow, "orange": orange, "purple": purple,
        "cyan": cyan, "pink": pink, "on_accent": w, "border": _mix(c["bg1"], text, 0.15 if light else 0.13),
        "gutter_num": _mix(text, bg, 0.55), "scroll": _mix(bg, text, 0.18), "scroll_hover": _mix(bg, text, 0.28),
        "button_hover_border": _mix(bg, text, 0.26), "accent_hover": _mix(c["accent_dim"], k, 0.15) if light
        else _hover(c["accent_dim"], accent), "info_bar": _mix(c["bg1"], accent, 0.12),
        "active_input": _mix(bg, green, 0.12), "err_text": _mix(red, k, 0.15) if light else _mix(red, text, 0.2),
        "diff_add_bg": _mix(bg, green, 0.16), "diff_del_bg": _mix(bg, red, 0.16),
        "diff_hunk_bg": _mix(bg, accent, 0.1), "checker_a": _mix(bg, text, 0.05), "checker_b": _mix(bg, text, 0.11),
        "folder": _mix(text, bg, 0.35), "fexpr": text, "icon_active": text, "icon_disabled": _mix(bg, text, 0.28)})
    c["table_head"] = c["bg0"]
    roles = {"keyword": purple, "builtin": cyan, "constant": pink, "self_": red, "string": green,
             "docstring": _mix(green, c["muted"], 0.5), "number": orange, "comment": _mix(text, bg, 0.45),
             "decorator": cyan, "defname": yellow, "operator": cyan, "brace": c["text_dim"], "call": accent,
             "dunder": _mix(purple, text, 0.3)}
    roles.update(code or {})
    theme = {"desc": desc, "C": c, "SYNTAX": _syntax(**roles)}
    if light:
        theme["light"] = True
    return theme


THEMES.update({
    # ---- dark
    "Deep Ocean": _made("Dark teal, like diving deep under the sea", "#0f1f27", "#cfe6ee", "#3fc1d9",
                        "#7fdba0", "#ff6f7d", "#f6d06f", "#ff9f68", "#a9a4ff", "#64d8e8", "#ff9ec4",
                        code={"keyword": "#4fd6c8", "call": "#7cc7ff"}),
    "Volcano": _made("Black rock and glowing lava", "#1a1212", "#f2dcd6", "#ff5a36",
                     "#b5d96b", "#ff4b4b", "#ffc145", "#ff7a3d", "#e08ad6", "#6fd1d6", "#ff8fa3",
                     code={"keyword": "#ff6a3d", "defname": "#ffc145", "self_": "#ff8f73"}),
    "Neon Arcade": _made("Bright neon lights in a dark arcade", "#120f1f", "#ece6ff", "#ff3fb4",
                         "#39ff9c", "#ff4f6a", "#ffe03a", "#ff9a3c", "#b77dff", "#3ff0ff", "#ff7ad0",
                         code={"keyword": "#ff3fb4", "builtin": "#3ff0ff", "call": "#3ff0ff"}),
    "Space Station": _made("Steel grey with orange controls, ready for launch", "#15181d", "#dfe6ee", "#ff8a3d",
                           "#8fd694", "#ff6b6b", "#ffd166", "#ff8a3d", "#b39ddb", "#80d8ff", "#f48fb1",
                           code={"keyword": "#ff8a3d", "call": "#80d8ff", "defname": "#ffd166"}),
    "Royal Purple": _made("Rich purple, fit for a king or queen", "#1a1426", "#e8def8", "#b48cff",
                          "#8fe3b0", "#ff7aa2", "#ffd77a", "#ffa978", "#c9a6ff", "#8ad7ff", "#ff9ed2",
                          code={"keyword": "#ffd77a", "defname": "#c9a6ff"}),
    "Sakura Night": _made("Pink blossoms under a dark sky", "#1f1720", "#f2e1ea", "#ff8fb8",
                          "#a8e0a0", "#ff6f8e", "#ffd98c", "#ffad85", "#d7a6ff", "#9fd8e6", "#ffb3cf",
                          code={"keyword": "#ff8fb8", "call": "#9fd8e6"}),
    "Terminal Green": _made("Old-school green-screen computer", "#0b120b", "#b6f2b0", "#3ee07a",
                            "#3ee07a", "#ff6b5f", "#d9f27a", "#a6e86a", "#7ef0c0", "#5fe8d0", "#9ff5a0",
                            code={"keyword": "#6dfc9b", "builtin": "#8ff5c8", "constant": "#d9f27a",
                                  "self_": "#a6e86a", "string": "#e3ffa8", "docstring": "#7fbf7f",
                                  "number": "#d9f27a", "decorator": "#5fe8d0", "defname": "#e8ffd0",
                                  "operator": "#6fd88a", "call": "#9dffb8", "dunder": "#7ef0c0"}),
    "Amber Terminal": _made("Glowing amber, like a 1980s monitor", "#130d04", "#ffcc7a", "#ffb000",
                            "#c9d65a", "#ff6a3d", "#ffd75e", "#ff9f2e", "#ffb98a", "#ffe0a3", "#ffc59e",
                            code={"keyword": "#ffb000", "builtin": "#ffe0a3", "constant": "#ff9f2e",
                                  "self_": "#ffb98a", "string": "#ffe7b0", "docstring": "#c9a05c",
                                  "number": "#ff9f2e", "decorator": "#ffd75e", "defname": "#fff0c8",
                                  "operator": "#e0a650", "call": "#ffd75e", "dunder": "#ffc59e"}),
    "Arctic Night": _made("Icy blues of a polar night", "#172131", "#dde6f3", "#7cc7ff",
                          "#9fe0b0", "#ff8a8a", "#ffe08a", "#ffb48a", "#c7b3ff", "#9ae7ff", "#ffb0d0",
                          code={"keyword": "#7cc7ff", "call": "#9ae7ff", "builtin": "#c7b3ff"}),
    "Chocolate": _made("Dark chocolate with caramel", "#1e1611", "#eadbcc", "#d99a5b",
                       "#b7cf7a", "#f07a6a", "#f2c76b", "#e8955a", "#cf9fc8", "#9cc9c0", "#f0a3b5",
                       code={"keyword": "#d99a5b", "string": "#c9d98a", "call": "#9cc9c0"}),
    "Galaxy": _made("Stars and nebulas far out in space", "#0d0b1a", "#e3e0ff", "#7b8cff",
                    "#79e6c3", "#ff7096", "#ffd36b", "#ff9f7a", "#b892ff", "#6fd8ff", "#ff8fd8"),
    "Slate": _made("Simple dark slate with a teal highlight", "#1f2326", "#e2e6e9", "#4fd1c5",
                   "#8bd98b", "#f27474", "#efc36a", "#ef9a5d", "#b69df0", "#79d3e3", "#f29ac0",
                   code={"keyword": "#4fd1c5", "call": "#79d3e3", "builtin": "#b69df0"}),
    "Retro Console": _made("Bold game-console colours", "#1d1b2b", "#f4f0e0", "#ffcc33",
                           "#7dde6e", "#ff5c57", "#ffcc33", "#ff8c42", "#c38dff", "#5ad4ff", "#ff7eb6",
                           code={"keyword": "#ff5c57", "defname": "#5ad4ff", "call": "#ffcc33",
                                 "self_": "#ff8c42"}),
    "Ink": _made("Almost black and white, with a splash of red", "#141414", "#e8e8e8", "#ff4d4d",
                 "#a8d8a8", "#ff4d4d", "#e8d38a", "#e0a080", "#c8c8c8", "#d0d0d0", "#ff9a9a",
                 code={"keyword": "#ff6b6b", "builtin": "#d6d6d6", "constant": "#ff8f8f", "self_": "#bdbdbd",
                       "string": "#a6a6a6", "docstring": "#8a8a8a", "number": "#ffb3b3", "decorator": "#ff8080",
                       "defname": "#ffffff", "operator": "#a8a8a8", "call": "#f0f0f0", "dunder": "#cfcfcf"}),
    "Blueprint": _made("White lines on blueprint blue", "#0f2f57", "#e8f1ff", "#ffd34d",
                       "#9df29d", "#ff8f8f", "#ffd34d", "#ffb27a", "#d4b8ff", "#8fe3ff", "#ffb3d9",
                       code={"keyword": "#8fe3ff", "call": "#ffffff", "defname": "#ffd34d"}),
    # ---- light
    "Sunny Day": _made("Warm and sunny", "#fffdf3", "#2b2616", "#b35f00",
                       "#2f7d2f", "#c8362a", "#946700", "#b85500", "#8a3fc4", "#0f7584", "#c2367f", light=True),
    "Mint": _made("Fresh mint green", "#f4fbf7", "#17322a", "#0d8a64",
                  "#1d7a38", "#c22f3c", "#846600", "#ad5510", "#7447c4", "#0b7480", "#b8346f", light=True,
                  code={"keyword": "#0d8a64", "defname": "#7447c4"}),
    "Lavender": _made("Soft lavender", "#f8f5fd", "#2a2238", "#7c4dff",
                      "#2b7a44", "#c42b5a", "#856600", "#ab5719", "#7c4dff", "#18758f", "#b8337a", light=True),
    "Sky Blue": _made("Clear blue sky", "#f3f8fd", "#14253a", "#1a73c9",
                      "#2a7a3a", "#c62e3a", "#8a6500", "#b0530f", "#7a45c0", "#0b6f8c", "#b33578", light=True,
                      code={"keyword": "#1a5fb4", "call": "#0b6f8c"}),
    "Peach": _made("Soft peach and coral", "#fff6f0", "#33231c", "#d9532b",
                   "#3a7a31", "#c22f2b", "#8a6100", "#b94f1c", "#9443ad", "#137784", "#b8336f", light=True,
                   code={"keyword": "#d9532b", "defname": "#9443ad"}),
})
DEFAULT_THEME = "Supra Grey"
CURRENT_THEME = DEFAULT_THEME


def apply_theme(name):
    """Switch the colours (call before any window is built). Unknown names fall back to Supra Grey."""
    global CURRENT_THEME
    name = name if name in THEMES else DEFAULT_THEME
    base = THEMES[DEFAULT_THEME]
    C.clear()
    C.update(base["C"])
    C.update(THEMES[name]["C"])
    SYNTAX.clear()
    SYNTAX.update(base["SYNTAX"])
    SYNTAX.update(THEMES[name]["SYNTAX"])
    CURRENT_THEME = name
    return name


def is_light(name=None):
    return bool(THEMES.get(name or CURRENT_THEME, {}).get("light"))


def theme_colors(name):
    """The full colour set of a theme (without switching to it)."""
    c = dict(THEMES[DEFAULT_THEME]["C"])
    c.update(THEMES.get(name, THEMES[DEFAULT_THEME])["C"])
    s = dict(THEMES[DEFAULT_THEME]["SYNTAX"])
    s.update(THEMES.get(name, THEMES[DEFAULT_THEME])["SYNTAX"])
    return c, s

# "Cascadia Mono" is Cascadia Code without programming ligatures, so prefer it.
MONO_FAMILIES = ["JetBrains Mono", "Cascadia Mono", "Cascadia Code", "Consolas", "Courier New"]
# Ligatures redraw sequences like ***, **, != or -> as combined symbols (e.g. a raised middle '*'),
# so text would not look exactly as typed/printed. Switch them off in every code/output font.
NO_LIGATURE_FEATURES = ("calt", "liga", "dlig")
UI_FAMILIES = ["Segoe UI Variable Text", "Segoe UI", "Inter", "Arial"]


EDITOR_FAMILY = ""        # chosen in Settings → Appearance; empty = the first of MONO_FAMILIES that's installed


def set_editor_family(name):
    global EDITOR_FAMILY
    EDITOR_FAMILY = name or ""


def default_mono_family():
    available = set(QFontDatabase.families())
    return next((f for f in MONO_FAMILIES if f in available), "Courier New")


def code_font_families():
    """Installed fonts where every letter is the same width (good for code)."""
    out = []
    for fam in QFontDatabase.families():
        if fam.startswith("@") or QFontDatabase.isPrivateFamily(fam):
            continue
        if QFontDatabase.isFixedPitch(fam):
            out.append(fam)
    return sorted(set(out), key=str.lower)


def mono_font(size: int = 11) -> QFont:
    available = set(QFontDatabase.families())
    if EDITOR_FAMILY and EDITOR_FAMILY in available:
        family = EDITOR_FAMILY
    else:
        family = next((f for f in MONO_FAMILIES if f in available), "Courier New")
    font = QFont(family, size)
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setFixedPitch(True)
    if hasattr(font, "setFeature"):  # Qt 6.7+
        for tag in NO_LIGATURE_FEATURES:
            font.setFeature(QFont.Tag(tag), 0)
    return font


def ui_font(size: int = 10) -> QFont:
    available = set(QFontDatabase.families())
    family = next((f for f in UI_FAMILIES if f in available), "Arial")
    return QFont(family, size)


def qc(name: str) -> QColor:
    return QColor(C.get(name, name))


def stylesheet() -> str:
    c = C
    a = ASSET_DIR
    return f"""
* {{ outline: none; }}
QWidget {{ background: {c['bg1']}; color: {c['text']}; selection-background-color: {c['selection']}; selection-color: {c['sel_text']}; }}
QMainWindow, QDialog {{ background: {c['bg1']}; }}
QMainWindow::separator {{ background: {c['bg0']}; width: 3px; height: 3px; }}
QMainWindow::separator:hover {{ background: {c['accent_dim']}; }}
QToolTip {{ background: {c['bg3']}; color: {c['text']}; border: 1px solid {c['border']}; padding: 4px 6px; }}

QMenuBar {{ background: {c['bg0']}; color: {c['text_dim']}; padding: 2px 4px; border-bottom: 1px solid {c['bg0']}; }}
QMenuBar::item {{ background: transparent; padding: 5px 10px; border-radius: 4px; }}
QMenuBar::item:selected {{ background: {c['bg3']}; color: {c['text']}; }}
QMenu {{ background: {c['bg2']}; border: 1px solid {c['border']}; padding: 5px; border-radius: 6px; }}
QMenu::item {{ padding: 6px 28px 6px 26px; border-radius: 4px; }}
QMenu::item:selected {{ background: {c['accent_dim']}; color: {c['on_accent']}; }}
QMenu::item:disabled {{ color: {c['muted']}; }}
QMenu::separator {{ height: 1px; background: {c['border']}; margin: 5px 8px; }}
QMenu::icon {{ padding-left: 6px; }}

QToolBar {{ background: {c['bg0']}; border: none; border-bottom: 1px solid {c['bg0']}; padding: 3px 6px; spacing: 2px; }}
QToolBar > QWidget {{ background: transparent; }}
QToolBar::separator {{ background: {c['border']}; width: 1px; margin: 6px 6px; }}
QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 5px; padding: 4px; color: {c['text_dim']}; }}
QToolButton:hover {{ background: {c['bg3']}; color: {c['text']}; }}
QToolButton:pressed {{ background: {c['bg4']}; }}
QToolButton:checked {{ background: {c['bg4']}; border-color: {c['border']}; }}
QToolButton:disabled {{ color: {c['muted']}; }}
QToolButton#runButton {{ color: {c['green']}; }}

QStatusBar {{ background: {c['bg0']}; color: {c['text_dim']}; border-top: 1px solid {c['bg0']}; }}
QStatusBar QLabel {{ background: transparent; color: {c['text_dim']}; padding: 0 8px; }}
QStatusBar::item {{ border: none; }}

QDockWidget {{ color: {c['text_dim']}; titlebar-close-icon: none; }}
QDockWidget::title {{ background: {c['bg1']}; padding: 7px 10px; text-align: left; border-bottom: 1px solid {c['border']}; }}

QTabWidget::pane {{ border: none; background: {c['bg2']}; }}
QTabBar {{ background: {c['bg0']}; qproperty-drawBase: 0; }}
QTabBar::tab {{ background: {c['bg0']}; color: {c['muted']}; padding: 7px 14px; border: none; border-right: 1px solid {c['bg1']}; min-width: 60px; }}
QTabBar::tab:selected {{ background: {c['bg2']}; color: {c['text']}; border-top: 2px solid {c['accent']}; }}
QMainWindow > QTabBar::tab {{ padding: 7px 10px; min-width: 36px; }}
QTabBar::tab:hover:!selected {{ background: {c['bg1']}; color: {c['text_dim']}; }}
QTabBar::close-button {{ subcontrol-position: right; image: url({a}/close.svg); width: 14px; height: 14px; margin: 2px; border-radius: 3px; }}
QTabBar::close-button:hover {{ image: url({a}/close_hover.svg); background: {c['bg4']}; }}
QTabWidget#bottomTabs QTabBar::tab, QTabWidget#sideTabs QTabBar::tab {{ background: {c['bg1']}; padding: 6px 12px; border-top: 2px solid transparent; }}
QTabWidget#bottomTabs QTabBar::tab:selected, QTabWidget#sideTabs QTabBar::tab:selected {{ color: {c['text']}; border-top: 2px solid {c['accent']}; background: {c['bg1']}; }}
QTabWidget#bottomTabs::pane, QTabWidget#sideTabs::pane {{ background: {c['bg1']}; border-top: 1px solid {c['border']}; }}

QPlainTextEdit, QTextEdit, QTextBrowser {{ background: {c['bg2']}; color: {c['text']}; border: none; }}
QPlainTextEdit#console, QTextBrowser#chat {{ background: {c['bg1']}; }}

QLineEdit, QSpinBox, QComboBox {{ background: {c['bg2']}; border: 1px solid {c['border']}; border-radius: 5px; padding: 5px 8px; color: {c['text']}; }}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border-color: {c['accent']}; }}
QLineEdit:disabled {{ color: {c['muted']}; }}
QLineEdit[active="true"] {{ border: 1px solid {c['green']}; background: {c['active_input']}; }}
QLineEdit[active="true"]:focus {{ border: 2px solid {c['green']}; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox::down-arrow {{ image: url({a}/chevron_down.svg); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {c['bg2']}; border: 1px solid {c['border']}; selection-background-color: {c['accent_dim']}; }}
QSpinBox::up-button, QSpinBox::down-button {{ width: 18px; border: none; background: transparent; }}
QSpinBox::up-arrow {{ image: url({a}/chevron_up.svg); width: 10px; height: 10px; }}
QSpinBox::down-arrow {{ image: url({a}/chevron_down.svg); width: 10px; height: 10px; }}

QPushButton {{ background: {c['bg3']}; border: 1px solid {c['border']}; border-radius: 5px; padding: 6px 14px; color: {c['text']}; }}
QPushButton:hover {{ background: {c['bg4']}; border-color: {c['button_hover_border']}; }}
QPushButton:pressed {{ background: {c['bg2']}; }}
QPushButton:disabled {{ color: {c['muted']}; background: {c['bg2']}; }}
QPushButton[accent="true"] {{ background: {c['accent_dim']}; border-color: {c['accent']}; color: {c['on_accent']}; }}
QPushButton[accent="true"]:hover {{ background: {c['accent_hover']}; }}
QPushButton[flat="true"] {{ background: transparent; border: none; color: {c['text_dim']}; padding: 4px 8px; }}
QPushButton[flat="true"]:hover {{ color: {c['text']}; background: {c['bg3']}; }}
QPushButton#welcomeButton {{ text-align: left; padding: 10px 14px; background: {c['bg2']}; }}
QPushButton#welcomeButton:hover {{ background: {c['bg3']}; border-color: {c['accent_dim']}; }}

QCheckBox {{ background: transparent; spacing: 8px; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid {c['border']}; border-radius: 3px; background: {c['bg2']}; }}
QCheckBox::indicator:checked {{ background: {c['accent_dim']}; border-color: {c['accent']}; image: url({a}/check.svg); }}

QTreeView, QListWidget, QTableWidget, QTreeWidget {{ background: {c['bg1']}; border: none; alternate-background-color: {c['bg1']}; }}
QTreeView::item, QListWidget::item, QTreeWidget::item {{ padding: 3px 2px; border-radius: 3px; }}
QTreeView::item:hover, QListWidget::item:hover, QTreeWidget::item:hover {{ background: {c['bg3']}; }}
QTreeView::item:selected, QListWidget::item:selected, QTreeWidget::item:selected, QTableWidget::item:selected {{ background: {c['selection']}; color: {c['sel_text']}; }}
QTableWidget {{ gridline-color: {c['border']}; }}
QHeaderView {{ background: {c['bg1']}; }}
QHeaderView::section {{ background: {c['bg1']}; color: {c['text_dim']}; border: none; border-bottom: 1px solid {c['border']}; border-right: 1px solid {c['border']}; padding: 5px 8px; }}

QScrollBar:vertical {{ background: transparent; width: 11px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 0; }}
QScrollBar::handle {{ background: {c['scroll']}; border-radius: 4px; border: 2px solid transparent; background-clip: padding; min-height: 30px; min-width: 30px; }}
QScrollBar::handle:hover {{ background: {c['scroll_hover']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QSplitter::handle {{ background: {c['bg0']}; }}
QProgressBar {{ background: {c['bg2']}; border: 1px solid {c['border']}; border-radius: 4px; height: 6px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {c['accent']}; border-radius: 3px; }}
QLabel {{ background: transparent; }}
QLabel#muted {{ color: {c['muted']}; }}
QLabel#sectionTitle {{ color: {c['text_dim']}; font-weight: 600; letter-spacing: 1px; }}
QFrame#panelHeader {{ background: {c['bg1']}; border-bottom: 1px solid {c['border']}; }}
QFrame#findBar {{ background: {c['bg1']}; border-bottom: 1px solid {c['border']}; }}
QFrame#card {{ background: {c['bg2']}; border: 1px solid {c['border']}; border-radius: 8px; }}
QFrame#infoBar {{ background: {c['info_bar']}; border-top: 1px solid {c['accent_dim']}; }}
"""
