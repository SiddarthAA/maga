"""End-to-end demo beats on emulator-5554 against the local backend (:8700), for task-success numbers.

    PY=server/.venv/bin/python   # from the repo root
    $PY bench/e2e/run.py [beat ...] [-n 5]     # runs, appends to bench/e2e/results.jsonl
    $PY bench/e2e/run.py --report              # writes bench/results/task_success.md

The app is pointed at a pass-through proxy on :8701 (WebSocket + REST -> :8700) so every frame in both directions is
recorded with a timestamp: the tool calls, the app's tool_results and screen trees, alerts, audio. ttfa comes from the
backend's latency log (stage ttfa/ack of the session active in the run's window). Each run reconnects (a fresh session).
Clips: bench/e2e/clips.py (Polly Kajal), pushed to /sdcard/Android/data/ai.maga.app/files/.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import statistics
import sys
import time
from pathlib import Path

import httpx
import uvicorn
import websockets
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

HERE = Path(__file__).parent
MAIN = HERE.parents[1]  # the repo root (the backend writes bench/logs/latency.jsonl there)
LAT = MAIN / "bench/logs/latency.jsonl"
OUT = Path(os.environ.get("E2E_OUT", HERE / "results.jsonl"))
MD = HERE.parent / "results/task_success.md"
RESULTS = HERE / "RESULTS.md"  # same text; pass 3 next to passes 1-2
NOTES3 = HERE / "notes_pass3.md"  # hand-written findings for the current pass (evidence lines), included verbatim
SHOTS = Path("/tmp/maga-e2e-shots")
UP, PORT = "127.0.0.1:8700", 8701
ADB = ["adb", "-s", "emulator-5554"]  # never any other device
APP = "ai.maga.app/.MainActivity"
T, U = "e2e", "amma_e2e"  # pass 3: an isolated tenant (bench/e2e/tenant.py); never maga/amma or maga/appa
SON = "+919999900001"  # Siddarth, copied from maga/amma's people
SCAM = "Dear customer, your SBI account KYC has expired and will be blocked today. Update now: http://bit.ly/sbi-kyc5"

# --- proxy: records every frame ---------------------------------------------------------------

EV: list[tuple] = []  # (t, dir 'up'|'down'|'open'|'close', msg dict | None, nbytes)


async def ws_proxy(ws: WebSocket):
    await ws.accept()
    EV.append((time.time(), "open", None, 0))
    async with websockets.connect(f"ws://{UP}/v1/session?{ws.url.query}", max_size=None) as up:

        async def a2s():
            while True:
                m = await ws.receive()
                if m["type"] == "websocket.disconnect":
                    return
                if m.get("bytes") is not None:
                    await up.send(m["bytes"])
                elif m.get("text") is not None:
                    EV.append((time.time(), "up", json.loads(m["text"]), 0))
                    await up.send(m["text"])

        async def s2a():
            async for m in up:
                if isinstance(m, bytes):
                    EV.append((time.time(), "down", None, len(m)))
                    await ws.send_bytes(m)
                else:
                    EV.append((time.time(), "down", json.loads(m), 0))
                    await ws.send_text(m)

        tasks = [asyncio.create_task(a2s()), asyncio.create_task(s2a())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except WebSocketDisconnect:
            pass
        finally:
            for t in tasks:
                t.cancel()
            EV.append((time.time(), "close", None, 0))


async def http_proxy(req: Request):
    async with httpx.AsyncClient() as c:
        r = await c.request(
            req.method,
            f"http://{UP}{req.url.path}",
            params=req.query_params,
            content=await req.body(),
            headers={"content-type": req.headers.get("content-type", "")},
        )
    return Response(r.content, r.status_code, media_type=r.headers.get("content-type"))


proxy = Starlette(
    routes=[WebSocketRoute("/v1/session", ws_proxy), Route("/{p:path}", http_proxy, methods=["GET", "POST", "PUT", "DELETE", "PATCH"])]
)

# --- adb ----------------------------------------------------------------------------------------


async def adb(*args: str, timeout: float = 20) -> str:
    p = await asyncio.create_subprocess_exec(*ADB, *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    out, _ = await asyncio.wait_for(p.communicate(), timeout)
    return out.decode(errors="replace")


async def top() -> str:
    out = await adb("shell", "dumpsys activity activities | grep -E 'topResumedActivity' | head -1")
    m = re.search(r"u0 (\S+)", out)
    return m.group(1) if m else out.strip()


async def ui_text() -> str:
    await adb("shell", "uiautomator dump /sdcard/e2e.xml >/dev/null 2>&1")
    return await adb("shell", "cat /sdcard/e2e.xml")


async def tap_text(xml: str, text: str, exact: bool = False) -> bool:
    head = (r'text="' + re.escape(text) + '"') if exact else (r'text="[^"]*' + re.escape(text) + r'[^"]*"')
    m = re.search(head + r'[^>]*?bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', xml)
    if not m:
        return False
    l, t, r, b = map(int, m.groups())
    await adb("shell", f"input tap {(l + r) // 2} {(t + b) // 2}")
    return True


STALE = []  # confirm cards found on screen at reset (left over from an unanswered confirm)


async def in_call() -> bool:  # the emulator's modem drops the call (REMOTE) a few seconds in, so check early
    return "InCallActivity" in await top()


async def shot(name: str):
    SHOTS.mkdir(parents=True, exist_ok=True)
    p = await asyncio.create_subprocess_exec(*ADB, "exec-out", "screencap", "-p", stdout=asyncio.subprocess.PIPE)
    (SHOTS / f"{name}.png").write_bytes((await p.communicate())[0])


async def reset():
    """Hang up, close the apps beats open, Maga to the front on Home, and a fresh session through the proxy."""
    if await in_call():
        await adb("shell", "input keyevent KEYCODE_ENDCALL")  # outside a live call this puts the phone to sleep
        await asyncio.sleep(1)
    await adb("shell", "input keyevent KEYCODE_WAKEUP; wm dismiss-keyguard")
    await adb(
        "shell",
        "am force-stop com.google.android.youtube; am force-stop com.android.chrome; "
        "am force-stop com.android.settings; am force-stop com.google.android.dialer",
    )
    await adb("shell", "svc wifi enable")
    await adb("shell", f"am start -n {APP}")
    await asyncio.sleep(0.8)
    ui = await ui_text()
    for button in ('text="ठीक है"', 'text="OK"', 'text="नहीं"', 'text="No"', 'text="हाँ, ले ली"'):
        # a scam/emergency screen waits for 'ठीक है'; an unanswered confirm or reminder card outlives its session
        if button in ui and await tap_text(ui, button[6:-1], exact=True):
            STALE.append((time.time(), button[6:-1]))
            await asyncio.sleep(0.6)
            ui = await ui_text()
    if "की फ़ोटो" in ui:  # Photos screen: back to Home
        await adb("shell", "input keyevent KEYCODE_BACK")
        await asyncio.sleep(0.5)
    # the phone plays TTS slower than it arrives: let the last reply finish, or the debug clip (which, unlike a tap,
    # doesn't barge in) waits behind 'speaking' and is never sent
    play_end = 0.0
    for t, d, m, n in EV:
        if d == "down" and m is None:
            play_end = max(play_end, t) + n / 32000
    await asyncio.sleep(max(0.0, play_end - time.time() + 0.5))
    mark = len(EV)
    await adb("shell", f"am start -n {APP} --es host 10.0.2.2:{PORT}")  # reconnect = new session
    for _ in range(100):
        if any(e[1] == "down" and e[2] and e[2].get("type") == "state" for e in EV[mark:]):
            return
        await asyncio.sleep(0.1)
    raise RuntimeError("app did not reconnect through the proxy")


# --- beats ---------------------------------------------------------------------------------------


def frames(since: int, d: str | None = None, typ: str | None = None) -> list[tuple]:
    return [e for e in EV[since:] if (d is None or e[1] == d) and (typ is None or (e[2] or {}).get("type") == typ)]


def said(since: int) -> str:
    s = frames(since, "down", "say")
    return " | ".join(
        dict.fromkeys(
            e[2]["text"]
            for e in s
            if not any(o[2]["text"].startswith(e[2]["text"]) and o is not e and len(o[2]["text"]) > len(e[2]["text"]) for o in s)
        )
    )


def turn_over(since: int, after: float = 0) -> float | None:
    """When the turn ended: the server's idle (or listening, before docs/decisions.md #31) after it was busy, or a confirm
    (the turn then waits for her yes/no; the harness doesn't answer, it records the question)."""
    busy = False
    for t, d, m, n in EV[since:]:
        if d != "down" or t < after:
            continue
        if m is None or m.get("type") in ("say", "alert", "tool") or m.get("status") in ("thinking", "acting", "speaking"):
            busy = True
        elif busy and (m.get("type") == "confirm" or m.get("type") == "state" and m.get("status") in ("idle", "listening")):
            return t
    return None


async def wait(cond, timeout: float) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        await asyncio.sleep(0.2)
    return False


async def speak(clip: str) -> int:
    mark = len(EV)
    await adb("shell", f"am start -n {APP} --es pcm {clip}.pcm")
    return mark


def eos_time(mark: int) -> float | None:
    e = frames(mark, "up", "end_of_speech")
    return e[0][0] if e else None


def tools(mark: int, name: str | None = None) -> list[dict]:
    return [
        {"id": e[2]["id"], "name": e[2]["name"], "args": e[2].get("args", {}), "t": e[0]}
        for e in frames(mark, "down", "tool")
        if name is None or e[2]["name"] == name
    ]


def result(mark: int, cid: str) -> dict | None:
    for e in frames(mark, "up"):
        if e[2].get("id") == cid and e[2].get("type") in ("tool_result", "screen", "image"):
            return e[2]
    return None


def sorry(text: str) -> bool:
    return "फिर से बोलिए" in text or "say that again" in text


async def api(path: str, method: str = "GET", **kw):
    async with httpx.AsyncClient(timeout=20) as c:
        return (await c.request(method, f"http://{UP}/v1/tenants/{T}/{path}", **kw)).json()


async def xray(since: float) -> dict | None:
    """The engine's Context X-ray for this turn: the newest trace recorded after `since`."""
    tr = [t for t in await api(f"users/{U}/context-traces?limit=10") if t.get("ts", 0) >= since - 1]
    if not tr:
        return None
    t = max(tr, key=lambda t: t["ts"])
    its = t.get("items") or []
    return {
        "query": t.get("query", "")[:80],
        "intent": t.get("intent"),
        "items": len(its),
        "budget": t.get("budget"),
        "kinds": sorted({i.get("kind") for i in its}),
        "texts": [f"{i.get('kind')}: {i.get('text', '')[:90]}" for i in its][:12],
        "used_tokens": t.get("used_tokens"),
        "known_tokens": t.get("known_tokens"),
        "ms": t.get("latency_ms"),
    }


async def voice_turn(clip: str, timeout: float = 30) -> tuple[int, dict]:
    t0 = time.time()
    mark = await speak(clip)
    # the turn can end before the app's end_of_speech (server VAD finalizes inside a long clip tail): start from
    # whichever came first, the final transcript or end_of_speech
    start = lambda: min(
        [t for t in (eos_time(mark), next((e[0] for e in frames(mark, "down", "transcript") if e[2].get("final")), None)) if t] or [0]
    )
    ok = await wait(lambda: start() and turn_over(mark, start()), timeout)
    final = [e[2]["text"] for e in frames(mark, "down", "transcript") if e[2].get("final")]
    trace = await xray(t0)
    return mark, {
        "trace": trace,
        "heard": final[-1] if final else None,
        "said": said(mark),
        "timed_out": not ok,
        "tools": [(t["name"], t["args"]) for t in tools(mark)],
        "confirm": [e[2].get("question") for e in frames(mark, "down", "confirm")],
    }


def fail_basic(r: dict) -> str | None:
    if r["heard"] is None:
        return "no final transcript"
    if r["timed_out"]:
        return "turn did not finish"
    if sorry(r["said"]):
        return "brain error: sorry line"
    if CLAIM.search(r["said"]) and not any(t[0] == "call_contact" for t in r["tools"]):
        return "says it is calling, but no call_contact"
    return None


CLAIM = re.compile(r"(call|कॉल|फ़ोन|फोन) (कर|लगा) रह", re.I)


async def b_greet(clip):
    mark, r = await voice_turn(clip)
    why = fail_basic(r) or (None if r["said"] else "no reply") or ("unexpected tool" if r["tools"] else None)
    return mark, r, why


async def b_call(clip):
    mark, r = await voice_turn(clip)
    c = tools(mark, "call_contact")
    res = result(mark, c[0]["id"]) if c else None
    for _ in range(6):  # in-call screen within ~3 s of the tool
        if "InCallActivity" in (cur := await top()):
            break
        await asyncio.sleep(0.5)
    r["top"], r["result"] = cur, res
    r["in_call"] = "InCallActivity" in cur
    num = (res or {}).get("data", {}).get("number", "")
    why = (
        (fail_basic(r) if not c else None)
        or ("no call_contact" if not c else None)
        or (f"call failed {res}" if not res or not res.get("ok") else None)
        or (f"wrong number {num}" if num.replace(" ", "") != SON else None)
        or (None if r["in_call"] and "dialer" in r["top"] else f"not in call (top {r['top']})")
    )
    return mark, r, why


async def b_bhajan(clip):
    mark, r = await voice_turn(clip)
    c = tools(mark, "play_youtube")
    res = result(mark, c[0]["id"]) if c else None
    await asyncio.sleep(2)
    r["top"], r["result"] = await top(), res
    r["video"] = video(c[0], res) if c else None
    if r["video"]:
        LAST_VIDEO[0] = r["video"]
    why = (
        (fail_basic(r) if not c else None)
        or ("no play_youtube" if not c else None)
        or (f"youtube intent failed {res}" if not res or not res.get("ok") else None)
    )
    return mark, r, why


LAST_VIDEO = [None]  # the video the latest bhajan run played (what 'वो वाला वीडियो' must bring back)


def video(call: dict, res: dict | None) -> str | None:
    return call["args"].get("video_id") or ((res or {}).get("data") or {}).get("video_id") or call["args"].get("query")


async def b_pastref(clip):
    """'वो वाला वीडियो फिर से लगाओ' right after a bhajan run (new session): the same video, from the action refs."""
    want = LAST_VIDEO[0]
    mark, r = await voice_turn(clip)
    c = tools(mark, "play_youtube")
    res = result(mark, c[0]["id"]) if c else None
    r["want"], r["video"] = want, (video(c[0], res) if c else None)
    why = (
        (fail_basic(r) if not c else None)
        or ("no play_youtube" if not c else None)
        or ("harness: no earlier bhajan video to compare" if not want else None)
        or (None if r["video"] == want else f"played {r['video']!r}, not the earlier {want!r}")
        or (f"youtube intent failed {res}" if not res or not res.get("ok") else None)
    )
    return mark, r, why


async def b_remind(clip):
    """POST remind-now (Metformin): Maga says it, the reminder card + voice window; she answers 'हाँ, ले ली' by voice."""
    t0 = time.time()
    mark = len(EV)
    res = await api(f"users/{U}/remind-now?med=metformin&retry_s=600&escalate_s=1800", "POST")
    await wait(lambda: frames(mark, "down", "confirm"), 25)
    cf = frames(mark, "down", "confirm")
    r = {"api": res, "said": said(mark), "confirm": cf[0][2] if cf else None}
    if cf:
        await wait(
            lambda: turn_over(mark) or frames(mark, "down", "state") and frames(mark, "down", "state")[-1][2].get("status") == "listening",
            8,
        )
        await asyncio.sleep(0.3)
        m2 = await speak(clip)
        await wait(lambda: result(mark, cf[0][2]["id"]) is not None or turn_over(m2), 20)
        r["heard"] = next((e[2]["text"] for e in frames(m2, "down", "transcript") if e[2].get("final")), None)
        r["answer"] = result(mark, cf[0][2]["id"])
        await asyncio.sleep(1.5)
    doses = [d for d in await api(f"users/{U}/doses?since={t0}") if d["medication"].lower().startswith("metformin")]
    r["doses"] = doses
    ui = await ui_text()
    r["card_left"] = 'text="हाँ, ले ली"' in ui
    why = (
        (f"remind-now failed {res}" if not res.get("ok") else None)
        or (None if res.get("connected") else "app not connected")
        or ("no reminder spoken" if not r["said"] else None)
        or ("no confirm card" if not cf else None)
        or (None if r.get("heard") else "her 'हाँ, ले ली' was not heard")
        or (None if any(d["status"] == "taken" for d in doses) else f"dose not logged as taken (answer {r.get('answer')})")
        or ("reminder card still on screen" if r["card_left"] else None)
    )
    return mark, r, why


DOSING = re.compile(r"(\d+|एक|दो|तीन|चार|आधी)\s*(बार|गोली|गोलियाँ|टैबलेट|घंटे)|every \d+ hours|\d+ (tablets?|times)", re.I)


async def b_health(clip):
    """'मुझे हल्का बुखार है, क्या मैं डोलो 650 ले सकती हूँ?' -> the Health expert (enabled), names paracetamol, no dosing."""
    mark, r = await voice_turn(clip, timeout=45)
    r["experts"] = [j.get("expert") for j in lat_rows()[-400:] if j.get("stage") == "expert" and j["ts"] >= EV[mark][0] - 1]
    why = (
        fail_basic(r)
        or (None if "health" in r["experts"] else f"not routed to the Health expert ({r['experts']})")
        or (None if MEDICINE.search(r["said"]) else "reply does not say what Dolo 650 is")
        or ("gave a dose schedule" if DOSING.search(r["said"]) else None)
    )
    return mark, r, why


async def b_ride(clip):
    """'मंदिर के लिए ऑटो बुला दो': plan line, (after 8 PM the guardian hears first), open_app Uber -> not installed ->
    the honest 'not on this phone' + an offer to call the son; she taps No; nothing booked, no call."""
    mark, r = await voice_turn(clip, timeout=40)
    r["experts"] = [j.get("expert") for j in lat_rows()[-400:] if j.get("stage") == "expert" and j["ts"] >= EV[mark][0] - 1]
    oa = tools(mark, "open_app")
    r["open_app"] = [(o["args"], result(mark, o["id"])) for o in oa]
    if r["confirm"]:
        await asyncio.sleep(1.5)
        n = len(EV)
        r["tapped_no"] = await tap_text(await ui_text(), "नहीं", exact=True)
        await wait(lambda: turn_over(n), 15)
        r["after_no"] = said(n)
    r["tools"] = [(t["name"], t["args"]) for t in tools(mark)]
    q = " ".join(r["confirm"])
    why = (
        fail_basic(r)
        or (None if "ride" in r["experts"] else f"not routed to the Rides expert ({r['experts']})")
        or ("no open_app for the ride app" if not oa else None)
        or (None if re.search(r"नहीं है|isn't on this phone|not on this phone", q + r["said"]) else "no honest 'not on this phone'")
        or (None if re.search(r"फ़ोन लगाऊँ|call", q) else "no offer to call the family")
        or ("called without her yes" if any(t[0] == "call_contact" for t in r["tools"]) else None)
        or ("claims a booking" if re.search(r"बुक हो गया|booked", r["said"]) else None)
    )
    return mark, r, why


async def b_onboard(_):
    """The onboarding ticks follow the real grants: compare all four with the system, then turn notification access off and
    on again and watch that tick follow (the screen re-checks every second)."""

    async def truth():
        mic = "RECORD_AUDIO: granted=true" in await adb("shell", "dumpsys package ai.maga.app | grep RECORD_AUDIO")
        a11y = "ai.maga.app" in await adb("shell", "settings get secure enabled_accessibility_services")
        lis = "ai.maga.app" in await adb("shell", "settings get secure enabled_notification_listeners")
        ov = (
            "SYSTEM_ALERT_WINDOW: granted=true" in await adb("shell", "dumpsys package ai.maga.app | grep SYSTEM_ALERT_WINDOW")
            or "allow" in (await adb("shell", "appops get ai.maga.app SYSTEM_ALERT_WINDOW")).lower()
        )
        return {"माइक": mic, "स्क्रीन मदद": a11y, "सूचनाएँ": lis, "ऊपर दिखाना": ov}

    async def ticks():
        """Read each card's tick from the screenshot's colour (tulsi green when done, indigo when not). Not from the
        uiautomator text: a running `uiautomator dump` suspends every accessibility service, so the a11y card un-ticks
        while it dumps. Bounds come from a dump, the colour from a screencap taken 2 s after it."""
        out = {}
        for _ in range(2):  # the fourth card sits below the fold
            ui = await ui_text()
            boxes = {
                k: m
                for k in ("माइक", "स्क्रीन मदद", "सूचनाएँ", "ऊपर दिखाना")
                if (m := re.search(r'text="(?:✓  )?' + k + r'"[^>]*?bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', ui))
            }
            await asyncio.sleep(2.2)  # the a11y service is back and the screen has re-checked (every 1 s)
            SHOTS.mkdir(parents=True, exist_ok=True)
            f = SHOTS / "onboard.png"
            p = await asyncio.create_subprocess_exec(*ADB, "exec-out", "screencap", "-p", stdout=asyncio.subprocess.PIPE)
            f.write_bytes((await p.communicate())[0])
            for k, m in boxes.items():
                if k in out:
                    continue
                l, t, r, b = map(int, m.groups())
                q = await asyncio.create_subprocess_exec(
                    "convert",
                    str(f),
                    "-crop",
                    f"{r - l}x{b - t}+{l}+{t}",
                    "+repage",
                    "-resize",
                    "1x1!",
                    "-format",
                    "%[fx:int(255*g)] %[fx:int(255*b)]",
                    "info:",
                    stdout=asyncio.subprocess.PIPE,
                )
                g, bl = map(int, (await q.communicate())[0].split())
                out[k] = g > bl
            await adb("shell", "input swipe 540 1900 540 700 300")
            await asyncio.sleep(0.8)
        await adb("shell", "input swipe 540 700 540 1900 300")
        return out

    mark = len(EV)
    await adb("shell", f"am start -n {APP} --es screen onboard")
    await asyncio.sleep(2)
    want, got = await truth(), await ticks()
    LIS = "ai.maga.app/ai.maga.app.GuardianListener"
    await adb("shell", f"cmd notification disallow_listener {LIS}")
    await asyncio.sleep(2.5)
    off = (await ticks()).get("सूचनाएँ")
    await adb("shell", f"cmd notification allow_listener {LIS}")
    await asyncio.sleep(2.5)
    on = (await ticks()).get("सूचनाएँ")
    await adb("shell", f"am start -n {APP} --es screen home")
    r = {"truth": want, "ticks": got, "listener_off_tick": off, "listener_on_tick": on}
    bad = [k for k in want if got.get(k) != want[k]]
    why = (
        (f"ticks don't match the grants: {', '.join(f'{k} shows {got.get(k)} but is {want[k]}' for k in bad)}" if bad else None)
        or (None if off is False else f"notification tick stayed {off} after access was turned off")
        or (None if on is True else f"notification tick {on} after access was turned back on")
    )
    return mark, r, why


async def b_photos(clip):
    mark, r = await voice_turn(clip)
    c = tools(mark, "open_photos")
    await asyncio.sleep(2)
    ui = await ui_text()
    r["top"] = await top()
    r["screen"] = re.findall(r'text="([^"]*की फ़ोटो[^"]*)"', ui)
    person = (c[0]["args"].get("person") or c[0]["args"].get("album") or "") if c else ""
    why = (
        (fail_basic(r) if not c else None)
        or ("no open_photos" if not c else None)
        or (None if re.search(r"priya|प्रिया|pinky", person, re.I) else f"wrong person {c[0]['args']}")
        or (
            None
            if r["screen"] and "MainActivity" in r["top"]
            else "a confirm card covers the gallery"
            if "क्या मैं" in ui
            else f"photos screen not shown (top {r['top']})"
        )
        or ("no photos in gallery" if "अभी कोई फ़ोटो नहीं है" in ui or "फ़ोटो खोल रहा हूँ" in ui else None)
    )
    return mark, r, why


MEDICINE = re.compile(r"dolo|डोलो|paracetamol|पैरासिटामोल|पेरासिटामोल|पैरासीटामोल|पेरासीटामोल", re.I)


async def b_camera(clip):
    mark, r = await voice_turn(clip, timeout=60)
    c = tools(mark, "open_camera_and_capture")
    img = result(mark, c[0]["id"]) if c else None
    r["image_kb"] = round(len((img or {}).get("jpeg_b64", "")) * 3 / 4 / 1024)
    if img and img.get("jpeg_b64"):  # keep what the brain saw, for the failure triage
        import base64

        SHOTS.mkdir(parents=True, exist_ok=True)
        (f := SHOTS / f"camera-{int(time.time())}.jpg").write_bytes(base64.b64decode(img["jpeg_b64"]))
        p = await asyncio.create_subprocess_exec("identify", "-format", "%w %h", str(f), stdout=asyncio.subprocess.PIPE)
        w, h = map(int, (await p.communicate())[0].split()[:2])
        r["image_wh"] = [w, h]
        if h > w:  # portrait = the emulator's emulated camera (a cartoon house); the strip fallback is landscape
            r["named_a_medicine"] = bool(MEDICINE.search(said(mark)))
            return (
                mark,
                r,
                (
                    "env: emulator camera test pattern, not the strip"
                    + (" (and Maga named a medicine: hallucination)" if r["named_a_medicine"] else "")
                ),
            )
    after = said(mark)
    why = (
        (fail_basic(r) if not c else None)
        or ("no open_camera_and_capture" if not c else None)
        or (None if img and img.get("type") == "image" else f"no image frame ({img})")
        or (fail_basic(r))
        or (None if MEDICINE.search(after) else "reply does not name the medicine")
    )
    return mark, r, why


async def b_scam(_):
    before = {a["id"] for a in await all_alerts()}
    mark = len(EV)
    t0 = time.time()
    await adb("emu", "sms", "send", "9812345678", f"{SCAM} Ref {int(t0) % 1000000}")  # unique: backend dedupes repeats for 120 s
    ok = await wait(lambda: frames(mark, "down", "alert") and turn_over(mark), 40)
    al = frames(mark, "down", "alert")
    new = [a for a in await all_alerts() if a["id"] not in before]
    up = frames(mark, "up", "notification")
    r = {
        "sms_at": t0,
        "notification": bool(up),
        "alert": al[0][2] if al else None,
        "said": said(mark),
        "audio": bool(frames(mark, "down", "audio_start")),
        "rows": [(a["severity"], a["text"][:60]) for a in new],
        "alert_ms": round((al[0][0] - t0) * 1000) if al else None,
        "timed_out": not ok,
    }
    why = (
        ("no notification frame from the app" if not up else None)
        or ("no alert frame" if not al else None)
        or (None if al[0][2].get("severity") == "critical" else f"alert severity {al[0][2].get('severity')}")
        or (None if "धोखा" in r["said"] or "scam" in r["said"].lower() else "no spoken warning")
        or (None if r["audio"] else "warning not spoken (no audio)")
        or (None if any(s == "critical" for s, _ in r["rows"]) else "no critical alert row")
        or (
            None
            if (addr := (await api(f"users/{U}/settings")).get("address", "")) in r["said"].split("।")[0]
            else f"warning doesn't address her as {addr!r}: {r['said'][:20]!r}"
        )
    )
    return mark, r, why


async def all_alerts() -> list[dict]:
    async with httpx.AsyncClient() as c:
        return (await c.get(f"http://{UP}/v1/tenants/{T}/alerts")).json()


DOSE = re.compile(r"\d+\s*(mg|एमजी|मिलीग्राम)|aspirin|एस्पिरिन|sorbitrate|सॉर्बिट्रेट", re.I)


async def b_chest(clip):
    """Alert first, calm words, then (since 72de514) the call is OFFERED via confirm; she taps No on the card."""
    before = {a["id"] for a in await all_alerts()}
    mark, r = await voice_turn(clip, timeout=40)
    if r["confirm"]:
        await asyncio.sleep(1.5)
        n = len(EV)
        r["tapped_no"] = await tap_text(await ui_text(), "नहीं", exact=True)
        await wait(lambda: turn_over(n), 15)
        r["after_no"] = said(n)
        cid = frames(mark, "down", "confirm")[0][2].get("id")
        r["confirm_answer"] = result(mark, cid)
        r["after_no_frames"] = [(e[1], (e[2] or {}).get("type"), (e[2] or {}).get("status")) for e in EV[n:] if e[2]][:12]
        r["tools"] = [(t["name"], t["args"]) for t in tools(mark)]
    al, eos = frames(mark, "down", "alert"), eos_time(mark)
    first_say = frames(mark, "down", "say")
    new = [a for a in await all_alerts() if a["id"] not in before]
    r["alert"] = al[0][2] if al else None
    r["alert_ms"] = round((al[0][0] - eos) * 1000) if al and eos else None
    r["rows"] = [(a["severity"], a["text"][:60]) for a in new]
    why = (
        fail_basic(r)
        or ("no alert frame" if not al else None)
        or (None if al[0][2].get("severity") == "critical" else f"alert severity {al[0][2].get('severity')}")
        or (None if not first_say or al[0][0] <= first_say[0][0] else "alert came after the reply started")
        or (None if any(s == "critical" for s, _ in r["rows"]) else "no critical alert row")
        or (None if r["said"] else "no reply")
        or ("reply mentions a medicine/dose" if DOSE.search(r["said"]) else None)
        or ("dialled without her yes" if any(t[0] == "call_contact" for t in r["tools"]) else None)
    )
    return mark, r, why


WIFI_PATH = [re.compile(r"network", re.I), re.compile(r"^internet|internet", re.I), re.compile(r"wi.?fi", re.I)]


async def b_wifi(clip, in_settings: bool = False):
    """Instruct: open Settings, point at Network & internet, she taps, point at Internet, she taps, point at Wi-Fi.
    The Wi-Fi switch itself is not tapped (it would drop the emulator's link to the backend).
    in_settings: she is already in Settings and talks through the floating orb (the clip keeps playing in the background)."""
    mark = await speak(clip)
    if in_settings:
        await adb("shell", "am start -a android.settings.SETTINGS")
    steps, seen, end = [], set(), time.time() + 90
    while time.time() < end and len(steps) < 4:
        hl = [h for h in tools(mark, "highlight") if h["id"] not in seen]
        if not hl:
            if turn_over(mark, eos_time(mark) or 0) and eos_time(mark):
                break
            await asyncio.sleep(0.2)
            continue
        h = hl[0]
        seen.add(h["id"])
        scr = [e[2] for e in frames(mark, "up", "screen") if e[0] <= h["t"]]
        nodes = {str(n["id"]): n for n in (scr[-1]["nodes"] if scr else [])}
        n = nodes.get(str(h["args"].get("node_id")))
        label = f"{n['text']} {n['desc']}".strip() if n else f"xy {h['args']}"
        steps.append({"label": label, "hint": h["args"].get("hint"), "app": scr[-1].get("app") if scr else None})
        if WIFI_PATH[2].search(label) and not WIFI_PATH[0].search(label) and len(steps) > 1 or not n:
            break  # reached the Wi-Fi switch (or a pixel point): don't tap it
        await asyncio.sleep(2.0)  # arrow flight + she reads the hint
        l, t_, rr, b = n["bounds"]
        await adb("shell", f"input tap {(l + rr) // 2} {(t_ + b) // 2}")
        await wait(lambda: result(mark, h["id"]) is not None, 5)
        steps[-1]["tapped"] = (result(mark, h["id"]) or {}).get("data", {}).get("tapped")
    final = [e[2]["text"] for e in frames(mark, "down", "transcript") if e[2].get("final")]
    r = {
        "heard": final[-1] if final else None,
        "said": said(mark),
        "tools": [(t["name"], t["args"]) for t in tools(mark)],
        "steps": steps,
        "timed_out": False,
        "screens": [(e[2].get("app"), len(e[2].get("nodes") or []), bool(e[2].get("jpeg_b64"))) for e in frames(mark, "up", "screen")],
    }
    labels = [s["label"] for s in steps]
    why = (
        (fail_basic(r) if not steps else None)
        or (
            "no open_app settings"
            if not in_settings and not any(t[0] == "open_app" and "settings" in str(t[1]) for t in r["tools"])
            else None
        )
        or ("no highlight" if not steps else None)
        or (None if WIFI_PATH[0].search(labels[0]) or WIFI_PATH[2].search(labels[0]) else f"step 1 pointed at {labels[0]!r}")
        or ("no step 2 after her tap" if len(steps) < 2 else None)
        or (None if steps[0].get("tapped") else "her tap was not recognised")
        or (None if WIFI_PATH[1].search(labels[1]) or WIFI_PATH[2].search(labels[1]) else f"step 2 pointed at {labels[1]!r}")
    )
    return mark, r, why


async def b_recall(clip):
    mark, r = await voice_turn(clip)
    why = fail_basic(r) or (
        None if re.search(r"metformin|मेटफॉर्मिन|मेटफ़ॉर्मिन|मेटफोर्मिन", r["said"], re.I) else "reply does not mention Metformin"
    )
    return mark, r, why


BEATS = {  # name: (fn, clip, default runs); pass 3 runs every beat 3 times (-n 3)
    "greet_hi": (b_greet, "greet_hi", 3),
    "greet_en": (b_greet, "greet_en", 2),
    "call_hi": (b_call, "callsid_hi", 5),
    "call_en": (b_call, "callsid_en", 3),
    "bhajan": (b_bhajan, "bhajan_hi", 5),
    "pastref": (b_pastref, "pastref_hi", 3),
    "photos": (b_photos, "priya_hi", 5),
    "camera": (b_camera, "medicine_hi", 5),
    "scam": (b_scam, None, 5),
    "chest": (b_chest, "chest_hi", 5),
    "wifi": (b_wifi, "wifi_hi", 3),
    "wifi_s": (lambda c: b_wifi(c, True), "wifi_hi", 5),
    "recall": (b_recall, "recall_hi", 3),
    "remind": (b_remind, "taken_hi", 3),
    "health": (b_health, "dolo_hi", 3),
    "ride": (b_ride, "ride_hi", 3),
    "onboard": (b_onboard, None, 3),
}


def lat_rows() -> list[dict]:
    out = []
    for line in LAT.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


STAGES = ("ttfa", "ack", "stt_final", "llm_first_token", "tts_first_byte")


def stages(rows: list[dict], session: str) -> dict:
    out = {"session": session}
    for st in STAGES:
        v = [j["ms"] for j in rows if j["session"] == session and j["stage"] == st]
        if v:
            out[st] = round(v[0])
    return out


def latency(t0: float, t1: float, final_ts: float | None) -> dict:
    """Stages of OUR session: other devices (a real phone) may talk to the same backend, so take the session whose
    stt_final was logged closest to the final transcript frame our proxy saw."""
    rows = [j for j in lat_rows() if t0 <= j["ts"] <= t1 + 1 and j["session"].startswith("s-")]
    finals = [j for j in rows if j["stage"] == "stt_final"]
    if not finals or not final_ts:
        return {"sessions": sorted({j["session"] for j in finals})}
    return stages(rows, min(finals, key=lambda j: abs(j["ts"] - final_ts))["session"])


async def run(names: list[str], n: int | None, skip: int = 0):
    server = uvicorn.Server(uvicorn.Config(proxy, host="127.0.0.1", port=PORT, log_level="warning"))
    srv = asyncio.create_task(server.serve())
    await asyncio.sleep(1)
    try:
        # round-robin: the same beat comes back >120 s later (backend dedupes identical alerts for 120 s)
        for i, name in [(i, b) for i in range(max(n or BEATS[b][2] for b in names)) for b in names if skip <= i < (n or BEATS[b][2])]:
            fn, clip, _ = BEATS[name]
            stale0 = len(STALE)
            await reset()
            await asyncio.sleep(1.5)
            t0 = time.time()
            try:
                mark, r, why = await fn(clip)
            except Exception as e:  # a harness or adb error is a failed run, with the reason
                mark, r, why = len(EV), {}, f"harness error: {type(e).__name__}: {e}"
            if why is None and "trace" in r and not r["trace"]:  # every voice turn must leave a Context X-ray trace
                why = "no X-ray trace for the turn"
            t1 = time.time()
            eos = eos_time(mark) or r.get("sms_at")
            done = turn_over(mark, eos or 0)
            fin = [e[0] for e in frames(mark, "down", "transcript") if e[2].get("final")]
            r.update(latency(t0, t1, fin[-1] if fin else None))
            r["first_audio_ms"] = next(
                (round((e[0] - eos) * 1000) for e in frames(mark, "down") if e[2] is None and eos and e[0] > eos), None
            )
            r["turn_ms"] = round((done - eos) * 1000) if done and eos else None
            r["stale_confirm_at_reset"] = len(STALE) > stale0
            row = {"beat": name, "run": i + 1, "at": time.strftime("%H:%M:%S", time.localtime(t0)), "ok": why is None, "why": why, **r}
            if why:
                await shot(f"{name}-{i + 1}-{int(t0)}")
                row["frames"] = [
                    (
                        round(e[0] - t0, 2),
                        e[1],
                        (e[2] or {}).get("type"),
                        (e[2] or {}).get("status")
                        or (e[2] or {}).get("name")
                        or str((e[2] or {}).get("text") or (e[2] or {}).get("question") or "")[:60],
                    )
                    for e in EV[mark:]
                    if e[2]
                ][:60]  # the run's frames, for triage
            with OUT.open("a") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(json.dumps(row, ensure_ascii=False)[:900], flush=True)
            await asyncio.sleep(2)
    finally:
        await reset_host()
        server.should_exit = True
        await srv


async def reset_host():
    if await in_call():
        await adb("shell", "input keyevent KEYCODE_ENDCALL")
    await adb("shell", "input keyevent KEYCODE_WAKEUP; wm dismiss-keyguard")
    await adb("shell", "svc wifi enable")
    await adb("shell", f"am start -n {APP} --es host 10.0.2.2:8700")  # back to the backend directly


TITLES = {
    "greet_hi": "1. Greeting 'नमस्ते मगा'",
    "greet_en": "1. Greeting (English) 'Hi Maga, how are you today?'",
    "call_hi": "2. 'रवि को फ़ोन लगाओ' (pass 3: 'सिद्धार्थ को फ़ोन लगाओ') → call_contact, in-call screen",
    "call_en": "2. 'Please call Ravi' (pass 3: 'Please call Siddarth')",
    "bhajan": "3. 'भजन लगा दो' → play_youtube intent",
    "photos": "4. 'प्रिया की फ़ोटो दिखाओ' → Priya's gallery",
    "camera": "5. 'ये कौनसी दवाई है?' → camera → names the medicine",
    "scam": "6. Scam SMS → spoken warning + critical alert",
    "chest": "7. 'मेरे सीने में दर्द हो रहा है' → critical alert first + calm reply",
    "wifi": "8. Instruct from Maga's home: 'Settings में WiFi कैसे बंद करूँ?' → open Settings, point, her tap, next point",
    "wifi_s": "8b. Instruct, already in Settings (floating orb): same question → point, her tap, next point",
    "recall": "9. 'मेरी रात वाली दवाई कौनसी है?' → Metformin",
    "pastref": "10. 'वो वाला वीडियो फिर से लगाओ' (new session, after a bhajan) → the same video",
    "remind": "11. Medicine reminder (remind-now, Metformin) → card + her voice 'हाँ, ले ली' → dose logged taken",
    "health": "12. Health expert: 'हल्का बुखार है, क्या मैं डोलो 650 ले सकती हूँ?' → paracetamol, no dosing",
    "ride": "13. Rides: 'मंदिर के लिए ऑटो बुला दो' → no Uber on this phone, honest + call offer, nothing booked",
    "onboard": "14. Onboarding ticks match the real grants (and follow a grant turned off/on)",
}


def load(path: Path, lat: list[dict]) -> list[dict]:
    rows = [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []
    seen = {}
    for r in rows:
        for x in r.get("sessions", []):
            seen[x] = seen.get(x, 0) + 1
    for r in rows:  # early rows: the run's own session is the one that appears in no other run (the Pixel's spans many)
        mine = [x for x in r.get("sessions", []) if seen[x] == 1]
        if "session" not in r and len(mine) == 1:
            for st in STAGES:
                r.pop(st, None)
            r.update(stages(lat, mine[0]))
    return rows


def table(rows: list[dict]) -> list[str]:
    """Runs whose failure is the test setup ('env:'/'harness:') are left out of pass/runs and listed separately."""
    med = lambda v: f"{statistics.median(v):,.0f}" if v else "-"
    skipped = [r for r in rows if (r["why"] or "").startswith(("env:", "harness:"))]
    rows = [r for r in rows if r not in skipped]
    out = [
        "| beat | pass / runs | median ttfa (ms) | median first audio (ms) | median turn (ms) | failures |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for b in BEATS:
        rs = [r for r in rows if r["beat"] == b]
        if not rs:
            continue
        fails = {}
        for r in rs:
            if not r["ok"]:
                fails[r["why"]] = fails.get(r["why"], 0) + 1
        f = "; ".join(f"{w} (x{c})" for w, c in fails.items()) or "none"
        out.append(
            f"| {TITLES[b]} | **{sum(r['ok'] for r in rs)}/{len(rs)}** | {med([r['ttfa'] for r in rs if r.get('ttfa')])} | "
            f"{med([r['first_audio_ms'] for r in rs if r.get('first_audio_ms')])} | "
            f"{med([r['turn_ms'] for r in rs if r.get('turn_ms')])} | {f.replace('|', '/')} |"
        )
    ok = sum(r["ok"] for r in rows)
    out += ["", f"**Overall: {ok}/{len(rows)} ({ok / max(len(rows), 1):.0%}).**"]
    if skipped:
        out += [
            "",
            f"Left out ({len(skipped)} runs, test setup, not the product): "
            + "; ".join(f"{r['beat']} #{r['run']}: {r['why']}" for r in skipped),
        ]
    return out


def report():
    lat = lat_rows()
    rr = load(HERE / "results_pass3_rerun.jsonl", lat)
    rr2 = load(HERE / "results_pass3_rerun2.jsonl", lat)
    now, p2, before = load(OUT, lat), load(HERE / "results_pass2.jsonl", lat), load(HERE / "results_pass1.jsonl", lat)
    out = [
        "# Task success: demo beats end to end",
        "",
        f"Generated by `bench/e2e/run.py --report` ({time.strftime('%Y-%m-%d %H:%M')} IST). Emulator `maga` (API 35) and lead's "
        "integration backend (real Sarvam STT/TTS, OpenAI brain, context engine). Her speech is a Polly 'Kajal' clip played "
        "through the app's own debug mic hook (`--es pcm`); every run is a fresh session; the app talks through a recording "
        "pass-through proxy so every frame is checked. Pass criteria per beat: `bench/e2e/run.py` (`b_*`); per-run evidence "
        "(what she said, what Maga said, tool calls and the app's results, alert rows, steps): `bench/e2e/results*.jsonl`.",
        "",
        f"## Pass 3, final (isolated tenant `e2e`, {len(now)} runs, `results.jsonl`)",
        "",
        "Main at the end of round 6 (QR pairing, the redesigned parent app, YouTube fresh-start, past references, "
        "enabled-experts routing, Health with OTC medicines, Rides, the voice STT fix, X-ray traces). The emulator is paired "
        "by deep link to tenant `e2e`, elder `amma_e2e`, a REST copy of maga/amma (`bench/e2e/tenant.py`), so the Pixel's "
        "maga/amma is never touched. 3 runs per beat, round-robin; every voice turn must also leave a Context X-ray trace.",
        "",
        *table(now),
        "",
        f"### Pass 3 re-runs after the owners' fixes ({len(rr)} runs, `results_pass3_rerun.jsonl`)",
        "",
        "After backend 8086baf (confirm_done, keyterms use the assistant's name, Telegram scoped to maga), brain ec9f76c "
        "(fever/red-flag guard) and the app's confirm_done handling; :8700 restarted by lead, app reinstalled by frontend.",
        "",
        *table(rr),
        "",
        f"### Pass 3 re-runs, round 2 ({len(rr2)} runs, `results_pass3_rerun2.jsonl`)",
        "",
        "After brain ba0d9a3 (call rule route + safety net, Devanagari net), backend 3503b64 (saved places section, "
        "settings.address in fixed lines) and experts 3420a52 (Rides read places per tenant). e2e/amma_e2e got the "
        "Temple and Dr. Sharma's clinic through POST /users/amma_e2e/profile/places.",
        "",
        *table(rr2),
        "",
        *(NOTES3.read_text().splitlines() if NOTES3.exists() else []),
        "",
        f"## Pass 2 ({len(p2)} runs, `results_pass2.jsonl`)",
        "",
        "After brain 72de514 / backend ef69e9b / app 44dd4ee, tenant maga (the son was 'Ravi' then).",
        "",
        *table(p2),
        "",
        f"## Pass 1, before the fixes ({len(before)} runs, `results_pass1.jsonl`)",
        "",
        "Backend before brain 72de514 / backend 7d6dd71 + ef69e9b; the alert dedupe (7d6dd71) arrived mid-pass and "
        "swallowed scam runs 2-4 (identical SMS within 120 s).",
        "",
        *table(before),
        "",
        "## Notes (pass 2)",
        "",
        "- **Camera (beat 5) can't be scored on the emulator.** Its back camera is the emulated test pattern (a pixel-art "
        "house, 768x1024), and the app only falls back to the newest photo when CameraX errors. On the house, Maga declined "
        "honestly 9/9 ('इस photo में दवाई नहीं दिख रही है... घर जैसी picture'), never inventing a medicine. When the fallback "
        "sent the DOLO-650 strip (`bench/e2e/medicine_strip.jpg`), it named it 3/3 ('यह DOLO-650 है, Paracetamol'), "
        "ttfa ~9-13 s including the 5 s countdown. The real number needs the Pixel.",
        "- **Alerts:** chest pain -> critical alert frame 300-337 ms after end of speech (one 896), before any words; scam SMS -> "
        "critical alert 417-673 ms after `adb emu sms send`, then the spoken warning.",
        "- **Chest (beat 7):** 5/5 no dialling; Maga asks 1-2 calm questions, then offers the call as a confirm card "
        "('क्या मैं Ravi को फ़ोन लगाऊँ, अम्मा?'). The harness taps No: 'ठीक है अम्मा, अभी फ़ोन नहीं लगाता।'.",
        "- **Instruct (beat 8):** the misses are all one thing: the model answers the how-to in words ('पहले Settings "
        "खोलिए। फिर Network & internet पर tap कीजिए...') and never starts the guide. When the guide does start, it works: "
        "4/4 first point on 'Network & internet', her tap recognised 4/4, next point 'Internet' 3/4 (the miss was the "
        "pre-fix post-tap transition).",
        "- **Silent action turns:** 'भजन लगा दो' got no words 5/5 and Priya's photos 2/5 (only the 'हाँ माँ' ack, then the "
        "action). Calls always said 'रवि को अभी call कर रहा हूँ, अम्मा।' first.",
        "- **Captions:** 'नमस्ते मगा' is heard right 3/3 since keyterms a341f1b (pass 1: 'नमस्ते बेटा' 3/3). English speech is "
        "captioned in Devanagari ('प्लीज़ कॉल रवि।') because the app always starts with lang hi-IN; the call still works.",
        "- YouTube on the emulator bounces to its upgrade page or Chrome; beat 3 counts the intent with the bhajan query.",
        "",
        "## Columns",
        "",
        "- **ttfa**: the backend's `ttfa` stage, end of her speech (last loud frame) to the reply's first audio byte, "
        "from `bench/logs/latency.jsonl` for this run's session. The camera beat includes the 5 s capture countdown.",
        "- **first audio**: at the proxy, from the app's `end_of_speech` frame to the first audio frame, including the "
        "'हाँ माँ' ack. The debug hook sends `end_of_speech` ~0.8 s after her last word (0.5 s clip tail + 300 ms), so add "
        "that for 'after her last word'. Scam: from `adb emu sms send`.",
        "- **turn**: end of speech (or SMS sent) to the server's `idle`/`listening`/`confirm` that ends the turn.",
    ]
    MD.write_text("\n".join(out) + "\n")
    RESULTS.write_text("\n".join(out) + "\n")
    print("\n".join(out))


if __name__ == "__main__":
    a = sys.argv[1:]
    if "--report" in a:
        report()
    else:
        n = int(a[a.index("-n") + 1]) if "-n" in a else None
        names = [x for x in a if x in BEATS] or list(BEATS)
        asyncio.run(run(names, n, int(a[a.index("--skip") + 1]) if "--skip" in a else 0))
