"""Start-up self check for the packaged app (set SUPRA_SELFTEST=<result.json>): writes what works, then quits."""
import json
import os
import subprocess

from PySide6.QtCore import QTimer


def schedule(app, out_path):
    QTimer.singleShot(3000, lambda: _run(app, out_path))


def _run(app, out_path):
    from PySide6.QtWidgets import QApplication
    r = {}

    def attempt(name, fn):
        try:
            r[name] = fn()
        except Exception as e:  # report, don't crash
            r[name] = f"ERROR {type(e).__name__}: {e}"

    from . import config, debugger, icons
    wins = [w for w in QApplication.topLevelWidgets() if type(w).__name__ == "MainWindow" and w.isVisible()]
    r["window"] = bool(wins)
    interp = config.default_interpreter()
    r["interpreter"] = interp
    attempt("python_runs", lambda: subprocess.run([interp, "-c", "print('ok')"], capture_output=True, text=True,
                                                  timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                                                  ).stdout.strip() == "ok")
    r["debug_runner"] = os.path.isfile(debugger.RUNNER)
    r["logo"] = not icons.app_icon().isNull()
    attempt("svg_icon", lambda: not icons.icon("run").pixmap(16, 16).isNull())

    def jedi_ok():
        import jedi
        env = jedi.create_environment(interp, safe=False)
        names = [c.name for c in jedi.Script("import os\nos.pa", environment=env).complete(2, 5)]
        return "path" in names
    attempt("jedi", jedi_ok)

    def media_ok():
        from PySide6.QtMultimedia import QMediaPlayer
        return QMediaPlayer is not None
    attempt("multimedia", media_ok)
    # the 1.2 features
    def mistakes_ok():
        from . import mistakes
        found = mistakes.check("score = 0\nprint(scor)\n", "t.py")
        return any("scor" in p.message for p in found)
    attempt("mistakes", mistakes_ok)

    def tidy_ok():
        from . import tidy
        return tidy.tidy("def f( x ):\n  return x*2\n", 4) == "def f(x):\n    return x * 2\n"
    attempt("tidy", tidy_ok)

    def definition_ok():
        import jedi
        from . import code_intel
        script = jedi.Script("import random\nrandom.randint(1, 2)\n", path="t.py",
                             environment=code_intel.environment(interp))
        where = code_intel.definition(script, 2, 8, interp)
        return bool(where and str(where.get("path", "")).endswith("random.py") and where.get("library"))
    attempt("go_to_definition", definition_ok)

    def challenge_ok():
        from . import challenges
        ch = challenges.CHALLENGES[0]
        return challenges.check(ch, ch.solution, interp)["passed"] is True
    attempt("challenges", challenge_ok)

    def search_ok():
        import tempfile
        from .search_panel import build_pattern, search
        with tempfile.TemporaryDirectory(prefix="supra_selftest_") as tmp:
            with open(os.path.join(tmp, "a.py"), "w", encoding="utf-8") as f:
                f.write("speed = 3\nprint(speed)\n")
            res, _cut = search(tmp, build_pattern("speed", word=True), {})
            return sum(len(h) for _p, h in res) == 2
    attempt("search", search_ok)

    def themes_ok():
        from . import theme
        return len(theme.THEMES) == 26 and theme.CURRENT_THEME in theme.THEMES and len(theme.code_font_families()) > 0
    attempt("themes", themes_ok)
    if wins:
        def sprite_ok():
            import tempfile
            sw = wins[0].open_sprite_editor(folder=tempfile.gettempdir())
            ok = sw is not None and sw.isVisible() and sw.image.width() == 16
            sw.close()
            return ok
        attempt("sprite_editor", sprite_ok)
        attempt("new_actions", lambda: all(getattr(wins[0], a, None) is not None for a in (
            "a_tidy", "a_search_all", "a_rename", "a_sprite", "a_practice", "a_quick_fix", "a_goto_def")))
        attempt("gemini_panel", lambda: wins[0].assistant is not None and "run_program" in
                [d["name"] for d in wins[0].assistant.tools.declarations()])
        out = os.path.splitext(out_path)[0] + ".png"
        attempt("screenshot", lambda: wins[0].grab().save(out))
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(r, f, indent=1)
    for w in wins:
        for t in w.editor_tabs():
            t.editor.document().setModified(False)
    app.quit()
