"""Gemini ghost text: grey code suggestions while you type. Tab accepts, Esc hides.

Uses a small, fast Gemini model. Requests are spaced out and capped per minute so the free quota is
left for the Gemini chat."""
import collections
import json
import queue
import re
import threading
import time

from PySide6.QtCore import QObject, Signal

from . import gemini

PROMPT = (
    "You are the code-completion engine of a Python editor for beginners. The user's file is below with "
    "<CURSOR> marking where they are typing. Reply with ONLY the exact text to insert at <CURSOR>: no "
    "explanations, no markdown, no backticks, and never repeat code that is already before the cursor. "
    "Usually finish the current line; if the line is already complete, suggest the next line or block "
    "(at most 5 lines, with the right indentation). Keep to the style and names already in the file. "
    "If nothing useful fits, reply with an empty message."
)
MAX_PER_MINUTE = 10          # including hedged requests
MIN_GAP = 1.2                # seconds between requests
HEDGE_AFTER = 2.5            # no reply yet: also ask the second model
TIMEOUT = 9
PREFIX_CHARS = 4000
SUFFIX_CHARS = 1500
MAX_LINES = 6

_thinking = {}               # model -> generationConfig.thinkingConfig that it accepts (or None)


def ghost_models(models):
    """The fastest models for suggestions: newest stable flash-lite, then the flash-lite alias."""
    lite = sorted((m for m in models if gemini._flash_version(m, True) is not None),
                  key=lambda m: gemini._flash_version(m, True), reverse=True)
    order = lite[:1] + ["gemini-flash-lite-latest"] + lite[1:2] + ["gemini-flash-latest"]
    out = []
    for m in order:
        if m not in out and (not models or m in models):
            out.append(m)
    return [m for m in out if not gemini.cooling(m)][:2]


def clean(text, prefix, suffix):
    """Make a model reply safe to show at the cursor."""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("<CURSOR>", "")
    fence = re.match(r"^\s*```[\w+-]*\n(.*?)(\n```\s*)?$", text, re.S)
    if fence:
        text = fence.group(1)
    line_before = prefix.rsplit("\n", 1)[-1]
    stripped = line_before.strip()
    # the model repeated the start of the current line ("cpu = random…" after "    cpu = ")
    if stripped and text.lstrip().startswith(stripped) and len(stripped) >= 3:
        text = text.lstrip()[len(stripped):]
        if line_before.endswith(" "):
            text = text.lstrip(" ")
    else:
        for k in range(min(len(prefix), len(text), 60), 3, -1):
            if prefix.endswith(text[:k]):
                text = text[k:]
                break
    # the line already ends with ")" etc. after the cursor: don't add them twice
    after = suffix.split("\n", 1)[0].strip()
    first, nl, rest = text.partition("\n")
    if after and first.rstrip().endswith(after):
        first = first.rstrip()[:-len(after)]
        text = first + nl + rest
    lines = text.split("\n")[:MAX_LINES]
    text = "\n".join(lines).rstrip()
    if not text.strip():
        return ""
    if not line_before.strip() and text.startswith("\n"):
        text = text.lstrip("\n")
    return text


class GhostClient(QObject):
    """Ask Gemini for a suggestion; emits ready(req_id, text) on the GUI thread ('' = nothing)."""
    ready = Signal(int, str)

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self._times = collections.deque()
        self._last = 0.0
        self._paused_until = 0.0
        self.last_error = ""

    def enabled(self):
        s = self.settings
        return bool(s.get("gemini_api_key")) and s.get("gemini_ghost") is not False

    def can_ask(self):
        now = time.monotonic()
        while self._times and now - self._times[0] > 60:
            self._times.popleft()
        return (self.enabled() and now >= self._paused_until and now - self._last >= MIN_GAP
                and len(self._times) < MAX_PER_MINUTE)

    def request(self, req_id, prefix, suffix, filename=""):
        if not self.can_ask():
            return False
        models = ghost_models(self.settings.get("gemini_models_cache") or [])
        if not models:
            self._paused_until = time.monotonic() + 120
            return False
        self._last = time.monotonic()
        self._times.append(self._last)
        key = self.settings.get("gemini_api_key")
        prefix, suffix = prefix[-PREFIX_CHARS:], suffix[:SUFFIX_CHARS]
        threading.Thread(target=self._run, args=(req_id, key, models, prefix, suffix, filename),
                         daemon=True, name="gemini-ghost").start()
        return True

    # ------------------------------------------------------------------ worker thread
    def _ask(self, model, key, prefix, suffix, filename):
        body = {"systemInstruction": {"parts": [{"text": PROMPT}]},
                "contents": [{"role": "user", "parts": [{"text": (f"File: {filename}\n" if filename else "") +
                                                          prefix + "<CURSOR>" + suffix}]}],
                "generationConfig": {"maxOutputTokens": 256, "temperature": 0.2}}
        tries = [_thinking[model]] if model in _thinking else [{"thinkingLevel": "minimal"},
                                                               {"thinkingLevel": "low"}, None]
        last = None
        for t in tries:
            if t:
                body["generationConfig"]["thinkingConfig"] = t
            else:
                body["generationConfig"].pop("thinkingConfig", None)
            try:
                with gemini._request(f"{gemini.API}/models/{model}:generateContent", key, body,
                                     timeout=TIMEOUT) as r:
                    data = json.loads(r.read().decode("utf-8"))
                _thinking[model] = t
                parts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
                return "".join(p.get("text", "") for p in parts if not p.get("thought"))
            except gemini.GeminiError as e:
                last = e
                if e.code == 400 and t is not None:
                    continue           # this model doesn't take that thinking setting
                raise
        raise last or gemini.GeminiError("no reply")

    def _run(self, req_id, key, models, prefix, suffix, filename):
        results = queue.Queue()

        def go(model):
            try:
                results.put((model, self._ask(model, key, prefix, suffix, filename), None))
            except Exception as e:      # noqa: BLE001 - reported below
                results.put((model, None, e))

        started = 1
        threading.Thread(target=go, args=(models[0],), daemon=True).start()
        deadline = time.monotonic() + TIMEOUT + 1
        text, errors = None, 0
        while text is None and time.monotonic() < deadline:
            wait = HEDGE_AFTER if started == 1 and len(models) > 1 else deadline - time.monotonic()
            try:
                model, reply, err = results.get(timeout=max(0.05, wait))
            except queue.Empty:
                if started == 1 and len(models) > 1:
                    started = 2
                    self._times.append(time.monotonic())
                    threading.Thread(target=go, args=(models[1],), daemon=True).start()
                continue
            if err is None:
                gemini.mark_good(model)
                text = reply or ""
                break
            errors += 1
            self.last_error = str(err).split("\n")[0]
            code = getattr(err, "code", None)
            if code in (401, 403):
                self._paused_until = time.monotonic() + 600     # bad key: stop asking for a while
            elif code in (404, 429) or getattr(err, "retryable", False):
                gemini.mark_bad(model, gemini.cooldown_for(err))
                if code == 429:
                    self._paused_until = time.monotonic() + 60
            if started == 1 and len(models) > 1:
                started = 2
                threading.Thread(target=go, args=(models[1],), daemon=True).start()
            elif errors >= started:
                break
        try:
            self.ready.emit(req_id, clean(text or "", prefix, suffix))
        except RuntimeError:
            pass
