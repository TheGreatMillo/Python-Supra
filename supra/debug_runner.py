"""Python Supra debug runner.

Runs inside the user's interpreter:  python -u debug_runner.py PORT SCRIPT [ARGS...]
Talks to the IDE over a localhost socket (JSON lines), while the program's own
stdin/stdout/stderr stay connected to the IDE console.

Only files outside the Python installation / site-packages are traced, so library
code (pygame, ursina, ...) runs at full speed; breakpoints can be added while the
program is running and take effect immediately.
"""
import json
import os
import queue
import socket
import sys
import sysconfig
import threading
import traceback
import types

HERE = os.path.normcase(os.path.abspath(__file__))
MAX_REPR = 300
MAX_CHILDREN = 100


def canon(path):
    return os.path.normcase(os.path.abspath(path))


def _library_dirs():
    dirs = set()
    for key in ("stdlib", "platstdlib", "purelib", "platlib"):
        p = sysconfig.get_paths().get(key)
        if p:
            dirs.add(canon(p))
    for p in {sys.prefix, sys.base_prefix, sys.exec_prefix, getattr(sys, "base_exec_prefix", sys.prefix)}:
        dirs.add(canon(os.path.join(p, "Lib")))
        dirs.add(canon(os.path.join(p, "lib")))
    try:
        import site
        for p in site.getsitepackages() + [site.getusersitepackages()]:
            dirs.add(canon(p))
    except Exception:
        pass
    return [d + os.sep for d in dirs]


def safe_repr(value, limit=MAX_REPR):
    try:
        text = repr(value)
    except Exception as e:  # broken __repr__
        text = "<repr failed: %s>" % type(e).__name__
    if len(text) > limit:
        text = text[:limit] + "…"
    return text


def type_name(value):
    t = type(value)
    mod = t.__module__
    return t.__qualname__ if mod in ("builtins", None) else "%s.%s" % (mod.split(".")[0], t.__qualname__)


def children_of(value):
    items = []
    try:
        if isinstance(value, dict):
            for i, (k, v) in enumerate(value.items()):
                if i >= MAX_CHILDREN:
                    break
                items.append((safe_repr(k, 60), v))
        elif isinstance(value, (list, tuple)):
            for i, v in enumerate(value[:MAX_CHILDREN]):
                items.append(("[%d]" % i, v))
        elif isinstance(value, (set, frozenset)):
            for i, v in enumerate(list(value)[:MAX_CHILDREN]):
                items.append(("{%d}" % i, v))
        elif isinstance(value, (str, bytes, int, float, complex, bool, type(None), types.ModuleType,
                                types.FunctionType, types.BuiltinFunctionType, type)):
            return []
        elif hasattr(value, "__dict__") and isinstance(getattr(value, "__dict__", None), dict):
            for i, (k, v) in enumerate(vars(value).items()):
                if i >= MAX_CHILDREN:
                    break
                items.append((k, v))
    except Exception:
        return []
    return [{"name": n, "type": type_name(v), "value": safe_repr(v, 150)} for n, v in items]


def describe(name, value):
    return {"name": name, "type": type_name(value), "value": safe_repr(value), "children": children_of(value)}


class Channel:
    def __init__(self, port):
        self.sock = socket.create_connection(("127.0.0.1", port))
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.rfile = self.sock.makefile("r", encoding="utf-8")
        self.lock = threading.Lock()
        self.commands = queue.Queue()
        self.on_async = None

    def start_reader(self):
        threading.Thread(target=self._reader, daemon=True).start()

    def send(self, obj):
        data = (json.dumps(obj) + "\n").encode("utf-8")
        with self.lock:
            try:
                self.sock.sendall(data)
            except OSError:
                pass

    def _reader(self):
        try:
            for line in self.rfile:
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if msg.get("cmd") in ("breakpoints", "watches", "pause") and self.on_async:
                    self.on_async(msg)
                else:
                    self.commands.put(msg)
        except OSError:
            pass
        self.commands.put({"cmd": "disconnect"})
        os._exit(0)  # the IDE went away: stop the program too


class SupraDebugger:
    def __init__(self, channel):
        self.ch = channel
        self.ch.on_async = self.on_async
        self.breaks = {}            # canon(file) -> {line: condition}
        self.watches = []
        self.mode = "continue"      # continue | step | next | out
        self.target_frame = None
        self.pause_requested = False
        self.lib_dirs = _library_dirs()
        self._user_cache = {}
        self._canon_cache = {}
        self.stack = []
        self.current_index = 0
        self.exception_text = None

    # ------------------------------------------------------------------ helpers
    def canon(self, filename):
        c = self._canon_cache.get(filename)
        if c is None:
            c = canon(filename) if not filename.startswith("<") else filename
            self._canon_cache[filename] = c
        return c

    def is_user(self, filename):
        r = self._user_cache.get(filename)
        if r is None:
            if not filename or filename.startswith("<"):
                r = False
            else:
                c = self.canon(filename)
                r = c != HERE and not any(c.startswith(d) for d in self.lib_dirs)
            self._user_cache[filename] = r
        return r

    def on_async(self, msg):
        cmd = msg.get("cmd")
        if cmd == "breakpoints":
            new = {}
            for path, lines in (msg.get("breakpoints") or {}).items():
                new[canon(path)] = {int(k): (v or "") for k, v in lines.items()}
            self.breaks = new          # atomic swap: safe while the program runs
        elif cmd == "watches":
            self.watches = list(msg.get("watches") or [])
        elif cmd == "pause":
            self.pause_requested = True

    # ------------------------------------------------------------------ tracing
    def trace_dispatch(self, frame, event, arg):
        if event == "call" and self.is_user(frame.f_code.co_filename):
            return self.local_trace
        return None

    def local_trace(self, frame, event, arg):
        if event == "line":
            self.on_line(frame)
        elif event == "return":
            if self.mode in ("next", "out") and frame is self.target_frame:
                self.mode = "step"
                self.target_frame = None
        return self.local_trace

    def on_line(self, frame):
        reason = None
        if self.pause_requested:
            self.pause_requested = False
            reason = "pause"
        elif self.mode == "step":
            reason = "step"
        elif self.mode == "next" and frame is self.target_frame:
            reason = "step"
        else:
            bps = self.breaks.get(self.canon(frame.f_code.co_filename))
            if bps:
                line = frame.f_lineno
                if line in bps:
                    cond = bps[line]
                    if cond:
                        try:
                            if eval(cond, frame.f_globals, frame.f_locals):
                                reason = "breakpoint"
                        except Exception:
                            reason = "breakpoint"
                    else:
                        reason = "breakpoint"
        if reason:
            self.interaction(frame, reason)

    # ------------------------------------------------------------------ pausing
    def build_stack(self, frame):
        stack = []
        f = frame
        while f is not None:
            fn = f.f_code.co_filename
            if self.canon(fn) == HERE:
                break
            stack.append(f)
            f = f.f_back
        return stack

    def frame_info(self, f):
        return {"name": f.f_code.co_name, "file": f.f_code.co_filename, "line": f.f_lineno,
                "user": self.is_user(f.f_code.co_filename)}

    def variables(self, f):
        is_module = f.f_locals is f.f_globals or f.f_code.co_name == "<module>"
        scope = f.f_globals if is_module else f.f_locals
        out = []
        try:
            items = list(scope.items())
        except Exception:
            items = []
        for name, value in items:
            if is_module:
                if name.startswith("__") or isinstance(value, (types.ModuleType, types.FunctionType, type,
                                                                types.BuiltinFunctionType)):
                    continue
            out.append(describe(name, value))
        globals_out = []
        if not is_module:
            for name, value in list(f.f_globals.items()):
                if name.startswith("__") or isinstance(value, (types.ModuleType, types.FunctionType, type,
                                                                types.BuiltinFunctionType)):
                    continue
                globals_out.append(describe(name, value))
        return {"locals": out, "globals": globals_out[:300], "module": is_module}

    def eval_watches(self, f):
        res = []
        for expr in self.watches:
            try:
                value = eval(expr, f.f_globals, f.f_locals)
                res.append({"expr": expr, "value": safe_repr(value), "type": type_name(value)})
            except Exception as e:
                res.append({"expr": expr, "error": "%s: %s" % (type(e).__name__, e)})
        return res

    def send_state(self, event, reason=None):
        f = self.stack[self.current_index]
        payload = {
            "event": event,
            "reason": reason,
            "file": f.f_code.co_filename,
            "line": f.f_lineno,
            "frame": self.current_index,
            "stack": [self.frame_info(x) for x in self.stack],
            "vars": self.variables(f),
            "watches": self.eval_watches(f),
        }
        if self.exception_text:
            payload["exception"] = self.exception_text
        self.ch.send(payload)

    def interaction(self, frame, reason, post_mortem=False):
        self.stack = self.build_stack(frame)
        if not self.stack:
            return
        self.current_index = 0
        self.send_state("paused", reason)
        while True:
            msg = self.ch.commands.get()
            cmd = msg.get("cmd")
            if cmd == "continue":
                self.mode = "continue"
                break
            if cmd == "step":
                self.mode = "step"
                break
            if cmd == "next":
                self.mode = "next"
                self.target_frame = frame
                break
            if cmd == "out":
                self.mode = "out"
                self.target_frame = frame
                break
            if cmd in ("stop", "disconnect"):
                sys.settrace(None)
                os._exit(0)
            if cmd == "frame":
                idx = int(msg.get("index", 0))
                if 0 <= idx < len(self.stack):
                    self.current_index = idx
                    self.send_state("variables")
            elif cmd == "eval":
                self.evaluate(msg.get("expr", ""))
            elif cmd == "refresh":
                self.send_state("variables")
        self.stack = []
        if not post_mortem:
            self.ch.send({"event": "running"})

    def evaluate(self, expr):
        f = self.stack[self.current_index]
        result = {"event": "evalResult", "expr": expr}
        try:
            try:
                code = compile(expr, "<debug console>", "eval")
            except SyntaxError:
                code = None
            if code is not None:
                value = eval(code, f.f_globals, f.f_locals)
                result.update(value=safe_repr(value, 2000), type=type_name(value))
            else:
                exec(compile(expr, "<debug console>", "exec"), f.f_globals, f.f_locals)
                result.update(value="(done)", type="")
        except BaseException as e:
            result["error"] = "%s: %s" % (type(e).__name__, e)
        self.ch.send(result)
        self.send_state("variables")

    def request_pause(self, *args, **kwargs):
        self.pause_requested = True

    # ------------------------------------------------------------------ running
    def run_script(self, path, args):
        path = os.path.abspath(path)
        sys.argv = [path] + list(args)
        sys.path[0] = os.path.dirname(path)
        main = types.ModuleType("__main__")
        main.__dict__.update({"__name__": "__main__", "__file__": path, "__builtins__": __builtins__,
                              "__package__": None, "__spec__": None, "__cached__": None, "__loader__": None})
        self._runner_main = sys.modules.get("__main__")
        sys.modules["__main__"] = main
        sys.breakpointhook = self.request_pause
        with open(path, "rb") as fh:
            source = fh.read()
        code = compile(source, path, "exec")
        sys.settrace(self.trace_dispatch)
        try:
            exec(code, main.__dict__)
        finally:
            sys.settrace(None)


def _strip_runner_frames(tb):
    while tb is not None and canon(tb.tb_frame.f_code.co_filename) == HERE:
        tb = tb.tb_next
    return tb


def main():
    if len(sys.argv) < 3:
        print("usage: debug_runner.py PORT SCRIPT [ARGS...]", file=sys.stderr)
        sys.exit(2)
    port, script, args = int(sys.argv[1]), sys.argv[2], sys.argv[3:]
    ch = Channel(port)
    dbg = SupraDebugger(ch)
    ch.start_reader()
    ch.send({"event": "hello", "python": sys.version.split()[0], "pid": os.getpid()})
    init = ch.commands.get()
    while init.get("cmd") != "init":
        if init.get("cmd") == "disconnect":
            return 0
        init = ch.commands.get()
    dbg.on_async({"cmd": "breakpoints", "breakpoints": init.get("breakpoints") or {}})
    dbg.watches = list(init.get("watches") or [])
    if init.get("stopOnEntry"):
        dbg.mode = "step"

    exit_code = 0
    try:
        dbg.run_script(script, args)
    except SystemExit as e:
        code = e.code
        exit_code = code if isinstance(code, int) else (0 if code is None else 1)
        if code is not None and not isinstance(code, int):
            print(code, file=sys.stderr)
    except BaseException as e:
        tb = _strip_runner_frames(e.__traceback__)
        sys.stdout.flush()
        traceback.print_exception(type(e), e, tb)
        sys.stderr.flush()
        exit_code = 1
        # Post-mortem: pause in the deepest frame of *your* code so you can inspect variables.
        frame = None
        t = tb
        while t is not None:
            if dbg.is_user(t.tb_frame.f_code.co_filename):
                frame = t.tb_frame
            t = t.tb_next
        if frame is not None:
            dbg.exception_text = "".join(traceback.format_exception_only(type(e), e)).strip()
            try:
                dbg.interaction(frame, "exception", post_mortem=True)
            except Exception:
                pass
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
    ch.send({"event": "exited", "code": exit_code})
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
