"""The /v1/session orchestrator (protocol in context/contracts.md).

audio -> STT -> Turn -> (Guard.check || ContextEngine.retrieve) -> Brain.respond -> text -> TTS -> audio,
with tool calls run as they arrive and fed back through brain.tool_result.
"""
from __future__ import annotations

import array
import asyncio
import inspect
import json
import logging
import os
import re
import time
import uuid
from collections import deque
from contextlib import aclosing, suppress
from time import perf_counter

from fastapi import WebSocket, WebSocketDisconnect

from core import agenteye
from core.contracts import ContextItem, ContextPack, ToolCall, ToolResult, Transcript, Turn, Verdict
from core.latency import mark, timed

from . import store

log = logging.getLogger("api.session")

DEVICE_TOOLS = {"call_contact", "play_youtube", "open_photos", "open_app", "open_camera_and_capture", "media_control", "open_maps",
                "read_screen", "ui_action", "highlight", "open_ride"}
TIMEOUT_S = {"open_camera_and_capture": 60, "confirm": 60, "highlight": 30, "open_ride": 15}  # open_ride geocodes (5 s cap)  # highlight answers when she taps
DEFAULT_TIMEOUT_S = 20
CONTEXT_BUDGET = 800
ACK_AFTER_S = float(os.environ.get("ACK_AFTER_MS", "800")) / 1000  # 'haan maa' if the brain is silent this long; 0 = off
ONBOARD_LINE = {"accessibility": "screen", "voice_test": "test", "test_voice": "test"}
LISTEN_IDLE_S = 12  # a tapped listen with no words for this long ends with idle (the app's own safety net is 12 s too)
EOS_IDLE_S = 4      # after end_of_speech, a final should come within this; if not, idle
WINDOW_MS = 6000  # after Maga asks her something, how long the mic stays open for an answer (DECISIONS #31)
MEDIA_TOOLS = {"play_youtube", "open_app", "media_control", "open_maps"}  # never re-open the mic after these: the room/video would be heard as her
TOOK = re.compile(r"ले ली|ले लिया|ले ली है|खा ली|खा लिया|\b(le li|le liya|kha li|kha liya|took (it|my|the)|taken|have taken)\b")
YES = re.compile(r"\b(yes|yeah|yep|ok|okay|sure|go ahead|do it|haan|han|ji)\b|हाँ|हां|जी|ठीक|" + TOOK.pattern)
NO = re.compile(r"\b(no|nope|don'?t|do not|cancel|stop|nahi|nahin|mat)\b|नहीं|नही|मत|रुको")
FARE = re.compile(r"\b(how much|fare|price|cost|kitna|kitne|kiraya|rupees?)\b|कितना|कितने|किराया|पैसे|रुपये|₹")
VEHICLE = re.compile(r"\b(auto|autos|rickshaw|cab|cabs|car|taxi|sedan|suv|uber go|moto|bike|uber xl|premier|ola mini)\b|"
                     r"ऑटो|कैब|कार|गाड़ी|गाडी|टैक्सी|बाइक|मोटो|सेडान|रिक्शा")
LOUD = 800  # peak amplitude that counts as her voice (for ttfa's start point)
WARM_EVERY_S = 60  # while a session is open, keep OpenAI's connection + prompt cache and Sarvam's TLS warm
EPISODE_IDLE_S = 90  # a conversation ends after this much quiet (or on disconnect); then it becomes an episode

# ponytail: canned per-language lines, addressed to "amma"; move into the persona pack if a second tenant needs them
SCAM_WARNING = {
    "hi-IN": "{a}, अभी जो मैसेज आया है वो धोखा लग रहा है। किसी को OTP, PIN या पैसे मत दीजिए, "
             "और उस नंबर पर फ़ोन मत कीजिए। मैंने घरवालों को बता दिया है।",
    "en-IN": "{a}, the message that just came looks like a scam. Please don't share any OTP, PIN or money, "
             "and don't call that number. I have told the family.",
}
SORRY = {"hi-IN": "माफ़ कीजिए {a}, एक बार फिर से बोलिए।", "en-IN": "Sorry {a}, could you say that again?"}


# ponytail: the assistant's name in Devanagari, per tenant name; move into the persona pack's aliases if tenants multiply
NAME_SCRIPT = {"Maga": ["मगा", "मागा", "हे मगा", "नमस्ते मगा"]}


def assistant_name(tenant: str) -> str:
    try:
        from brain.brain import persona  # the persona pack names the assistant
        return persona(tenant).get("name") or "Maga"
    except Exception:
        return "Maga"


def address(tenant: str, user: str, lang: str) -> str:
    """How Maga addresses her: settings.address in Hindi ('माँ'), address_en or her name in English."""
    s = store.settings(tenant, user)
    if lang.startswith("hi"):
        return s.get("address") or "माँ"
    return s.get("address_en") or (store.one("select name from users where tenant=? and id=?", tenant, user) or {}).get("name") or ""


def line(table: dict, lang: str) -> str:
    return table.get(lang, table["en-IN"])


def accepted(fn, **kw) -> dict:
    """The optional kwargs (session, keyterms) this provider's stream() takes; the contract only fixes the positional ones."""
    params = inspect.signature(fn).parameters
    return {k: v for k, v in kw.items() if k in params}


# --- warm-up: the first turn after a quiet spell shouldn't pay for cold connections ---------------

LIVE = {"sessions": 0, "warmed": 0.0}
CONNECTED: dict[tuple[str, str], set] = {}  # (tenant, user) -> open Sessions: where proactive speech goes
REMINDERS: dict[tuple[str, str], list] = {}  # (tenant, user) -> reminders still waiting for 'ले ली' (api.proactive)


async def warm(v, engine: bool = True):
    """One throwaway brain turn (imports, TLS, OpenAI prompt cache for the persona prefix, both models),
    Sarvam TLS + cached acks, and the embedder. Never raises."""
    LIVE["warmed"] = time.time()
    t = perf_counter()
    try:
        if engine:  # a query that links a person: the engine's graph channel loads lazily (~700 ms) on the first one
            p = store.one("select name from people where tenant='maga' and user='amma' limit 1") or {"name": "family"}
            # trace=False: a warm-up isn't her question, so it must not show in her Context X-ray or the son's replay
            await v.engine.retrieve("maga", "amma", f"call {p['name']}", 100, **accepted(v.engine.retrieve, trace=False))
        if hasattr(v.tts, "warm"):
            await v.tts.warm("hi-IN")
        turn = Turn(tenant="maga", user="amma", session="warmup", text="Hello", lang="hi-IN", ts=time.time(), native="नमस्ते")
        async with aclosing(v.brain.respond(turn, ContextPack(), "instruct", Verdict("safe"))) as it:
            async for x in it:
                if isinstance(x, ToolCall):
                    break
        getattr(v.brain, "history", {}).pop("warmup", None)
        mark("warmup", "warm", (perf_counter() - t) * 1000)
    except Exception:
        log.exception("warm-up failed; next turn may be slower")


async def keep_warm(v):
    while True:
        await asyncio.sleep(WARM_EVERY_S / 2)
        if LIVE["sessions"] and time.time() - LIVE["warmed"] >= WARM_EVERY_S:
            await warm(v, engine=False)


def own_echo(n: dict) -> bool:
    """A notification that is one of our own alerts coming back (Telegram on the same phone, or our app's own)."""
    app, title, text = str(n.get("app", "")), str(n.get("title", "")), str(n.get("text", ""))
    body = f"{title} {text}".lower()
    if app == "ai.maga.app" or any(m.lower() in body for m in (store.MARKER, store.SUMMARY_MARKER)):
        return True
    return app == "org.telegram.messenger" and ("maga alert" in body or title.strip().lower() in ("maga", "maganotifybot"))


def peak(pcm: bytes) -> int:
    a = array.array("h", pcm[: len(pcm) & ~1])
    return max(max(a), -min(a)) if a else 0


# --- situation: what Maga knows about right now (contracts.md 'Situation', DECISIONS #32) -------------

# Guardian only reads notifications that can carry a scam: messaging, SMS, calls, mail. Everything else (media,
# system, launcher, YouTube, our own app) is skipped before the guard runs.
CHECKED_APPS = {
    "sms", "com.google.android.apps.messaging", "com.android.mms", "com.android.messaging", "com.samsung.android.messaging",
    "com.whatsapp", "com.whatsapp.w4b", "org.telegram.messenger", "org.telegram.messenger.web", "org.thoughtcrime.securesms",
    "com.google.android.dialer", "com.android.dialer", "com.samsung.android.dialer", "com.android.server.telecom",
    "com.truecaller", "com.google.android.gm", "com.microsoft.office.outlook", "com.facebook.orca",
}
WARN_GAP_S = 120  # at most one spoken scam warning per app per this many seconds

QUIET_ACTIONS = {"task_begin", "task_step", "task_state", "read_screen", "highlight", "ui_action", "remember", "recall"}  # loop steps, not things she'd recall


def short(text: str, n: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"


def did(call: ToolCall, r: ToolResult) -> str:
    """One line per action, e.g. "played 'Hanuman Chalisa' on YouTube"."""
    a = call.args or {}
    s = {
        "play_youtube": f"played '{a.get('query') or a.get('video_id', '')}' on YouTube",
        "call_contact": f"called {a.get('name') or a.get('number', '')}",
        "open_app": f"opened {a.get('package', '')}",
        "open_photos": f"showed photos of {a.get('person') or a.get('album') or 'the family'}",
        "media_control": f"media {a.get('action', '')}",
        "open_maps": f"opened Maps {'directions to' if a.get('mode') in ('navigate', 'drive') else 'for'} '{a.get('query', '')}'",
        "open_camera_and_capture": f"took a photo ({a.get('purpose', '')})",
        "confirm": f"asked '{short(a.get('question', ''), 50)}' -> {'yes' if r.data.get('confirmed') else 'no'}",
        "alert_family": f"alerted the family ({a.get('severity', '')}): {short(a.get('summary', ''), 50)}",
    }.get(call.name, f"{call.name} {short(json.dumps(a, ensure_ascii=False), 40)}")
    return s if r.ok else f"{s} (failed: {short(r.data.get('error', ''), 30)})"


def ref_of(call: ToolCall, r: ToolResult, tenant: str, user: str) -> dict:
    """The concrete thing an action touched (DECISIONS 46a), so 'that video again' / 'the temple route' resolve exactly."""
    a, d = call.args or {}, r.data or {}
    if call.name in ("play_youtube", "media_control"):
        vid = d.get("video_id") or a.get("video_id")
        ref = {"video_id": vid, "title": d.get("title") or a.get("query"), "app": d.get("app"),
               "url": d.get("url") or (f"https://www.youtube.com/watch?v={vid}" if vid else None)}
    elif call.name == "open_maps":
        ref = {"query": a.get("query"), "mode": a.get("mode", "search"), "place": d.get("place")}
    elif call.name == "call_contact":
        who = a.get("name") or "", a.get("number") or d.get("number") or ""
        p = store.one("select id, name, phone from people where tenant=? and user=? and (name=? or (phone!='' and phone=?))",
                      tenant, user, *who)
        ref = {"name": who[0] or (p or {}).get("name"), "number": who[1] or (p or {}).get("phone"), "person_id": (p or {}).get("id")}
    elif call.name in ("open_photos", "open_app"):
        ref = {k: a.get(k) for k in ("person", "album", "package")}
    else:
        return {}
    return {k: v for k, v in ref.items() if v not in (None, "")}


class Situation:
    """Per (tenant, user), so it survives a reconnect: the app in front, media state, last turns and actions."""
    def __init__(self):
        self.front: dict = {}
        self.media: dict = {}
        self.turns: deque = deque(maxlen=6)    # (her words in English, Maga's reply)
        self.actions: deque = deque(maxlen=5)  # {line, tool, args, ok, ref, ts}
        self.links: deque = deque(maxlen=3)    # {url, sender, app, ts} from her messages
        self.warned: dict[str, float] = {}     # app -> when Maga last warned her out loud about it

    def items(self) -> list[ContextItem]:
        while len(text := "\n".join(out := self._lines())) > 800 and len(self.turns) > 1:
            self.turns.popleft()  # ~200 tokens: drop the oldest turns first
        return [ContextItem(t, "situation", "situation", 1.0) for t in out]

    def _lines(self) -> list[str]:
        out = []
        if self.front:
            out.append(f"On her screen now: {self.front.get('label') or self.front.get('app')} ({self.front.get('app', '')})")
        if self.media:
            title = f"'{short(self.media['title'], 60)}'" if self.media.get("title") else "media"
            out.append(f"Media: {title} in {self.media.get('app', '')} is {self.media.get('state', '')}")
        if self.turns:
            out.append("Recent turns: " + " | ".join(f"she: {short(h, 70)} / Maga: {short(m, 70) or '(no words)'}"
                                                     for h, m in self.turns))
        if self.actions:
            out.append("Recent actions (oldest first): " + "; ".join(
                a["line"] + (f" {json.dumps(a['ref'], ensure_ascii=False)}" if a.get("ref") else "") for a in self.actions))
        if self.links:
            out.append("Recent links in her messages: " + "; ".join(f"{l['url']} from {l['sender']} ({l['app']})" for l in self.links))
        return out

    def note(self, line: str):
        """A thing Maga did that isn't a tool call (a reminder, a nudge)."""
        self.actions.append({"line": line, "tool": "", "args": {}, "ok": True, "ref": {}, "ts": time.time()})


SITUATIONS: dict[tuple[str, str], Situation] = {}


class Session:
    def __init__(self, ws: WebSocket, v, tenant: str, user: str):
        self.ws, self.v, self.tenant, self.user = ws, v, tenant, user
        self.id = f"s-{uuid.uuid4().hex[:8]}"
        u = store.one("select lang, mode from users where tenant=? and id=?", tenant, user) or {}
        self.lang, self.mode = u.get("lang", "hi-IN"), u.get("mode", "instruct")  # lang: what STT listens for ('auto' ok)
        self.speak_lang = self.lang                                              # what Maga answers in: follows her, per turn
        self.voice = "son"                    # settings.maga_voice: son | daughter (DECISIONS 54); refresh() on PATCH
        self.refresh()
        self.audio: asyncio.Queue[bytes | None] = asyncio.Queue()
        self.pending: dict[str, tuple[str, asyncio.Future]] = {}  # tool call id -> (tool name, result)
        self.turn_task: asyncio.Task | None = None
        self.tasks: set[asyncio.Task] = set()
        self.history: list[str] = []
        self.last_voice: float | None = None  # last loud mic frame: where her speech really ended
        self.eos_at: float | None = None      # end_of_speech hint for the current utterance
        self.replied = True                   # first reply audio of this turn went out (gates the ack)
        self.ttfa_from: float | None = None   # end of her speech, until the first audio byte of the reply
        self.alerted = False                  # emergency already alerted this turn
        self.lock = asyncio.Lock()
        self.idle: asyncio.Task | None = None
        self.mic_open = False                 # idle = drop her audio; opened by start, listen, barge_in or a window
        self.listen_seq, self.heard_seq = 0, -1   # each mic opening is a listen; heard = it became a turn
        self.listen_ids: dict[int, str | None] = {0: None}
        self.listen_timer: asyncio.Task | None = None
        self.window: asyncio.Task | None = None
        self.media = False                    # this turn started media (YouTube, an app)
        self.last_screen: dict = {}           # the latest screen the app pushed (auto mode)
        self.proactive = False                # turn_task is Maga's own ask (a reminder or nudge), not her turn
        self.proactive_from: float | None = None
        self.experts_logged = 0               # brain.expert_answers already copied to the activity log
        self.confirm_via = ""                 # how she answered the last proactive card: card | overlay | voice
        self.home_lang = self.lang if self.lang != "auto" else "hi-IN"  # her profile language: Maga's own lines
        self.sit = SITUATIONS.setdefault((tenant, user), Situation())
        self.said = ""                        # Maga's words this turn (for the situation)
        self.play_end = 0.0                   # when the app will finish playing the audio sent so far (perf_counter)

    # --- io ----------------------------------------------------------------

    async def send(self, **msg):
        async with self.lock:
            await self.ws.send_text(json.dumps(msg, ensure_ascii=False))

    async def send_bytes(self, b: bytes):
        async with self.lock:
            await self.ws.send_bytes(b)
        self.played(b)

    def played(self, pcm: bytes):
        """Track when the app's playback of what we've sent ends (16 kHz s16le = 32 bytes/ms)."""
        self.play_end = max(self.play_end, perf_counter()) + len(pcm) / 32000

    async def state(self, status: str):
        await self.send(type="state", status=status)

    async def open_mic(self, window_ms: int | None = None, lid: str | None = None):
        """She tapped (start/listen/barge_in), or Maga asked her something (window_ms): accept audio again.
        Each opening is a new listen (lid: the app's id for it, echoed on its 'listening' and 'idle')."""
        self.mic_open, self.last_voice = True, None
        self.listen_seq += 1
        self.listen_ids[self.listen_seq] = lid or f"l{self.listen_seq}"
        self.listen_ids.pop(self.listen_seq - 20, None)
        if self.window:
            self.window.cancel()
            self.window = None
        if window_ms:
            await self.send(type="state", status="listening", window_ms=window_ms, listen=self.listen_ids[self.listen_seq])
            self.window = self.spawn(self.close_window(window_ms))
        else:
            await self.send(type="state", status="listening", listen=self.listen_ids[self.listen_seq])
            self.arm_listen(LISTEN_IDLE_S)

    def arm_listen(self, after_s: float):
        """A listen that never becomes a turn (silence, noise, an empty final) still ends with idle."""
        if self.listen_timer:
            self.listen_timer.cancel()
        seq = self.listen_seq

        async def fire():
            await asyncio.sleep(after_s)
            if self.listen_seq == seq and self.mic_open and self.heard_seq != seq:
                await self.go_idle(seq)
        self.listen_timer = self.spawn(fire())

    async def close_window(self, window_ms: int):
        seq = self.listen_seq  # the listen this started under: its idle must not close a newer one
        # the app starts its window when Maga's audio finishes playing, which is later than we finish sending it
        await asyncio.sleep(max(0.0, self.play_end - perf_counter()) + window_ms / 1000)
        if self.mic_open and self.last_voice is None:  # she said nothing: back to idle (if she is talking, the final closes it)
            await self.go_idle(seq)

    async def go_idle(self, seq: int | None = None):
        """End of a turn or of Maga's own line. Turn-scoped: if she opened a newer listen meanwhile (seq is older),
        that listen stays open; the idle still goes out, tagged with the old listen id so the app can ignore it."""
        newer = seq is not None and seq != self.listen_seq
        if not newer:
            self.mic_open = False
            if self.window and self.window is not asyncio.current_task():
                self.window.cancel()
            self.window = None
            if self.listen_timer and self.listen_timer is not asyncio.current_task():
                self.listen_timer.cancel()
        await self.send(type="state", status="idle", listen=self.listen_ids.get(seq if seq is not None else self.listen_seq))

    def spawn(self, coro) -> asyncio.Task:
        t = asyncio.create_task(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)
        return t

    async def run(self):
        first = await self.ws.receive()
        if first["type"] == "websocket.disconnect":
            return
        if first.get("text") and json.loads(first["text"]).get("type") == "start":
            m = json.loads(first["text"])
            self.start(m)
        else:
            await self.on_frame(first)
        log.info("session %s %s/%s mode=%s lang=%s", self.id, self.tenant, self.user, self.mode, self.lang)
        LIVE["sessions"] += 1
        CONNECTED.setdefault((self.tenant, self.user), set()).add(self)
        if time.time() - LIVE["warmed"] >= WARM_EVERY_S:  # she just opened the app: warm while she starts talking
            self.spawn(warm(self.v, engine=False))
        self.spawn(self.listen())
        self.mic_open = True  # accept audio right after start (probe, old clients); the button shows idle until a tap
        await self.state("idle")
        try:
            while True:
                m = await self.ws.receive()
                if m["type"] == "websocket.disconnect":
                    break
                await self.on_frame(m)
        except WebSocketDisconnect:
            pass
        finally:
            LIVE["sessions"] -= 1
            CONNECTED.get((self.tenant, self.user), set()).discard(self)
            for t in [*self.tasks, self.turn_task]:
                if t:
                    t.cancel()
            await self.flush()

    async def flush(self):
        if not self.history:
            return
        text, self.history = f"Conversation at {time.strftime('%Y-%m-%d %H:%M')}:\n" + "\n".join(self.history), []
        try:
            await self.v.engine.write(self.tenant, self.user, text, "episode", {"session": self.id})
        except Exception:
            log.exception("episode write failed")

    def touch(self):
        """Restart the idle timer that turns the conversation so far into an episode."""
        if self.idle:
            self.idle.cancel()

        async def later():
            await asyncio.sleep(EPISODE_IDLE_S)
            await self.flush()
        self.idle = self.spawn(later())

    async def on_frame(self, m: dict):
        if m.get("bytes") is not None:
            if self.mic_open:  # idle: the room, the TV, YouTube; never a turn
                self.audio.put_nowait(m["bytes"])
            return
        if not m.get("text"):
            return
        try:
            msg = json.loads(m["text"])
            t = msg.get("type")
        except (ValueError, AttributeError):
            log.warning("bad frame: %.80s", m["text"])
            return
        if t == "end_of_speech":
            if self.mic_open:
                self.eos_at = perf_counter()
                self.audio.put_nowait(None)
                self.arm_listen(EOS_IDLE_S)  # no words in that listen (silence, noise): idle soon
        elif t == "barge_in":  # she tapped while Maga was talking: stop and listen
            if self.turn_task and not self.turn_task.done():
                self.turn_task.cancel()
            await self.open_mic()
        elif t == "listen":  # she tapped the button, or the wake word fired
            await self.open_mic(lid=msg.get("id"))
        elif t == "task_screen":  # the son watches a family task: keep the latest frame for GET /v1/tasks/{id}/screen
            from . import tasks
            tasks.put_screen(self.tenant, self.user, str(msg.get("task", "")), msg.get("jpeg") or "")
        elif t == "screen" and msg.get("id") not in self.pending:  # pushed on every window change during auto mode
            self.last_screen = {k: v for k, v in msg.items() if k not in ("type", "id")}
            if callable(f := getattr(self.v.brain, "on_screen", None)):
                try:
                    f(self.id, self.last_screen)
                except Exception:
                    log.exception("brain.on_screen failed")
        elif t in ("tool_result", "screen", "image"):
            _, fut = self.pending.get(msg.get("id"), (None, None))
            if fut and not fut.done():
                if t == "tool_result":
                    fut.set_result(ToolResult(msg["id"], bool(msg.get("ok")), msg.get("data") or {}))
                else:
                    fut.set_result(ToolResult(msg["id"], True, {k: v for k, v in msg.items() if k not in ("type", "id")}))
        elif t == "ui_event":  # app-side pointer events: settle a pending highlight early
            ev = msg.get("event")
            if ev in ("tapped", "tapped_other", "target_gone"):
                for cid, (name, fut) in list(self.pending.items()):
                    if name == "highlight" and not fut.done():
                        fut.set_result(ToolResult(cid, ev == "tapped", {"tapped": ev == "tapped", "event": ev}))
        elif t == "notification":
            self.spawn(self.on_notification(msg))
        elif t == "text":  # a home button: her turn, typed for her
            self.spawn(self.text_turn(msg))
        elif t == "onboard":
            self.spawn(self.onboard(str(msg.get("step", ""))))
        elif t == "foreground":
            self.sit.front = {k: msg.get(k) for k in ("app", "label", "ts")}
        elif t == "media":
            self.sit.media = {k: msg.get(k) for k in ("app", "state", "title")}
        elif t == "start":
            self.start(msg)

    # --- listening ---------------------------------------------------------

    async def utterance(self):
        while (b := await self.audio.get()) is not None:
            if peak(b) >= LOUD:
                self.last_voice = perf_counter()
            yield b

    async def listen(self):
        # voice logs stt_first_partial / endpoint / stt_final itself; we pass it the session id and name hints
        # listen: voice asks which listen it's hearing (id, and whether it's a Maga-asked window) - voice 4e66a82
        kw = accepted(self.v.stt.stream, session=self.id, keyterms=self.keyterms(),
                      listen=lambda: (self.listen_ids.get(self.listen_seq), self.window is not None))
        while True:
            partial = False
            try:
                async for tr in self.v.stt.stream(self.utterance(), self.lang, **kw):
                    if not tr.final:
                        if not partial:
                            partial = True
                            if hasattr(self.v.engine, "prefetch"):  # warm her namespace while she's still talking
                                self.v.engine.prefetch(self.tenant, self.user, tr.text)
                        await self.send(type="transcript", text=tr.text, final=False)
                        if self.mic_open and not self.window:
                            self.arm_listen(LISTEN_IDLE_S)  # she's talking: give the listen more time
                        continue
                    if not (tr.text or "").strip():
                        continue
                    self.heard_seq = self.listen_seq  # this listen became a turn: its idle comes at the turn's end
                    self.ttfa_from = min(t for t in (self.last_voice, self.eos_at, perf_counter()) if t)
                    self.eos_at = self.last_voice = None
                    partial = False
                    await self.on_final(tr)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("stt stream failed; restarting")
                await asyncio.sleep(2)

    async def on_final(self, tr):
        """Her words, final (from STT, or a home button as a text turn): caption, then answer, a card, or a new turn."""
        await self.send(type="transcript", text=tr.text, final=True)
        self.mic_open = False  # her turn is over; the mic reopens only on a tap or a question from Maga
        if self.window:
            self.window.cancel()
        if tr.lang in ("hi-IN", "en-IN"):  # DECISIONS #39: answer in the language she just used
            self.speak_lang = tr.lang
        took = TOOK.search(f"{tr.english or ''} {tr.text}".lower())
        card_up = any(n == "confirm" and not f.done() for n, f in self.pending.values())
        for rem in REMINDERS.get((self.tenant, self.user), []) if took and not card_up else []:
            rem.take("voice")  # 'मैंने दवाई ले ली' later on; with the card up, the card's answer takes it
        answered = self.answer_confirm(tr)
        if answered == "card":
            return  # answered at the card (yes/no, a fare question, a vehicle switch)
        if answered == "turn":  # a greeting or a new request at an open card: brain hears it there, then it's her next turn
            self.spawn(self.turn_after_card(tr))
            return
        if self.turn_task and not self.turn_task.done():
            self.turn_task.cancel()  # she spoke again: the new utterance wins
        self.turn_task, self.proactive = asyncio.create_task(self.turn(tr)), False

    async def turn_after_card(self, tr, grace_s: float = 3.0):
        """Let the turn that asked the question take the {confirmed:null, heard} result and wrap up (brain 877ccaa), then run
        her words as a new turn. A turn that doesn't finish within grace_s is cancelled."""
        old = self.turn_task
        if old and not old.done():
            await asyncio.wait({old}, timeout=grace_s)
            if not old.done():
                old.cancel()
                await asyncio.wait({old})
        self.turn_task, self.proactive = asyncio.create_task(self.turn(tr)), False

    async def text_turn(self, msg: dict):
        """A home button ('भजन लगा दो'): exactly a final transcript of her turn. English pivot via the cached translator."""
        text, lang = str(msg.get("text") or "").strip()[:500], msg.get("lang") or self.speak_lang
        if not text:
            return
        english = None
        if self.v.real.get("brain") and re.search(r"[\u0900-\u097F]", text):
            from . import family
            try:
                english = (await asyncio.wait_for(family.translate([text]), 3))[0]
            except Exception:
                english = None
            english = None if english == text else english
        self.ttfa_from = perf_counter()
        await self.on_final(Transcript(text=text, final=True, lang=lang, english=english))

    def start(self, m: dict):
        self.mode = m.get("mode", self.mode)
        self.lang = m.get("lang", self.lang)
        if self.lang != "auto":
            self.speak_lang = self.lang

    async def remind(self, text: str, question: str, **card) -> bool | None:
        """Proactive: say it, then ask on the card and out loud (6 s voice window). True/False if she answered.
        card: extra confirm fields (kind='reminder', medication, user). A newer proactive ask replaces an older card."""
        seq = self.listen_seq  # the listen this started under: its idle must not close a newer one
        if self.turn_task and not self.turn_task.done():
            if self.proactive:
                self.turn_task.cancel()  # its card closes (confirm_done); the retry mustn't wait out its 60 s
            await asyncio.wait({self.turn_task})  # never talk over her own turn

        async def go():
            self.proactive_start()
            if text:
                await self.say(text)
            r = await self.tool(ToolCall(f"rem-{uuid.uuid4().hex[:8]}", "confirm", {"question": question, **card}))
            self.confirm_via = r.data.get("via") or ("card" if r.ok else "")  # card | overlay | voice
            return r.data.get("confirmed") if r.ok else None
        self.turn_task = asyncio.create_task(go())
        self.proactive = True
        t = self.turn_task
        await asyncio.wait({t})
        if self.turn_task is t:
            self.proactive = False
            await self.go_idle(seq)
        return t.result() if t.done() and not t.cancelled() and not t.exception() else None

    def proactive_start(self):
        """Speech Maga starts on her own: in her profile language (one English sentence from her must not switch
        reminders to English), and its latency logged as 'proactive', never as a turn's ttfa."""
        self.ttfa_from, self.proactive_from = None, perf_counter()
        self.speak_lang = self.home_lang

    def drop_proactive(self):
        """Close a proactive card that's still waiting (the reminder ended another way)."""
        if self.proactive and self.turn_task and not self.turn_task.done():
            self.turn_task.cancel()

    async def act(self, ack: str, call: ToolCall | None):
        """After she said yes to a proactive offer: say the short ack, then do it."""
        seq = self.listen_seq  # the listen this started under: its idle must not close a newer one
        if self.turn_task and not self.turn_task.done():
            await asyncio.wait({self.turn_task})

        async def go():
            if ack:
                await self.say(ack)
            if call:
                await self.tool(call)
        self.turn_task = asyncio.create_task(go())
        await asyncio.wait({self.turn_task})
        await self.go_idle(seq)

    def line(self, table: dict) -> str:
        """A fixed line in her language, addressing her the way the family set (settings.address, e.g. 'माँ')."""
        return line(table, self.speak_lang).format(a=address(self.tenant, self.user, self.speak_lang))

    def refresh(self):
        """Re-read the per-parent settings that shape every turn (called at start and on every settings PATCH)."""
        self.voice = store.settings(self.tenant, self.user).get("maga_voice") or "son"

    async def family_task(self, stream):
        """A task the son asked for (brain.run_task): spoken and acted in her session like a turn, never over one."""
        seq = self.listen_seq  # the listen this started under: its idle must not close a newer one
        if self.turn_task and not self.turn_task.done():
            await asyncio.wait({self.turn_task})
        self.proactive_start()
        self.turn_task = asyncio.create_task(self.reply(stream))
        try:
            await self.turn_task
        finally:
            await self.go_idle(seq)

    async def announce(self, text: str):
        """One line from Maga outside a turn (a cancelled family task, ...): never over her, then idle."""
        seq = self.listen_seq  # the listen this started under: its idle must not close a newer one
        if self.turn_task and not self.turn_task.done():
            await asyncio.wait({self.turn_task})
        self.proactive_start()
        self.turn_task = asyncio.create_task(self.say(text))
        await asyncio.wait({self.turn_task})
        await self.go_idle(seq)

    def fixed(self, key: str, fallback: str) -> str:
        try:
            from brain import fixed_lines
            return fixed_lines(self.tenant, self.user, self.speak_lang, self.voice).get(key) or fallback
        except Exception:
            return fallback

    async def onboard(self, step: str):
        """Voice-guided onboarding: say the line for this permission step (brain.fixed_lines 'onboard_<step>')."""
        seq = self.listen_seq  # the listen this started under: its idle must not close a newer one
        self.proactive_start()
        try:
            from brain import fixed_lines
            key = ONBOARD_LINE.get(step, step)  # the app's step names -> brain's onboard_* lines
            text = fixed_lines(self.tenant, self.user, self.speak_lang, self.voice).get(f"onboard_{key}")
        except Exception:
            text = None
        if not text:
            log.warning("no onboarding line for step %r", step)
            return
        if self.turn_task and not self.turn_task.done():
            await asyncio.wait({self.turn_task})
        self.turn_task = asyncio.create_task(self.say(text))
        await asyncio.wait({self.turn_task})
        await self.go_idle(seq)

    async def dose(self, a: dict) -> dict:
        """remember{kind:'dose_event', taken, medication?}: an open reminder for it is taken (one write), else a dose row."""
        from . import proactive
        name, taken = str(a.get("medication") or ""), a.get("taken", True) is not False
        for rem in REMINDERS.get((self.tenant, self.user), []):
            if taken and (not name or name.lower() in rem.med["name"].lower() or rem.med["name"].lower() in name.lower()):
                rem.take("voice")
                return {"medication": rem.med["name"], "status": "taken", "slot": rem.slot, "reminder": True}
        med, slot_ = proactive.due_med(self.tenant, self.user, name)
        med = med or {"name": name or "medicine"}
        logged = await proactive.record_dose(self.v, self.tenant, self.user, med, slot_, "taken" if taken else "missed", "voice")
        return {"medication": med["name"], "status": "taken" if taken else "missed", "slot": slot_, "logged": logged}

    def log_expert_uses(self):
        """Experts the brain asked during her turns (brain.expert_answers) -> the activity log behind /v1/experts/{name}/uses."""
        if not callable(f := getattr(self.v.brain, "expert_answers", None)):
            return
        try:
            done = f(self.id)
        except Exception:
            return
        from . import family
        for e in done[self.experts_logged:]:
            family.log_expert_use(self.tenant, self.user, e.get("expert") or "", e.get("question", ""), "parent")
        self.experts_logged = len(done)

    def voice_task(self, call: ToolCall) -> ToolResult:
        from . import tasks
        a = call.args or {}
        if call.name == "task_begin":
            t = tasks.begin_voice(self.tenant, self.user, a.get("expert") or "ride", a.get("request") or "")
            return ToolResult(call.id, True, {"task_id": t["id"]})
        t = tasks.get(str(a.get("task_id") or ""))
        if not t or (t["tenant"], t["user"]) != (self.tenant, self.user):
            return ToolResult(call.id, False, {"error": "unknown task"})
        if call.name == "task_step":
            tasks.step(t["id"], str(a.get("text") or ""))
            return ToolResult(call.id, True)
        t = tasks.voice_state(self.tenant, self.user, t["id"], str(a.get("state") or "running"), a.get("reason"),
                              a.get("trip"), a.get("approval"))
        return ToolResult(call.id, True, {"state": t["state"]})

    def busy(self) -> bool:
        return bool(self.turn_task and not self.turn_task.done()) or bool(self.pending)

    def answer_confirm(self, tr) -> str | None:
        """A pending confirm answered out loud ("haan" / "nahi") instead of on the card. 'No' wins over 'yes'."""
        pending = [(cid, fut) for cid, (name, fut) in self.pending.items() if name == "confirm" and not fut.done()]
        said = f"{tr.english or ''} {tr.text}".lower()
        yes = False if NO.search(said) else True if YES.search(said) else None
        if not pending:
            return None
        at_card = bool(VEHICLE.search(said) or FARE.search(said))
        if at_card and not self.proactive:
            yes = None  # 'ऑटो नहीं, कैब' / 'कितना लगेगा?': for brain at the card, not a plain no
        if yes is None:
            if self.proactive:
                return None  # a reminder/nudge card: her other words are a new turn, as before
            for cid, fut in pending:  # brain 10fab07/877ccaa: the card gets her words, never a silent NO
                fut.set_result(ToolResult(cid, True, {"confirmed": None, "heard": tr.text, "english": tr.english or tr.text,
                                                      "via": "voice"}))
            return "card" if at_card else "turn"  # a greeting or a new request also runs as her next turn
        for cid, fut in pending:
            fut.set_result(ToolResult(cid, True, {"confirmed": yes, "via": "voice"}))
        return "card"

    def keyterms(self) -> list[str]:
        """The assistant's own name first, then people's names, aliases and medicines to bias STT ("Maga", "Ravi")."""
        name = assistant_name(self.tenant)  # the assistant is Maga whatever the tenant is called (e.g. the e2e tenant)
        terms = [name, f"Hey {name}", f"Hi {name}", *NAME_SCRIPT.get(name, [])]
        for p in store.rows("select name, aliases from people where tenant=? and user=?", self.tenant, self.user):
            terms += [p["name"], *p["aliases"]]
        for pl in store.rows("select data from profile where tenant=? and user=? and kind='place'", self.tenant, self.user):
            terms += [pl["data"].get("name", ""), *(pl["data"].get("aliases") or [])]  # her saved places: 'मंदिर', 'शरत सिटी'
        terms += [r["title"] for r in store.rows("select title from routines where tenant=? and user=?", self.tenant, self.user)]
        return list(dict.fromkeys(t for t in terms if t))[:50]

    async def ack_later(self):
        """An instant 'haan maa' (voice's cached clip) when the real reply is slow to start."""
        await asyncio.sleep(ACK_AFTER_S)
        if self.replied:
            return
        pcm = await self.v.tts.ack(self.speak_lang, **accepted(self.v.tts.ack, voice=self.voice))
        async with self.lock:  # whole clip under one lock so reply audio can't interleave
            if self.replied or not pcm:
                return
            mark(self.id, "ack", (perf_counter() - self.ttfa_from) * 1000 if self.ttfa_from else 0)
            await self.ws.send_text(json.dumps({"type": "audio_start"}))
            await self.ws.send_bytes(pcm)
            await self.ws.send_text(json.dumps({"type": "audio_end"}))
            self.played(pcm)

    # --- one turn ----------------------------------------------------------

    @agenteye.traced_guard
    async def check(self, text: str, source: str, **extra) -> Verdict:
        """extra: sender/app for notifications. Her known people always go along, if the guard takes them."""
        known = [{k: p[k] for k in ("name", "relation", "phone", "aliases")}
                 for p in store.rows("select * from people where tenant=? and user=?", self.tenant, self.user)]
        try:
            with timed(self.id, "guard", source=source):
                return await self.v.guard.check(self.tenant, self.user, text, source,
                                                **accepted(self.v.guard.check, known=known, **extra))
        except Exception:
            log.exception("guard failed; treating input as safe")
            return Verdict("safe", "guard error")

    @agenteye.traced_retrieve(CONTEXT_BUDGET)
    async def retrieve(self, query: str) -> ContextPack:
        try:
            with timed(self.id, "context_call"):  # engine logs "context" itself; this adds the thread hop
                return await self.v.engine.retrieve(self.tenant, self.user, query, CONTEXT_BUDGET)
        except Exception:
            log.exception("context retrieve failed")
            return ContextPack()

    @agenteye.traced_turn
    async def turn(self, tr):
        seq = self.listen_seq  # the listen this started under: its idle must not close a newer one
        turn = Turn(tenant=self.tenant, user=self.user, session=self.id, text=tr.english or tr.text,
                    native=tr.text, lang=self.speak_lang, ts=time.time(), speaker=self.voice)
        self.history.append(f"{self.user}: {turn.text}")
        store.log_activity(self.tenant, self.user, "turn", turn.text)
        self.alerted, self.replied, self.media, self.said = False, False, False, ""
        LIVE["warmed"] = time.time()  # a real turn warms everything too
        await self.state("thinking")
        if ACK_AFTER_S and hasattr(self.v.tts, "ack"):
            self.spawn(self.ack_later())
        verdict, pack = await asyncio.gather(self.check(turn.text, "user"), self.retrieve(turn.text))
        s = store.settings(self.tenant, self.user)  # parental controls ride along as one context item
        experts = s.get("experts_enabled") or []
        rule = (f"Family settings: auto mode may open only {', '.join(s.get('allowed_apps') or ['any app'])}; "
                f"spend limit {s.get('spend_limit', 0)} rupees; payments always need her confirmation; "
                f"enabled experts: {', '.join(experts) or 'none'}; mode: {s.get('mode') or self.mode}.")
        self.mode = s.get("mode") or self.mode  # the son's Settings toggle wins on her very next turn
        if callable(f := getattr(self.v.brain, "set_experts", None)):
            f(self.id, experts)  # brain routes only to the experts the son enabled for this parent
        sit = self.sit.items()  # where she is, what's playing, what we just said and did (before this utterance)
        pack = ContextPack([*sit, ContextItem(rule, "settings", "settings", 1.0), *pack.items],
                           pack.tokens + sum(len(i.text) for i in sit) // 4 + len(rule) // 4, pack.ms)
        if verdict.risk == "emergency":  # alert now, don't wait for the model to decide
            self.alerted = True
            w = store.who(self.tenant, self.user)
            await self.alert("critical", f"{w['name']} may need help: at {store.clock()} {w['she'].lower()} said "
                                         f"\"{store.short(turn.native or turn.text, 80)}\". Maga is with {w['him']} now; please call {w['him']}.")
        try:
            await self.reply(self.v.brain.respond(turn, pack, self.mode, verdict))
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("brain failed")
            agenteye.error()
            await self.say(self.line(SORRY))
        finally:
            self.replied = True  # turn over (or cancelled): a late ack would talk after her answer
            self.log_expert_uses()
            self.ttfa_from = None  # a turn with no audio must not leave its clock for the next proactive line
            self.sit.turns.append((turn.text, self.said))
        self.touch()
        if self.expects_reply(verdict) and not self.media:
            await self.open_mic(WINDOW_MS)
        else:
            await self.go_idle(seq)

    def expects_reply(self, verdict: Verdict) -> bool:
        """Did Maga just ask her something? The brain's flag if it has one, else: the emergency questions."""
        f = getattr(self.v.brain, "expects_reply", None)
        r = f(self.id) if callable(f) else None
        return bool(r) if r is not None else verdict.risk == "emergency"

    @staticmethod
    async def lines(*texts):
        for t in texts:
            yield t

    async def reply(self, stream, llm: bool = True):
        said, seg, t0, first = "", None, perf_counter(), True
        try:
            async for item in stream:
                if first and llm:
                    first = False
                    mark(self.id, "brain_first_item", (perf_counter() - t0) * 1000)  # brain logs llm_* itself
                if isinstance(item, ToolCall):
                    if seg:  # finish saying what came before the action, then act
                        await self.close(seg)
                        seg = None
                    res = await self.tool(item)
                    self.v.brain.tool_result(self.id, res)
                    continue
                if not item:
                    continue
                said += item
                self.replied = self.replied or llm  # the brain is talking: its audio is ~300 ms out, skip the ack
                await self.send(type="say", text=said)
                if seg is None:
                    q: asyncio.Queue[str | None] = asyncio.Queue()
                    seg = (q, asyncio.create_task(self.speak(q)))
                seg[0].put_nowait(item)
            if seg:
                await self.close(seg)
                seg = None
            if llm:
                mark(self.id, "brain_done", (perf_counter() - t0) * 1000)
        finally:
            if seg:
                seg[1].cancel()
            if said:
                self.history.append(f"Maga: {said}")
            if llm:
                self.said = said

    @staticmethod
    async def close(seg):
        seg[0].put_nowait(None)
        await seg[1]

    async def speak(self, q: asyncio.Queue):
        async def text():
            while (c := await q.get()) is not None:
                yield c

        started = False
        try:
            async for pcm in self.v.tts.stream(text(), self.speak_lang, self.voice, **accepted(self.v.tts.stream, session=self.id)):
                if not started:
                    started, self.replied = True, True
                    now = perf_counter()
                    if self.proactive_from:  # Maga spoke first: not a reply to her
                        mark(self.id, "proactive", (now - self.proactive_from) * 1000)
                        self.proactive_from = None
                    elif self.ttfa_from:  # voice logs tts_first_byte itself
                        mark(self.id, "ttfa", (now - self.ttfa_from) * 1000)
                        self.ttfa_from = None
                    await self.state("speaking")
                    await self.send(type="audio_start")
                await self.send_bytes(pcm)
        finally:
            if started:
                with suppress(Exception):
                    await self.send(type="audio_end")

    async def say(self, text: str):
        await self.reply(self.lines(text), llm=False)

    # --- tools -------------------------------------------------------------

    @agenteye.traced_tool
    async def tool(self, call: ToolCall) -> ToolResult:
        with timed(self.id, f"tool:{call.name}"):
            try:
                r = await self._tool(call)
            except Exception as e:
                log.exception("tool %s failed", call.name)
                r = ToolResult(call.id, False, {"error": repr(e)})
        if call.name not in QUIET_ACTIONS:
            line_, ref = did(call, r), ref_of(call, r, self.tenant, self.user)
            self.sit.actions.append({"line": line_, "tool": call.name, "args": call.args or {}, "ok": r.ok, "ref": ref,
                                     "ts": time.time()})
            self.history.append(f"Action: {line_}" + (" (ok)" if r.ok else "")  # into the episode, context's format
                                + (f" | ref {json.dumps(ref, ensure_ascii=False)}" if ref else ""))
            store.log_activity(self.tenant, self.user, "action", line_)
        return r

    async def _tool(self, call: ToolCall) -> ToolResult:
        a = call.args or {}
        allowed = store.settings(self.tenant, self.user).get("allowed_apps")
        if call.name == "open_app" and allowed and a.get("package") not in allowed:
            return ToolResult(call.id, False, {"error": "blocked by family settings", "allowed_apps": allowed})
        if call.name in DEVICE_TOOLS or call.name == "confirm":
            fut = asyncio.get_running_loop().create_future()
            self.pending[call.id] = (call.name, fut)
            try:
                if call.name == "confirm":  # ask out loud, then on screen; she may answer on the card or by voice
                    for cid, (name, old) in list(self.pending.items()):
                        if name == "confirm" and cid != call.id and not old.done():  # a newer question replaces it
                            old.set_result(ToolResult(cid, False, {"confirmed": False, "error": "replaced"}))
                    await self.say(a.get("question", ""))
                    await self.send(type="confirm", id=call.id, question=a.get("question", ""),
                                    **{k: a[k] for k in ("kind", "medication", "user") if a.get(k)})
                    await self.open_mic(WINDOW_MS)
                else:
                    self.media = self.media or call.name in MEDIA_TOOLS
                    await self.state("acting")
                    await self.send(type="tool", id=call.id, name=call.name, args=a)
                return await asyncio.wait_for(fut, TIMEOUT_S.get(call.name, DEFAULT_TIMEOUT_S))
            except TimeoutError:
                return ToolResult(call.id, False, {"error": "timeout"})
            finally:
                self.pending.pop(call.id, None)
                if call.name == "confirm":  # answered any way but a tap on its card: tell the app to close the card
                    r = fut.result() if fut.done() and not fut.cancelled() else None
                    if r is None or r.data.get("via") == "voice" or r.data.get("error") == "replaced":
                        self.spawn(self.send(type="confirm_done", id=call.id,
                                             confirmed=None if r and "heard" in r.data else bool(r and r.data.get("confirmed"))))
        if call.name == "alert_family":
            if self.alerted:
                return ToolResult(call.id, True, {"already_alerted": True})
            sev = a.get("severity") if a.get("severity") in ("info", "attention", "critical") else "attention"
            return ToolResult(call.id, True, {"alert_id": (await self.alert(sev, a.get("summary", "")))["id"]})
        if call.name in ("task_begin", "task_step", "task_state"):  # her voice ride as a task the son sees live
            return self.voice_task(call)
        if call.name == "remember" and a.get("kind") == "dose_event":  # she took (or missed) a medicine: the son's Today
            return ToolResult(call.id, True, await self.dose(a))
        if call.name == "remember":
            await self.v.engine.write(self.tenant, self.user, a.get("fact", ""), "fact", {"session": self.id})
            return ToolResult(call.id, True)
        if call.name == "recall":
            pack = await self.retrieve(a.get("query", ""))
            return ToolResult(call.id, True, {"context": pack.render()})
        return ToolResult(call.id, False, {"error": f"unknown tool {call.name}"})

    async def alert(self, severity: str, text: str) -> dict:
        a = store.add_alert(self.tenant, self.user, severity, text)
        if not a.get("deduped"):
            await self.send(type="alert", severity=severity, text=text)
        return a

    # --- guardian ------------------------------------------------------------

    async def on_notification(self, n: dict):
        seq = self.listen_seq  # the listen this started under: its idle must not close a newer one
        text = f"{n.get('title', '')}: {n.get('text', '')}".strip(": ")
        app = str(n.get("app", ""))
        if own_echo(n):
            log.info("ignored our own alert echoing back via %s", app)
            return
        if app not in CHECKED_APPS:  # media, system, launcher, YouTube...: not a scam channel
            return
        v = await self.check(text, "notification", sender=str(n.get("title", "")), app=app)
        w, appn, quote = store.who(self.tenant, self.user), store.app_name(app, n.get("app_label", "")), store.short(text, 60)
        if v.risk != "scam":  # keep its links: 'open the link Siddarth sent' must resolve (never a scam's)
            for url in re.findall(r"https?://[^\s<>\"']+", text):
                self.sit.links.append({"url": url, "sender": str(n.get("title", "")), "app": n.get("app_label") or app, "ts": time.time()})
                self.history.append(f"Link from {n.get('title', '')} via {n.get('app_label') or app}: {url}")
            if v.risk == "suspicious":  # silent: no speech, no Telegram, one low-priority row in the family list
                store.add_alert(self.tenant, self.user, "info", f"A message to {w['name']} on {appn} at {store.clock()} looked "
                                                                f"unusual (\"{quote}\"). Maga is keeping an eye on it.", notify=False)
            return
        a = await self.alert("critical", f"Maga stopped a scam message to {w['name']} on {appn} at {store.clock()} "
                                         f"(\"{quote}\"). {w['she']} {w['was']} told not to reply.")
        if a.get("deduped"):  # same message flagged moments ago: she has already been warned
            return
        now = time.time()
        if now - self.sit.warned.get(app, 0) < WARN_GAP_S:  # already warned her about this app just now
            return
        self.sit.warned[app] = now
        if self.turn_task and not self.turn_task.done():
            await asyncio.wait({self.turn_task})  # don't talk over her current answer
        self.history.append(f"Maga warned {self.user} about a scam message: {text}")
        store.log_activity(self.tenant, self.user, "scam", f"warned her about a scam message via {n.get('app_label') or app}")
        self.proactive_start()
        self.turn_task = asyncio.create_task(self.say(self.line(SCAM_WARNING)))
        await asyncio.wait({self.turn_task})
        self.touch()
        await self.go_idle(seq)
