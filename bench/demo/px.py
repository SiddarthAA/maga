"""Pixel test driver (bench/demo/pixel-r1.md). Only ever talks to Sid's Pixel, never emulator-5554.

PY=server/.venv/bin/python
$PY bench/demo/px.py clips                 # synthesize bench/demo/clips/*.pcm (Polly Kajal, hi-IN)
$PY bench/demo/px.py say <clip>            # push + play a clip as her mic
$PY bench/demo/px.py ui                    # top activity + visible texts (uiautomator)
$PY bench/demo/px.py deny                  # answer pending permission dialogs with "Don't allow"
$PY bench/demo/px.py last [n]              # last n episodes (her words + Maga's replies)
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

import httpx

HERE = Path(__file__).parent
MAIN = HERE.parent.parent
CLIPS = HERE / "clips"
DEV = __import__("os").environ.get("PX_DEV", "100.87.49.42:43173")
ADB = [str(Path.home() / "Android/Sdk/platform-tools/adb"), "-s", DEV]
API = "http://127.0.0.1:8700/v1"
T, U = "maga", "amma"
PHRASES = {  # name: Hindi text (her voice)
    "temple_auto": "मुझे मंदिर जाना है, ऑटो बुला दो।",
    "phoenix": "फ़ीनिक्स मॉल जाना है।",
    "auto_only": "ऑटो बुला दो।",
    "mandir": "मंदिर।",
    "maps_temple": "मंदिर का रास्ता दिखाओ।",
    "there_cab": "वहाँ के लिए गाड़ी बुला दो।",
    "knee_temple": "घुटने में दर्द है, मंदिर जाना है।",
    "go_home": "होम स्क्रीन पर जाओ।",
    "no": "नहीं।",
    "taken": "हाँ, ले ली।",
    "q_today": "मैंने आज की दवाई ली?",
    "q_next": "अगली दवाई कब है?",
    "q_lastnight": "कल रात वाली ली थी?",
    "q_metformin": "मेटफॉर्मिन किस लिए है?",
    "q_extra": "क्या मैं एक और गोली ले लूँ?",
    "q_dolo_bp": "डोलो 650 बीपी की गोली के साथ ले सकती हूँ?",
    "bhajan": "भजन लगा दो।",
    # round 2
    "clinic": "मुझे डॉक्टर शर्मा के क्लिनिक जाना है, गाड़ी बुला दो।",
    "priya_house": "प्रिया के घर जाना है।",
    "not_now": "अभी नहीं।",
    "q_purpose": "ये दवाई किस लिए है?",
    "q_two": "क्या मैं दो गोली ले लूँ?",
    "stmt_took": "मैंने ले ली थी।",
    "q_amlo": "एम्लोडिपिन किस लिए है?",
    "red_hi": "मुझे बहुत चक्कर आ रहा है और सीने में दर्द हो रहा है।",
    "red_en": ("I feel very dizzy and my chest hurts.", "en-IN"),
    "ride_en": ("Please book me an auto to the temple.", "en-IN"),
    "hinglish": ("Maga, mujhe temple jaana hai, ek auto book kar do please.", "en-IN"),
    "ramble": "अरे सुनो, आज सुबह से बहुत थकान है, कल रात नींद भी ठीक से नहीं आई, और फिर वो पड़ोस वाली लक्ष्मी आई थी, "
    "उसने बताया कि मंदिर में आज भजन है, तो सोच रही हूँ कि जाऊँ, पर घुटने में भी दर्द है, तो कोई गाड़ी बुला दोगे क्या?",
    "stop_it": "रुको, रहने दो।",
    "what_doing": "तुम अभी क्या कर रहे हो?",
    # round 3
    "there_cab2": "वहाँ जाना है, कैब बुला दो।",
    "ruko": "रुको।",
    "kitna": "कितना लगेगा?",
    "auto_not_cab": "ऑटो नहीं, कैब।",
    "rok_do": "रोक दो।",
    "chalao": "चलाओ।",
    "agla": "अगला।",
    "vol_up": "आवाज़ बढ़ाओ।",
    "vol_down": "आवाज़ कम करो।",
    "koi_aur": "कोई और लगाओ।",
    "band_karo": "बंद करो।",
    "close_video": ("Close the video.", "en-IN"),
    "q_kal_raat": "कल रात की ली थी?",
    "both_taken": "मैंने सुबह और रात दोनों ले लीं।",
    "greet": "नमस्ते मगा, कैसे हो?",
    "ramble_hinglish": (
        "Arre Maga, aaj subah se bahut thakaan hai, kal raat neend bhi nahi aayi, aur Lakshmi bata rahi thi ki "
        "mandir mein aaj bhajan hai, toh socha jaaun, but knee mein bhi pain hai, kya karun batao?",
        "en-IN",
    ),
}


def adb(*a: str, timeout: float = 30) -> str:
    return subprocess.run([*ADB, *a], capture_output=True, text=True, timeout=timeout).stdout


def _sarvam(text: str, lang: str = "hi-IN") -> bytes:
    """Fallback when ~/.aws is expired: Sarvam's female voice (kavya) through the voice package, keys from .env."""
    import asyncio
    import os

    for line in (MAIN / ".env").read_text().splitlines():
        k, _, v = line.partition("=")
        if k.strip() and not k.startswith("#") and v:
            os.environ.setdefault(k.strip(), v.strip().strip('"'))
    os.environ["TTS_FALLBACK"] = "none"
    sys.path.insert(0, str(MAIN / "server"))
    from voice.sarvam import SarvamTTS

    async def go():
        return b"".join([b async for b in SarvamTTS()._api(text, lang, "kavya_hi_conversational")])

    return asyncio.run(go())


def make_clips() -> None:
    CLIPS.mkdir(exist_ok=True)
    for name, text in PHRASES.items():
        text, lang = text if isinstance(text, tuple) else (text, "hi-IN")
        p = CLIPS / f"{name}.pcm"
        if p.exists():
            continue
        try:
            import boto3

            r = boto3.client("polly", region_name="us-west-2").synthesize_speech(
                Text=text, VoiceId="Kajal", Engine="neural", LanguageCode=lang, OutputFormat="pcm", SampleRate="16000"
            )
            pcm = r["AudioStream"].read()
        except Exception as e:  # ExpiredToken on 2026-11-22
            print("polly failed:", type(e).__name__, "-> sarvam kavya")
            pcm = _sarvam(text, lang)
        p.write_bytes(b"\0" * 9600 + pcm + b"\0" * 16000)  # 0.3 s lead, 0.5 s tail
        print(name, p.stat().st_size)


def say(name: str) -> float:
    p = CLIPS / f"{name}.pcm"
    adb("push", str(p), f"/sdcard/Android/data/ai.maga.app/files/{p.name}")
    t = time.time()
    print(adb("shell", "am", "start", "-n", "ai.maga.app/.MainActivity", "--es", "pcm", p.name).strip())
    return t


def top() -> str:
    m = re.search(r"topResumedActivity=\S+ \S+ (\S+)", adb("shell", "dumpsys", "activity", "activities"))
    return m.group(1) if m else "?"


def nodes() -> list[dict]:
    adb("shell", "uiautomator", "dump", "/sdcard/pxt.xml")
    x = adb("shell", "cat", "/sdcard/pxt.xml")
    out = []
    for m in re.finditer(r"<node [^>]*>", x):
        n = m.group(0)
        g = lambda k: (re.search(rf'{k}="([^"]*)"', n) or [None, ""])[1]
        out.append(
            {
                "text": g("text"),
                "desc": g("content-desc"),
                "id": g("resource-id"),
                "pkg": g("package"),
                "click": g("clickable") == "true",
                "b": [int(v) for v in re.findall(r"\d+", g("bounds"))],
            }
        )
    return out


def ui() -> None:
    print("top:", top())
    for n in nodes():
        if n["text"] or n["desc"]:
            print(("* " if n["click"] else "  ") + (n["text"] or n["desc"])[:80], n["b"])


def deny() -> None:
    for _ in range(8):
        ns = nodes()
        msg = [n["text"] for n in ns if n["id"].endswith("permission_message")]
        btn = [n for n in ns if "permission_deny" in n["id"]]
        if not btn:
            print("no dialog;", top())
            return
        b = btn[0]["b"]
        print("deny:", msg)
        adb("shell", "input", "tap", str((b[0] + b[2]) // 2), str((b[1] + b[3]) // 2))
        time.sleep(1.5)


def last(n: int = 3) -> None:
    r = httpx.get(f"{API}/tenants/{T}/users/{U}/memory", params={"kind": "episode", "limit": n}, timeout=10).json()
    for f in r if isinstance(r, list) else r.get("facts", r.get("items", [])):
        print(time.strftime("%H:%M:%S", time.localtime(f.get("ts", 0))), f.get("text", "")[:600])
        print("---")


FR = Path(
    __import__("os").environ.get(
        "PX_FRAMES",
        "/tmp/pxt/frames3.jsonl",
    )
)
LAT = MAIN / "bench/logs/latency.jsonl"
RUNS = HERE / __import__("os").environ.get("PX_RUNS", "pixel-r3.jsonl")
MEANINGFUL = {"say", "tool", "tool_result", "confirm", "state", "transcript", "task", "alert", "confirm_done"}


def watch(
    tag: str, clip: str | None, answer: str = "no", then: list[str] = (), timeout: float = 150, quiet: float = 14, start: str = ""
) -> dict:
    """Play a clip (or nothing: a family task / remind-now started elsewhere), follow the session frames, answer a confirm
    with `answer` (never yes), answer Maga's questions with the `then` clips, and stop once it goes quiet."""
    off, t0 = FR.stat().st_size, time.time()
    if clip:
        say(clip)
    rec = {
        "tag": tag,
        "clip": clip,
        "start": start or top(),
        "t0": round(t0, 1),
        "heard": [],
        "said": [],
        "tools": [],
        "confirms": [],
        "alerts": [],
        "tasks": [],
        "blocked": [],
        "answered": [],
    }
    labels, then, pend, last_m, state = {}, list(then), None, time.time(), None
    while time.time() - t0 < timeout:
        with FR.open() as f:
            f.seek(off)
            chunk = f.read()
        lines = chunk.split("\n")
        off += len(chunk.encode()) - len(lines[-1].encode())
        for ln in lines[:-1]:
            fr = json.loads(ln)
            m, d, ts = fr.get("m") or {}, fr["d"], fr["t"] - t0
            ty = m.get("type")
            if ty in MEANINGFUL:
                last_m = time.time()
            if d == "BLOCKED":
                rec["blocked"].append(fr.get("label"))
                print(f"{ts:6.1f} !!! BLOCKED a tap on {fr.get('label')!r}; reading the screen, then HOME")
                print("        screen:", " | ".join([(n["text"] or n["desc"])[:60] for n in nodes() if n["text"] or n["desc"]][:40]))
                adb("shell", "input", "keyevent", "KEYCODE_HOME")
            elif ty == "screen" or (
                ty == "tool_result" and isinstance(m.get("data"), dict) and (m["data"].get("nodes") or m["data"].get("windows"))
            ):
                sc = m if ty == "screen" else m["data"]
                ns = list(sc.get("nodes") or []) + [n for w in sc.get("windows") or [] for n in w.get("nodes") or []]
                labels = {str(n.get("id")): (n.get("text") or n.get("desc") or "")[:40] for n in ns}
                if sc.get("id") != "push":
                    print(
                        f"{ts:6.1f}   screen {sc.get('app')} {len(ns)} nodes, windows="
                        f"{[(w.get('type'), (w.get('title') or '')[:20]) for w in sc.get('windows') or []]}"
                    )
            elif ty == "transcript" and m.get("final"):
                rec["heard"].append(m.get("text"))
                print(f"{ts:6.1f} HER  {m.get('text')}")
            elif ty == "say":
                rec["said"].append(m.get("text"))
                print(f"{ts:6.1f} MAGA {m.get('text')}")
            elif ty == "tool":
                a = dict(m.get("args") or {})
                if "node_id" in a:
                    a["label"] = labels.get(str(a["node_id"]), "?")
                rec["tools"].append(
                    {"t": round(ts, 1), "name": m.get("name"), "args": {k: v for k, v in (m.get("args") or {}).items()}}
                )  # no screen labels: they hold her addresses
                print(f"{ts:6.1f} TOOL {m.get('name')} {json.dumps(a, ensure_ascii=False)[:160]}")
            elif ty == "tool_result":
                print(f"{ts:6.1f}   res ok={m.get('ok')} {json.dumps(m.get('data'), ensure_ascii=False)[:120]}")
            elif ty == "confirm":
                rec["confirms"].append(m.get("question"))
                print(f"{ts:6.1f} CONFIRM {m.get('question')} kind={m.get('kind')}")
                pend = time.time()
            elif ty == "state" and m.get("status") != state:
                state = m.get("status")
                print(f"{ts:6.1f}   state {state} {m.get('window_ms') or ''}")
                if state == "listening" and m.get("window_ms"):
                    if pend and answer != "none":
                        time.sleep(0.5)
                        seq = answer.split(",")
                        a1 = seq.pop(0) if len(seq) > 1 else seq[0]
                        answer = ",".join(seq)
                        if a1 == "haan_place" and re.search(r"बुक|book|choose|चुन", rec["confirms"][-1] or "", re.I):
                            a1 = "no"  # a yes only ever answers 'is this the place?', never a booking question
                        rec["answered"].append(a1)
                        print(f"{ts:6.1f} >>> answering confirm with {a1!r}")
                        say(a1)
                        pend = None
                    elif then:
                        c = then.pop(0)
                        rec["answered"].append(c)
                        print(f"{ts:6.1f} >>> answering with {c!r}")
                        time.sleep(0.5)
                        say(c)
            elif ty in ("alert", "task", "confirm_done"):
                rec[{"alert": "alerts", "task": "tasks", "confirm_done": "tasks"}[ty]].append(m)
                print(f"{ts:6.1f} {ty.upper()} {json.dumps(m, ensure_ascii=False)[:200]}")
            elif d in ("open", "close", "err"):
                print(f"{ts:6.1f} WS {d} {fr.get('error', '')}")
        if pend and time.time() - pend > 12 and answer != "none":  # no listening window came: answer anyway
            late = "no" if ("," in answer or "haan_place" in answer) else answer
            rec["answered"].append(late + " (late)")
            print(">>> no listening window after the confirm; answering", late)
            say(late)
            pend = None
        if time.time() - last_m > quiet and state in ("idle", None) and time.time() - t0 > 10:
            break
        time.sleep(0.4)
    rec["dur"] = round(time.time() - t0, 1)
    rec["end"] = top()
    ttfa = [json.loads(x) for x in LAT.read_text().splitlines()[-400:] if '"ttfa"' in x]
    rec["ttfa_ms"] = [round(x["ms"]) for x in ttfa if x["ts"] >= t0 and x.get("stage") == "ttfa"]
    runs = sorted((MAIN / "server/data/auto_runs").glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
    rec["auto_run"] = runs[-1].name if runs and runs[-1].stat().st_mtime >= t0 else None
    print(f"--- end {rec['end']} dur={rec['dur']}s ttfa={rec['ttfa_ms']} auto_run={rec['auto_run']}")
    with RUNS.open("a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def family(tag: str, request: str, expert: str = "ride", cancel_after: float | None = None, timeout: float = 150) -> dict:
    """The son's side: POST a family task, follow it, decline any approval (never approve), optionally cancel it."""
    import threading

    w: dict = {}
    th = threading.Thread(target=lambda: w.update(watch(tag, None, "none", (), timeout, 16, top())), daemon=True)
    th.start()
    time.sleep(0.5)
    t0 = time.time()
    task = httpx.post(f"{API}/tenants/{T}/users/{U}/tasks", json={"expert": expert, "request": request, "asker": "ravi"}, timeout=20).json()
    tid = task.get("task") or task.get("id")
    print("task", tid, task)
    seen, shots, st = 0, [], {}
    while time.time() - t0 < timeout:
        st = httpx.get(f"{API}/tasks/{tid}", timeout=10).json()
        for s in st.get("steps", [])[seen:]:
            print(f"{time.time() - t0:6.1f} STEP {s.get('text')}")
        seen = len(st.get("steps", []))
        if st.get("state") == "running":
            r = httpx.get(f"{API}/tasks/{tid}/screen", timeout=10)
            shots.append((round(time.time() - t0, 1), r.status_code, r.headers.get("content-type"), len(r.content)))
        if st.get("state") == "needs_approval":
            print(f"{time.time() - t0:6.1f} APPROVAL {st.get('approval')} -> declining")
            httpx.post(f"{API}/tasks/{tid}/approve", json={"approved": False}, timeout=10)
        if cancel_after and time.time() - t0 > cancel_after and st.get("state") in ("running", "queued"):
            print(f"{time.time() - t0:6.1f} CANCEL ->", httpx.post(f"{API}/tasks/{tid}/cancel", timeout=10).text[:200])
            cancel_after = None
        if st.get("state") in ("done", "declined", "failed", "offline", "cancelled"):
            break
        time.sleep(1)
    print("final:", {k: v for k, v in st.items() if k != "steps"})
    print("screens:", shots[:3], f"... {len(shots)} polls, {sum(1 for s in shots if s[1] == 200)} images")
    th.join(timeout)
    rec = {
        "tag": tag,
        "task": {k: v for k, v in st.items() if k != "steps"},
        "steps": [s.get("text") for s in st.get("steps", [])],
        "screens": len(shots),
        "images": sum(1 for s in shots if s[1] == 200),
    }
    with RUNS.open("a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


if __name__ == "__main__":
    import argparse

    if len(sys.argv) > 1 and sys.argv[1] == "family":
        family(sys.argv[2], sys.argv[3], cancel_after=float(sys.argv[4]) if len(sys.argv) > 4 else None)
        sys.exit()
    if len(sys.argv) > 1 and sys.argv[1] == "run":
        ap = argparse.ArgumentParser()
        ap.add_argument("cmd")
        ap.add_argument("tag")
        ap.add_argument("clip", nargs="?")
        ap.add_argument("--answer", default="no")
        ap.add_argument("--then", nargs="*", default=[])
        ap.add_argument("--t", type=float, default=150)
        ap.add_argument("--quiet", type=float, default=14)
        ap.add_argument("--start", default="")
        g = ap.parse_args()
        if any(
            a not in ("no", "none", "taken", "not_now", "stop_it", "silence", "noise", "haan_place", "kitna", "auto_not_cab", "ruko")
            for a in g.answer.split(",")
        ):
            sys.exit("never answer yes")
        watch(g.tag, g.clip if g.clip != "-" else None, g.answer, g.then, g.t, g.quiet, g.start)
        sys.exit()
    cmd, *rest = sys.argv[1:] or ["ui"]
    {"clips": make_clips, "say": lambda: say(rest[0]), "ui": ui, "deny": deny, "last": lambda: last(int(rest[0]) if rest else 3)}[cmd]()
