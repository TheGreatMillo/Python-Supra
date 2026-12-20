"""Gemini assistant: REST client (streaming, model fallback, file tools) and the chat panel."""
import html
import json
import queue
import re
import socket
import threading
import time
import urllib.error
import urllib.request

from PySide6.QtCore import QObject, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
                               QTextBrowser, QToolButton, QVBoxLayout, QWidget)

from .ai_tools import Proposal, ProgramRun
from .diffview import change_counts, diff_html
from .highlighter import code_to_html
from .icons import icon
from .theme import C

API = "https://generativelanguage.googleapis.com/v1beta"
FALLBACK_MODEL = "gemini-flash-latest"
# Tried (if the account has them) when the preferred models are busy or retired.
FALLBACK_MODELS = ["gemini-flash-latest", "gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-flash-lite-latest"]
MAX_MODEL_TRIES = 6
HEDGE_AFTER = 5           # seconds without a reply before also asking the next model
# A model that was slow or failed is tried last for a while (doubling each time it happens again, up to MAX).
COOL_SLOW, COOL_FAIL, COOL_RATE, COOL_GONE, COOL_MAX = 600, 900, 120, 86400, 7200
FAST_THINKING = {"thinkingLevel": "low"}   # much quicker answers; turned off by "Quick answers" in Settings
MAX_PARALLEL = 3          # models asked at the same time, at most
FIRST_REPLY_TIMEOUT = 60  # give up on a model that sends nothing for this long
MAX_TOOL_ROUNDS = 12
KEY_URL = "https://aistudio.google.com/apikey"

SYSTEM_PROMPT = (
    "You are Supra Assistant, the AI helper built into Python Supra, a Python IDE. "
    "The user is often making games with pygame, pygame-ce or ursina, and may be a beginner. "
    "Be friendly, clear and practical. Keep answers focused. "
    "When you show code, put it in fenced ```python blocks and make it complete and runnable for the part "
    "being changed. pygame-ce and pygame share `import pygame`. Explain errors in plain words first, then the fix."
)

TOOLS_PROMPT = (
    "\n\nYou can read and change the user's files with tools: read_file, list_files, edit_file and write_file. "
    "When the user asks you to fix, change, add to or write code, make the change yourself: use edit_file for "
    "targeted changes (call read_file first if you haven't seen the file's latest text - it may have changed) "
    "and write_file for whole-file rewrites or new files. Afterwards, say briefly what you changed and why; "
    "don't paste the whole file back into the chat. Changes appear in the editor straight away; the user can "
    "undo them with Ctrl+Z and saves with Ctrl+S. When the user only asks a question, just answer it without "
    "editing anything."
)
REVIEW_PROMPT = (
    " The user approves each change before it is made: if a tool result says the user rejected a change, don't "
    "make it again; ask what they would like instead."
)
RUN_PROMPT = (
    " You can also run a file with run_program to see its output and errors (there is no screen or sound, and "
    "input() is answered from input_lines). Run the program after fixing a crash to check the fix, and when the "
    "user asks you to test something. Don't run programs just to answer a question."
)


# --------------------------------------------------------------------------- REST helpers
class GeminiError(Exception):
    def __init__(self, message, code=None, retryable=False, short="failed"):
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.short = short  # e.g. "is busy", used in "gemini-x is busy - trying gemini-y…"


def _timeout_error():
    return GeminiError("Gemini didn't respond in time. Check your internet connection and try again.",
                       "timeout", True, "didn't respond in time")


def _request(url, key, body=None, timeout=60):
    headers = {"x-goog-api-key": key, "Content-Type": "application/json"}
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode("utf-8")).get("error", {}).get("message", "")
        except Exception:
            msg = ""
        if e.code in (401, 403) or (e.code == 400 and ("API key" in msg or "API_KEY" in msg)):
            raise GeminiError(f"Your API key was rejected ({e.code}). Check it in Settings → Gemini.\n{msg}", e.code)
        if e.code == 429:
            raise GeminiError("Rate limit or quota reached (429). Wait a minute and try again.\n" + msg,
                              429, True, "hit its usage limit")
        if e.code == 404:
            raise GeminiError(f"Model not found (404). Pick another model in Settings → Gemini.\n{msg}",
                              404, True, "isn't available")
        if e.code in (500, 502, 503, 504):
            raise GeminiError(f"Gemini is overloaded or having problems right now ({e.code}). "
                              f"Try again in a moment.\n{msg}", e.code, True, "is busy")
        raise GeminiError(f"Gemini API error {e.code}: {msg or e.reason}", e.code, e.code == 400, "returned an error")
    except (TimeoutError, socket.timeout):
        raise _timeout_error()
    except urllib.error.URLError as e:
        if isinstance(e.reason, (TimeoutError, socket.timeout)):
            raise _timeout_error()
        raise GeminiError(f"Couldn't reach Gemini: {e.reason}. Check your internet connection.", "network")


def list_models(key):
    with _request(f"{API}/models?pageSize=1000", key, timeout=20) as r:
        data = json.loads(r.read().decode("utf-8"))
    out = []
    for m in data.get("models", []):
        if "generateContent" in m.get("supportedGenerationMethods", []):
            name = m.get("name", "").removeprefix("models/")
            if name.startswith("gemini"):
                out.append(name)
    return out


def pick_auto(models):
    """Newest stable 'gemini-X-flash', else a flash preview/alias, else anything."""
    best, best_key = None, None
    for name in models:
        m = re.fullmatch(r"gemini-(\d+(?:\.\d+)?)-flash(-preview(?:-[\w-]+)?)?", name)
        if not m:
            continue
        key = (0 if m.group(2) else 1, float(m.group(1)))  # stable first, then newest version
        if best_key is None or key > best_key:
            best, best_key = name, key
    if best:
        return best
    for pref in ("gemini-flash-latest", "gemini-pro-latest"):
        if pref in models:
            return pref
    flash = [m for m in models if "flash" in m and "image" not in m and "tts" not in m and "live" not in m]
    return flash[0] if flash else (models[0] if models else FALLBACK_MODEL)


def _flash_version(name, lite=False):
    m = re.fullmatch(r"gemini-(\d+(?:\.\d+)?)-flash" + ("-lite" if lite else ""), name)
    return float(m.group(1)) if m else None


def model_candidates(models, choice="auto", last_good=""):
    """Models to try, in order: the user's pick, the last one that worked, the newest stable flash, then
    other stable flash models, the 'latest' aliases and the lite models as fallbacks."""
    order = []

    def add(name, force=False):
        if name and name not in order and (force or not models or name in models):
            order.append(name)

    if choice and choice != "auto":
        add(choice, force=True)
    add(last_good)
    if models:
        add(pick_auto(models))
    stable = sorted((m for m in models if _flash_version(m) is not None), key=_flash_version, reverse=True)
    lite = sorted((m for m in models if _flash_version(m, True) is not None),
                  key=lambda m: _flash_version(m, True), reverse=True)
    for name in stable[:2] + ["gemini-flash-latest"] + lite[:1] + ["gemini-flash-lite-latest"] + stable[2:]:
        add(name)
    for name in FALLBACK_MODELS:
        add(name)
    # models that were slow or failing lately go last (soonest-recovered first)
    healthy = [m for m in order if not cooling(m)]
    cold = sorted((m for m in order if cooling(m)), key=lambda m: _health.get(m, [0])[0])
    return (healthy + cold)[:MAX_MODEL_TRIES]


# --------------------------------------------------------------------------- model health
_health_lock = threading.Lock()
_health = {}            # model -> [cool until (time.time()), strikes, last marked]
_no_thinking_level = set()   # models that rejected FAST_THINKING


def load_health(data):
    with _health_lock:
        _health.clear()
        for m, v in (data or {}).items():
            if isinstance(v, list) and len(v) == 3:
                _health[m] = [float(v[0]), int(v[1]), float(v[2])]


def health_snapshot():
    """What to save in settings: only recent entries."""
    now = time.time()
    with _health_lock:
        return {m: list(v) for m, v in _health.items() if v[0] > now or now - v[2] < 3600}


def mark_bad(model, seconds):
    now = time.time()
    with _health_lock:
        until, strikes, last = _health.get(model, [0.0, 0, 0.0])
        strikes = strikes + 1 if now - last < 3600 else 1
        if seconds < COOL_GONE:
            seconds = min(COOL_MAX, seconds * 2 ** (strikes - 1))
        _health[model] = [max(until, now + seconds), strikes, now]


def mark_good(model):
    with _health_lock:
        _health.pop(model, None)


def cooling(model):
    with _health_lock:
        v = _health.get(model)
    return bool(v and v[0] > time.time())


def cooldown_for(err):
    code = getattr(err, "code", None)
    if code == 404:
        return COOL_GONE
    if code == 429:
        return COOL_RATE
    return COOL_FAIL


def _add_part(parts, part):
    """Collect streamed parts, joining plain text pieces; anything else (function calls, thought
    signatures) is kept exactly as sent, because Gemini needs it back unchanged."""
    if set(part) == {"text"} and parts and set(parts[-1]) == {"text"}:
        parts[-1]["text"] += part["text"]
    else:
        parts.append(dict(part))


def _close_late(results, n):
    """Close replies from models that answered after another model already won the race."""
    for _ in range(n):
        try:
            _, resp, _ = results.get(timeout=FIRST_REPLY_TIMEOUT + 10)
        except queue.Empty:
            return
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass


class GeminiWorker(QObject):
    """One request to Gemini on a background thread (a daemon thread, so it never blocks closing the IDE).
    Tries the next model when one is busy or retired, and reports every part of the reply when done."""
    chunk = Signal(str)            # answer text as it streams in
    status = Signal(str)           # progress, e.g. "gemini-x is busy - trying gemini-y…"
    failed = Signal(str)
    modelResolved = Signal(str, list)   # the model that answered, and the account's model list
    turnDone = Signal(list)        # all parts of the reply (text, function calls…)
    finished = Signal()

    def __init__(self, key, model_choice, contents, cached_models, last_good="", tools=None, system_extra="",
                 fast=True):
        super().__init__()
        self.key, self.model_choice, self.contents = key, model_choice, contents
        self.fast = fast
        self.cached_models = list(cached_models or [])
        self.last_good = last_good
        self.tools = tools
        self.system_extra = system_extra
        self.cancelled = False
        self._emitted = False
        self._resp = None
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run, name="gemini", daemon=True)
        self._thread.start()

    def is_running(self):
        return bool(self._thread and self._thread.is_alive())

    def cancel(self):
        self.cancelled = True
        resp = self._resp
        if resp is not None:  # unblock a read that is waiting on the network
            try:
                resp.fp.raw._sock.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass

    def _run(self):
        try:
            self._work()
        except GeminiError as e:
            if not self.cancelled:
                self.failed.emit(str(e))
        except Exception as e:  # anything unexpected still ends the request visibly
            if not self.cancelled:
                self.failed.emit(f"{type(e).__name__}: {e}")
        finally:
            self.finished.emit()

    def _work(self):
        models = self.cached_models
        if not models:
            try:
                models = list_models(self.key)
            except GeminiError as e:
                if e.code in (400, 401, 403):
                    raise
                models = []
        remaining = model_candidates(models, self.model_choice, self.last_good)
        while remaining and not self.cancelled:
            model, resp, remaining = self._open_first(remaining)
            if resp is None:   # cancelled
                return
            try:
                parts = self._read(resp)
            except GeminiError as e:
                if e.retryable and not self.cancelled:
                    mark_bad(model, cooldown_for(e))
                if e.retryable and remaining and not self._emitted and not self.cancelled:
                    self.status.emit(f"{model} {e.short} — trying {remaining[0]}…")
                    continue
                raise
            if self.cancelled:
                return
            mark_good(model)
            self.modelResolved.emit(model, models)
            self.turnDone.emit(parts)
            return

    def _open_first(self, candidates):
        """Ask candidates[0]; if it hasn't started answering after HEDGE_AFTER seconds, also ask the next
        model (up to MAX_PARALLEL at once). A model that fails hands over to the next one immediately.
        Gemini sends nothing until the first words are ready, so this is the only way to tell a stuck model
        from a slow one. Returns (model, response, candidates not tried yet); losers are closed quietly."""
        system = SYSTEM_PROMPT + (TOOLS_PROMPT + self.system_extra if self.tools else "")
        body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": self.contents}
        if self.tools:
            body["tools"] = [{"functionDeclarations": self.tools}]
        results = queue.Queue()
        state = {"next": 0, "in_flight": 0, "launched": 0.0, "flying": {}}   # flying: model -> when asked

        def attempt(model):
            url = f"{API}/models/{model}:streamGenerateContent?alt=sse"
            quick = self.fast and model not in _no_thinking_level and (
                model.startswith("gemini-3") or model.endswith("-latest"))
            try:
                if quick:
                    try:
                        b = dict(body, generationConfig={"thinkingConfig": FAST_THINKING})
                        results.put((model, _request(url, self.key, b, timeout=FIRST_REPLY_TIMEOUT), None))
                        return
                    except GeminiError as e:
                        if e.code != 400:
                            raise
                        _no_thinking_level.add(model)   # this model doesn't take the setting: ask normally
                results.put((model, _request(url, self.key, body, timeout=FIRST_REPLY_TIMEOUT), None))
            except Exception as e:  # noqa: BLE001 - handed to the waiting loop below
                results.put((model, None, e))

        def launch():
            model = candidates[state["next"]]
            state["next"] += 1
            state["in_flight"] += 1
            state["flying"][model] = time.monotonic()
            state["launched"] = time.monotonic()
            threading.Thread(target=attempt, args=(model,), name="gemini-try", daemon=True).start()
            return model

        def drop_the_rest():
            n = state["in_flight"]
            if n:
                threading.Thread(target=_close_late, args=(results, n), daemon=True).start()

        current = launch()
        last_err = None
        while True:
            if self.cancelled:
                drop_the_rest()
                return None, None, []
            try:
                model, resp, err = results.get(timeout=0.25)
            except queue.Empty:
                slow = time.monotonic() - state["launched"] >= HEDGE_AFTER
                if slow and state["next"] < len(candidates) and state["in_flight"] < MAX_PARALLEL:
                    nxt = launch()
                    self.status.emit(f"{current} is slow to answer — also asking {nxt}…")
                    current = nxt
                continue
            state["in_flight"] -= 1
            asked = state["flying"].pop(model, 0.0)
            if resp is not None:
                for slow, when in state["flying"].items():   # asked earlier, still silent: try last for a while
                    if when < asked:
                        mark_bad(slow, COOL_SLOW)
                drop_the_rest()
                return model, resp, candidates[state["next"]:]
            if not isinstance(err, GeminiError):
                err = GeminiError(f"{type(err).__name__}: {err}", "network", True, "failed")
            if err.retryable:
                mark_bad(model, cooldown_for(err))
            last_err = err
            if not err.retryable:   # e.g. the key was rejected: every model would say the same
                drop_the_rest()
                raise err
            if state["next"] < len(candidates):
                nxt = launch()
                self.status.emit(f"{model} {err.short} — trying {nxt}…")
                current = nxt
            elif state["in_flight"] == 0:
                raise last_err

    def _read(self, resp):
        parts = []
        self._resp = resp
        try:
            for raw in resp:
                if self.cancelled:
                    return parts
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                try:
                    payload = json.loads(line[5:].strip())
                except ValueError:
                    continue
                if "error" in payload:
                    err = payload["error"]
                    code = err.get("code")
                    raise GeminiError(f"Gemini error: {err.get('message', 'Unknown error')}", code,
                                      code in (429, 500, 502, 503, 504), "is busy")
                for cand in payload.get("candidates", []):
                    for part in cand.get("content", {}).get("parts", []):
                        _add_part(parts, part)
                        text = part.get("text")
                        if text and not part.get("thought"):
                            self._emitted = True
                            self.chunk.emit(text)
                    reason = cand.get("finishReason")
                    if reason in ("SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT"):
                        note = f"\n\n_(Response stopped by Gemini: {reason})_"
                        self._emitted = True
                        self.chunk.emit(note)
                        _add_part(parts, {"text": note})
                    elif reason == "MALFORMED_FUNCTION_CALL":
                        note = "\n\n_(Gemini tried to change a file but sent a broken request — ask again.)_"
                        self.chunk.emit(note)
                        _add_part(parts, {"text": note})
        except (TimeoutError, socket.timeout, OSError) as e:
            if self.cancelled:
                return parts
            if isinstance(e, (TimeoutError, socket.timeout)):
                raise _timeout_error()
            raise GeminiError(f"The connection to Gemini dropped: {e}", "network", True, "lost the connection")
        finally:
            self._resp = None
            try:
                resp.close()
            except Exception:
                pass
        has_call = any("functionCall" in p for p in parts)
        has_text = any(p.get("text") and not p.get("thought") for p in parts)
        if not has_call and not has_text and not self.cancelled:
            note = "_(Gemini returned an empty answer — try rephrasing.)_"
            self.chunk.emit(note)
            parts.append({"text": note})
        return parts


# --------------------------------------------------------------------------- markdown → HTML
def _inline(text):
    t = html.escape(text)
    t = re.sub(r"`([^`]+)`", lambda m: f'<code style="background:{C["bg3"]}; color:{C["yellow"]};">&nbsp;{m.group(1)}&nbsp;</code>', t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", t)
    t = re.sub(r"(?<![\w_])_(?!\s)(.+?)(?<!\s)_(?![\w_])", r"<i>\1</i>", t)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", rf'<a style="color:{C["accent"]};" href="\2">\1</a>', t)
    return t


def _text_block(text):
    out, in_list, list_tag = [], False, "ul"
    for line in text.split("\n"):
        s = line.strip()
        m_b = re.match(r"^[-*•]\s+(.*)", s)
        m_n = re.match(r"^(\d+)[.)]\s+(.*)", s)
        if m_b or m_n:
            tag = "ul" if m_b else "ol"
            if not in_list or tag != list_tag:
                if in_list:
                    out.append(f"</{list_tag}>")
                out.append(f'<{tag} style="margin-top:2px; margin-bottom:2px;">')
                in_list, list_tag = True, tag
            out.append(f"<li>{_inline(m_b.group(1) if m_b else m_n.group(2))}</li>")
            continue
        if in_list:
            out.append(f"</{list_tag}>")
            in_list = False
        h = re.match(r"^(#{1,4})\s+(.*)", s)
        if h:
            size = {1: "13pt", 2: "12pt", 3: "11pt", 4: "10pt"}[len(h.group(1))]
            out.append(f'<p style="margin-top:8px; margin-bottom:2px; font-size:{size}; font-weight:600;">{_inline(h.group(2))}</p>')
        elif s == "":
            out.append('<p style="margin:0;"></p>')
        else:
            out.append(f'<p style="margin-top:2px; margin-bottom:2px;">{_inline(line)}</p>')
    if in_list:
        out.append(f"</{list_tag}>")
    return "".join(out)


def markdown_to_html(md, code_store, msg_index):
    parts = re.split(r"```", md)
    out = []
    for i, part in enumerate(parts):
        if i % 2 == 0:
            if part.strip():
                out.append(_text_block(part.strip("\n")))
            continue
        lang, _, code = part.partition("\n")
        lang = lang.strip().lower()
        code = code.rstrip("\n")
        idx = len(code_store)
        code_store.append(code)
        body = code_to_html(code) if lang in ("python", "py", "", "python3") else \
            html.escape(code).replace(" ", "&nbsp;").replace("\n", "<br>")
        link = f'color:{C["accent"]}; text-decoration:none;'
        out.append(
            f'<table width="100%" cellspacing="0" cellpadding="0" style="margin-top:6px; margin-bottom:6px;" '
            f'bgcolor="{C["bg0"]}">'
            f'<tr><td style="padding:5px 10px; color:{C["muted"]}; border-bottom:1px solid {C["border"]};" bgcolor="{C["table_head"]}">'
            f'{html.escape(lang or "code")}&nbsp;&nbsp;&nbsp;'
            f'<a style="{link}" href="supra:copy:{idx}">Copy</a>&nbsp;&nbsp;·&nbsp;&nbsp;'
            f'<a style="{link}" href="supra:insert:{idx}">Insert at cursor</a>&nbsp;&nbsp;·&nbsp;&nbsp;'
            f'<a style="{link}" href="supra:new:{idx}">Open as new file</a></td></tr>'
            f'<tr><td style="padding:8px 10px; font-family:Consolas, \'Cascadia Code\', monospace; font-size:9.5pt;">'
            f'{body}</td></tr></table>')
    return "".join(out)


# --------------------------------------------------------------------------- panel
class ChatInput(QPlainTextEdit):
    submit = Signal()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (e.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self.submit.emit()
            return
        super().keyPressEvent(e)


class AssistantPanel(QWidget):
    insertCode = Signal(str)
    newFile = Signal(str)
    openSettings = Signal()

    def __init__(self, settings, context_provider, tools=None, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.context_provider = context_provider
        self.tools = tools          # FileTools (read/edit files) or None
        self.messages = []          # what the chat shows: user / model / tool / note / error entries
        self.api_history = []       # what Gemini sees: its "contents" list, function calls included
        self.code_store = []
        self.worker = None
        self._turn_start = 0        # api_history length before the current question (to roll back on failure)
        self._tool_rounds = 0
        self._calls = []            # tool calls from Gemini's last reply that haven't run yet
        self._responses = []        # results of this round's tool calls, sent back together
        self._wait = None           # (call, Proposal or ProgramRun, chat message) being waited on
        self._auto_accept = False   # "Accept all" was pressed for this question
        load_health(settings.get("gemini_model_cooldown") or {})
        self._render_timer = QTimer(self, singleShot=True, interval=70)
        self._render_timer.timeout.connect(self.render)
        self._tick = QTimer(self, interval=1000)   # updates "Thinking… 7s"
        self._tick.timeout.connect(self._on_tick)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        head = QFrame()
        head.setObjectName("panelHeader")
        h = QHBoxLayout(head)
        h.setContentsMargins(10, 4, 4, 4)
        logo = QLabel()
        logo.setPixmap(icon("sparkle", "gemini").pixmap(16, 16))
        h.addWidget(logo)
        self.model_label = QLabel("Gemini")
        self.model_label.setStyleSheet(f"color:{C['text_dim']}; font-weight:600;")
        h.addWidget(self.model_label, 1)
        newb = QToolButton()
        newb.setIcon(icon("plus"))
        newb.setToolTip("New chat")
        newb.clicked.connect(self.new_chat)
        setb = QToolButton()
        setb.setIcon(icon("key"))
        setb.setToolTip("API key & model")
        setb.clicked.connect(self.openSettings.emit)
        h.addWidget(newb)
        h.addWidget(setb)
        lay.addWidget(head)

        # API key slot (shown when no key is saved)
        self.key_card = QFrame()
        self.key_card.setObjectName("card")
        kc = QVBoxLayout(self.key_card)
        kc.setContentsMargins(14, 14, 14, 14)
        t = QLabel("Connect Gemini")
        t.setStyleSheet("font-size: 12pt; font-weight: 600;")
        kc.addWidget(t)
        d = QLabel("Paste your Gemini API key to get coding help, explanations and error fixes right inside "
                   "Python Supra. Keys are free to create in Google AI Studio.")
        d.setWordWrap(True)
        d.setStyleSheet(f"color:{C['text_dim']};")
        kc.addWidget(d)
        self.key_edit = QLineEdit(placeholderText="API key")
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.returnPressed.connect(self._save_key)
        kc.addWidget(self.key_edit)
        kr = QHBoxLayout()
        save = QPushButton("Save key")
        save.setProperty("accent", True)
        save.clicked.connect(self._save_key)
        get = QPushButton("Get a key ↗")
        get.setProperty("flat", True)
        get.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(KEY_URL)))
        kr.addWidget(save)
        kr.addWidget(get)
        kr.addStretch(1)
        kc.addLayout(kr)
        note = QLabel("Saved on this computer only, in your Python Supra settings file.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        kc.addWidget(note)
        wrap = QWidget()
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(10, 10, 10, 10)
        wl.addWidget(self.key_card)
        wl.addStretch(1)
        self.key_wrap = wrap
        lay.addWidget(wrap, 1)

        self.chat = QTextBrowser()
        self.chat.setObjectName("chat")
        self.chat.setOpenLinks(False)
        self.chat.anchorClicked.connect(self._link)
        self.chat.document().setDocumentMargin(10)
        lay.addWidget(self.chat, 1)

        chips = QHBoxLayout()
        chips.setContentsMargins(8, 6, 8, 0)
        chips.setSpacing(4)
        for label, kind in (("Explain", "explain"), ("Fix error", "fix"), ("Improve", "improve"), ("Comment", "comment")):
            b = QPushButton(label)
            b.setProperty("flat", True)
            b.setStyleSheet(f"border:1px solid {C['border']}; border-radius:10px; padding:3px 10px;")
            b.clicked.connect(lambda _=False, k=kind: self.quick(k))
            chips.addWidget(b)
        chips.addStretch(1)
        self.chips = QWidget()
        self.chips.setLayout(chips)
        lay.addWidget(self.chips)

        box = QFrame()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(8, 6, 8, 8)
        bl.setSpacing(4)
        self.input = ChatInput()
        self.input.setPlaceholderText("Ask Gemini about your code…  (Enter to send, Shift+Enter for new line)")
        self.input.setFixedHeight(70)
        self.input.setStyleSheet(f"border:1px solid {C['border']}; border-radius:6px; padding:4px; background:{C['bg2']};")
        self.input.submit.connect(self.send)
        bl.addWidget(self.input)
        row = QHBoxLayout()
        self.include = QCheckBox("Include current file")
        self.include.setChecked(bool(settings.get("gemini_include_file")))
        self.include.toggled.connect(lambda v: settings.set("gemini_include_file", v))
        row.addWidget(self.include)
        row.addStretch(1)
        self.send_btn = QPushButton("Send")
        self.send_btn.setIcon(icon("send", "#ffffff"))
        self.send_btn.setProperty("accent", True)
        self.send_btn.clicked.connect(self._send_or_stop)
        row.addWidget(self.send_btn)
        bl.addLayout(row)
        self.input_box = box
        lay.addWidget(box)

        self.refresh_key_state()
        self.render()

    # ------------------------------------------------------------------ key / model
    def refresh_key_state(self):
        has = bool((self.settings.get("gemini_api_key") or "").strip())
        self.key_wrap.setVisible(not has)
        for w in (self.chat, self.chips, self.input_box):
            w.setVisible(has)
        model = self.settings.get("gemini_model") or "auto"
        self.model_label.setText("Gemini" + ("" if model == "auto" else f"  ·  {model}"))

    def _save_key(self):
        key = self.key_edit.text().strip()
        if key:
            self.settings.set("gemini_api_key", key, save=False)
            self.settings.set("gemini_models_cache", [], save=False)
            self.settings.set("gemini_last_good_model", "")
            self.key_edit.clear()
            self.refresh_key_state()
            self.input.setFocus()

    # ------------------------------------------------------------------ chat
    def busy(self):
        return bool(self.worker or self._wait or self._calls)

    def new_chat(self):
        if self.busy():
            self._stop()
        self.messages = []
        self.api_history = []
        self.render()

    def quick(self, kind):
        ctx = self.context_provider()
        sel = ctx.get("selection")
        target = "the selected code" if sel else "my current file"
        if kind == "explain":
            self.send(f"Explain what {target} does, step by step.")
        elif kind == "fix":
            err = ctx.get("error")
            if not err:
                self._add_note("No error found in the Output console yet — run your program first (F5).")
                return
            self.send("My program crashed with this error. Explain what went wrong and show the fix:\n"
                      f"```\n{err}\n```", include_error=False)
        elif kind == "improve":
            self.send(f"Review {target}: point out bugs or bad practices and show an improved version.")
        elif kind == "comment":
            self.send(f"Add clear comments and docstrings to {target}. Return the full commented code.")

    def _add_note(self, text):
        self.messages.append({"role": "note", "text": text})
        self.render()

    def _send_or_stop(self):
        if self.busy():
            self._stop()
        else:
            self.send()

    def send(self, text=None, include_error=True):
        if self.busy():
            if self._wait and isinstance(self._wait[1], Proposal):
                self._add_note("Accept or reject Gemini's change first (or press Stop).")
            return
        key = (self.settings.get("gemini_api_key") or "").strip()
        if not key:
            self.refresh_key_state()
            return
        if text is None:
            text = self.input.toPlainText().strip()
            if not text:
                return
            self.input.clear()
        ctx = self.context_provider()
        context_parts = []
        if ctx.get("name"):
            context_parts.append(f"(The file open in the editor is `{ctx['name']}`.)")
        if self.include.isChecked() and ctx.get("code") is not None:
            code = ctx["code"]
            if len(code) > 80_000:
                code = code[:80_000] + "\n# … (file truncated)"
            context_parts.append(f"Current file `{ctx.get('name', 'untitled.py')}`:\n```python\n{code}\n```")
        if ctx.get("selection"):
            context_parts.append(f"Selected code:\n```python\n{ctx['selection']}\n```")
        full = "\n\n".join(context_parts + [text])

        self._turn_start = len(self.api_history)
        self.api_history.append({"role": "user", "parts": [{"text": full}]})
        self._tool_rounds = 0
        self._auto_accept = False
        self.messages.append({"role": "user", "text": text})
        self._start_worker()

    def _start_worker(self):
        key = (self.settings.get("gemini_api_key") or "").strip()
        last = self.messages[-1] if self.messages else None
        if not (last and last["role"] == "model" and last.get("pending")):
            self.messages.append({"role": "model", "text": "", "pending": True, "started": time.monotonic()})
        self.render()
        w = GeminiWorker(key, self.settings.get("gemini_model") or "auto", list(self.api_history),
                         self.settings.get("gemini_models_cache") or [],
                         self.settings.get("gemini_last_good_model") or "",
                         tools=self.tools.declarations() if self.tools else None,
                         system_extra=self._system_extra(),
                         fast=self.settings.get("gemini_fast") is not False)
        def only_current(fn):  # ignore anything a stopped request still sends
            return lambda *args: fn(*args) if self.worker is w else None

        w.chunk.connect(only_current(self._on_chunk))
        w.status.connect(only_current(self._on_status))
        w.failed.connect(only_current(self._on_fail))
        w.modelResolved.connect(only_current(self._on_model))
        w.turnDone.connect(only_current(self._on_turn_done))
        w.finished.connect(only_current(self._on_done))
        self.worker = w
        w.start()
        self._tick.start()
        self._set_busy_ui(True)

    def _system_extra(self):
        if not self.tools:
            return ""
        return (REVIEW_PROMPT if self.tools.review_edits() else "") + (RUN_PROMPT if self.tools.can_run() else "")

    def _set_busy_ui(self, busy):
        self.send_btn.setText("Stop" if busy else "Send")
        self.send_btn.setIcon(icon("stop" if busy else "send", "#ffffff"))

    def _pending(self):
        m = self.messages[-1] if self.messages else None
        return m if m and m["role"] == "model" and m.get("pending") else None

    def _on_tick(self):
        m = self._pending()
        if m and not m["text"]:
            self.render()

    def _on_status(self, text):
        m = self._pending()
        if m is not None:
            m["status"] = text
            self.render()

    def _on_model(self, model, models):
        if models:
            self.settings.set("gemini_models_cache", models, save=False)
        self.settings.set("gemini_last_good_model", model, save=False)
        self.settings.set("gemini_model_cooldown", health_snapshot())
        self.model_label.setText(f"Gemini  ·  {model}")

    def _on_chunk(self, text):
        m = self._pending() or (self.messages[-1] if self.messages and self.messages[-1]["role"] == "model" else None)
        if m is not None:
            m["text"] += text
            m.pop("status", None)
            if not self._render_timer.isActive():
                self._render_timer.start()

    def _on_turn_done(self, parts):
        """Gemini finished a reply. If it asked to use tools, they run once its request has ended."""
        self.api_history.append({"role": "model", "parts": parts})
        calls = [p["functionCall"] for p in parts if isinstance(p.get("functionCall"), dict)]
        m = self._pending()
        if m is not None:
            m["pending"] = False
            if not m["text"]:
                self.messages.remove(m)
        if not calls:
            return
        if self.tools is None or self._tool_rounds >= MAX_TOOL_ROUNDS:
            self.messages.append({"role": "note", "text": "Gemini wanted to keep changing files — stopped after "
                                                          f"{MAX_TOOL_ROUNDS} steps. Ask it to continue if needed."})
            self._close_round(calls, "Stopped: too many steps.", "(Stopped after too many steps.)")
            return
        self._tool_rounds += 1
        self._calls = list(calls)
        self._responses = []
        self.render()

    def _close_round(self, calls, error, model_text):
        """Answer every call with an error and end the turn, so the history stays valid for the next question."""
        self.api_history.append({"role": "user", "parts": self._responses + [
            {"functionResponse": self._response_body(c, {"error": error})} for c in calls]})
        self.api_history.append({"role": "model", "parts": [{"text": model_text}]})
        self._responses = []

    @staticmethod
    def _response_body(call, result):
        fr = {"name": call.get("name", ""), "response": result}
        if call.get("id"):
            fr["id"] = call["id"]
        return fr

    def _next_call(self):
        """Run the waiting tool calls in order. Stops at one that needs the user (an edit to approve) or that
        runs in the background (a program); it carries on from its handler."""
        while self._calls:
            call = self._calls.pop(0)
            out = self.tools.run(call.get("name", ""), call.get("args") or {})
            if isinstance(out, Proposal):
                if self._auto_accept:
                    out = self.tools.apply(out)
                else:
                    a, r = change_counts(out.before, out.after)
                    msg = {"role": "review", "text": out.title(), "state": "pending", "added": a, "removed": r,
                           "diff": diff_html(out.before, out.after, context=2, max_lines=160, font_pt=8)}
                    self.messages.append(msg)
                    self._wait = (call, out, msg)
                    self._set_busy_ui(True)
                    self.render()
                    return
            if isinstance(out, ProgramRun):
                msg = {"role": "tool", "text": f"Running {out.label}… (up to {out.timeout}s)", "kind": "running"}
                self.messages.append(msg)
                self._wait = (call, out, msg)
                out.done.connect(self._run_done)
                self._set_busy_ui(True)
                self._tick.start()
                out.start()
                self.render()
                return
            self._tool_result(call, *out)
        self._round_done()

    def _tool_result(self, call, result, summary, kind, msg=None):
        if msg is None:
            self.messages.append({"role": "tool", "text": summary, "kind": kind})
        self._responses.append({"functionResponse": self._response_body(call, result)})

    def _round_done(self):
        self.api_history.append({"role": "user", "parts": self._responses})
        self._responses = []
        self._start_worker()

    def _decide(self, msg_index, action):
        """Accept / reject / accept all, from the links on a review card."""
        if not self._wait or not isinstance(self._wait[1], Proposal):
            return
        call, proposal, msg = self._wait
        if msg_index >= len(self.messages) or self.messages[msg_index] is not msg:
            return
        self._wait = None
        if action in ("accept", "acceptall"):
            if action == "acceptall":
                self._auto_accept = True
            result, summary, kind = self.tools.apply(proposal)
            msg["state"] = "accepted" if kind == "edit" else "failed"
            msg["summary"] = summary
        else:
            result = {"rejected": True, "error": "The user rejected this change, so it was not made."}
            msg["state"] = "rejected"
            msg["summary"] = f"You rejected the change to {proposal.label}"
        self._tool_result(call, result, "", "", msg=msg)
        self._next_call()

    def _run_done(self, result, summary, kind):
        if not self._wait or self._wait[1] is not self.sender():
            return
        call, run, msg = self._wait
        self._wait = None
        msg["text"], msg["kind"] = summary, kind
        tail = run.tail(10)
        if tail:
            msg["output"] = tail
        self._tool_result(call, result, summary, kind, msg=msg)
        self._next_call()

    def _on_fail(self, msg):
        m = self._pending()
        if m is not None and not m["text"]:
            self.messages.remove(m)
        del self.api_history[self._turn_start:]   # so the next question starts from a clean history
        self._calls = []
        self.messages.append({"role": "error", "text": msg})
        self.render()

    def _on_done(self):
        self.worker = None
        if self._calls:
            self._next_call()
            return
        self._finish()

    def _finish(self):
        self._tick.stop()
        m = self._pending()
        if m is not None:
            m["pending"] = False
            m.pop("status", None)
        self._set_busy_ui(False)
        self.settings.set("gemini_model_cooldown", health_snapshot(), save=False)
        self.settings.save()
        self.render()

    def _stop(self):
        w = self.worker
        if w:
            for sig in (w.chunk, w.status, w.failed, w.modelResolved, w.turnDone, w.finished):
                try:
                    sig.disconnect()
                except (RuntimeError, TypeError):
                    pass
            w.cancel()   # its thread ends on its own; nothing waits for it
            self.worker = None
            m = self._pending()
            if m is not None and not m["text"]:
                self.messages.remove(m)
            if self.api_history and self.api_history[-1]["role"] == "user":
                del self.api_history[self._turn_start:]
        if self._wait or self._calls:   # stopped while tools were waiting: answer them so the history stays valid
            waiting = []
            if self._wait:
                call, obj, msg = self._wait
                self._wait = None
                waiting.append(call)
                if isinstance(obj, ProgramRun):
                    obj.stop()
                    msg["text"], msg["kind"] = f"Stopped running {obj.label}", "fail"
                else:
                    msg["state"] = "stopped"
                    msg["summary"] = f"Not changed: you pressed Stop"
            waiting += self._calls
            self._calls = []
            self._close_round(waiting, "The user pressed Stop, so this didn't happen.", "(Stopped by the user.)")
        self.messages.append({"role": "note", "text": "Stopped."})
        self._finish()

    # ------------------------------------------------------------------ rendering
    def render(self):
        sb = self.chat.verticalScrollBar()
        at_bottom = sb.value() >= sb.maximum() - 30
        self.code_store = []
        out = [f'<body style="color:{C["text"]}; font-size:10pt;">']
        if not self.messages:
            out.append(
                f'<p style="color:{C["muted"]}; margin-top:20px;" align="center">'
                f'<span style="font-size:22pt; color:{C["gemini"]};">✦</span><br><br>'
                f'Ask anything about your code.<br>Try <b>Explain</b>, or run your game and press <b>Fix error</b> '
                f'if it crashes.</p>')
        for i, m in enumerate(self.messages):
            role = m["role"]
            if role == "user":
                out.append(
                    f'<table width="100%" cellpadding="8" cellspacing="0" style="margin-top:10px;" bgcolor="{C["bg3"]}">'
                    f'<tr><td><span style="color:{C["accent"]}; font-weight:600;">You</span><br>'
                    f'{html.escape(m["text"]).replace(chr(10), "<br>")}</td></tr></table>')
            elif role == "model":
                if m["text"]:
                    body = markdown_to_html(m["text"], self.code_store, i)
                else:
                    secs = int(time.monotonic() - m.get("started", time.monotonic()))
                    body = f'<span style="color:{C["muted"]};">Thinking… {secs}s</span>' if secs >= 1 else \
                        f'<span style="color:{C["muted"]};">Thinking…</span>'
                    if m.get("status"):
                        body += f'<br><span style="color:{C["yellow"]};">{html.escape(m["status"])}</span>'
                out.append(
                    f'<p style="margin-top:12px; margin-bottom:2px;"><span style="color:{C["gemini"]}; font-weight:600;">'
                    f'✦ Gemini</span></p>{body}')
            elif role == "error":
                out.append(f'<p style="color:{C["red"]}; margin-top:10px;">⚠ {html.escape(m["text"]).replace(chr(10), "<br>")}</p>')
            elif role == "note":
                out.append(f'<p style="color:{C["yellow"]}; margin-top:10px;">{html.escape(m["text"])}</p>')
            elif role == "tool":
                kind = m.get("kind")
                color, mark = {"edit": (C["green"], "✎"), "fail": (C["red"], "⚠"), "run": (C["accent"], "▶"),
                               "running": (C["yellow"], "▶")}.get(kind, (C["muted"], "▸"))
                out.append(f'<p style="color:{color}; margin-top:6px; margin-bottom:0;">{mark}&nbsp;'
                           f'{html.escape(m["text"])}</p>')
                if m.get("output"):
                    out.append(f'<table width="100%" cellpadding="5" cellspacing="0" bgcolor="{C["bg0"]}" '
                               f'style="margin-top:3px;"><tr><td style="font-family:Consolas, monospace; '
                               f'font-size:8pt; color:{C["text_dim"]}; white-space:pre-wrap;">'
                               f'{html.escape(m["output"])}</td></tr></table>')
            elif role == "review":
                out.append(self._review_html(i, m))
        out.append("</body>")
        self.chat.setHtml("".join(out))
        if at_bottom or self.busy():
            sb.setValue(sb.maximum())

    def _review_html(self, i, m):
        counts = (f'<span style="color:{C["green"]};">+{m["added"]}</span> '
                  f'<span style="color:{C["red"]};">−{m["removed"]}</span>')
        state = m["state"]
        if state != "pending":
            color, mark = {"accepted": (C["green"], "✓"), "rejected": (C["muted"], "✗"),
                           "stopped": (C["muted"], "✗")}.get(state, (C["red"], "⚠"))
            return (f'<p style="color:{color}; margin-top:6px; margin-bottom:0;">{mark}&nbsp;'
                    f'{html.escape(m.get("summary", m["text"]))}&nbsp;&nbsp;{counts}</p>')
        btn = "text-decoration:none; font-weight:600;"
        return (f'<table width="100%" cellpadding="6" cellspacing="0" style="margin-top:8px;" '
                f'bgcolor="{C["bg3"]}"><tr><td><span style="color:{C["yellow"]}; font-weight:600;">✎ '
                f'{html.escape(m["text"])}</span>&nbsp;&nbsp;{counts}</td></tr></table>'
                f'{m["diff"]}'
                f'<p style="margin-top:6px;">'
                f'<a href="supra:accept:{i}" style="color:{C["green"]}; {btn}">✓ Accept</a>&nbsp;&nbsp;&nbsp;'
                f'<a href="supra:reject:{i}" style="color:{C["red"]}; {btn}">✗ Reject</a>&nbsp;&nbsp;&nbsp;'
                f'<a href="supra:acceptall:{i}" style="color:{C["text_dim"]}; {btn}">Accept all'
                f'</a></p>')

    def _link(self, url: QUrl):
        s = url.toString()
        if s.startswith("supra:"):
            _, action, idx = s.split(":", 2)
            if action in ("accept", "reject", "acceptall"):
                try:
                    self._decide(int(idx), action)
                except ValueError:
                    pass
                self.render()
                return
            try:
                code = self.code_store[int(idx)]
            except (ValueError, IndexError):
                return
            if action == "copy":
                QGuiApplication.clipboard().setText(code)
            elif action == "insert":
                self.insertCode.emit(code)
            elif action == "new":
                self.newFile.emit(code)
        elif url.scheme() in ("http", "https"):
            QDesktopServices.openUrl(url)
