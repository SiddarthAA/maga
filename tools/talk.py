"""Be Amma from a terminal: a text-only stand-in for the phone app.

    cd server && uv run python ../tools/talk.py                       # tenant maga, user amma, Hindi
    cd server && uv run python ../tools/talk.py --user amma --lang en-IN
    echo 'मेरी दवाई कब है?' | uv run python ../tools/talk.py           # piped lines work too

Each typed line is sent as a `text` turn (the backend treats it exactly like a final transcript of her
speech). Prints Maga's `say`, `transcript`, `state`, `tool`, `confirm` and `alert` frames. TTS audio
frames are counted, not played. Device tools (YouTube, calls, rides, screen reading) are SIMULATED:
the CLI answers each with ok:false "no phone attached (CLI)", or ok:true {simulated:true} with --pretend.
A `confirm` card is answered by your next line ("haan" / "nahi" / anything else), the same way she
would answer it out loud.
"""

import argparse
import asyncio
import json
import sys

import websockets


def show(tag: str, text: str):
    print(f"  {tag:<10} {text}", flush=True)


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1:8700")
    ap.add_argument("--tenant", default="maga")
    ap.add_argument("--user", default="amma")
    ap.add_argument("--lang", default="hi-IN", help="hi-IN | kn-IN | en-IN")
    ap.add_argument("--mode", default="instruct", help="instruct | auto")
    ap.add_argument("--pretend", action="store_true", help="answer device tools as if a phone did them")
    ap.add_argument("--wait", type=float, default=90, help="max seconds to wait for Maga's reply to a line")
    a = ap.parse_args()

    url = f"ws://{a.host}/v1/session?tenant={a.tenant}&user={a.user}"
    ready = asyncio.Event()  # Maga finished her turn (idle) or is waiting for an answer (confirm / listen window)
    audio = 0
    said = ""  # `say` frames repeat the whole reply so far: print only what's new

    async with websockets.connect(url, max_size=None) as ws:
        await ws.send(json.dumps({"type": "start", "mode": a.mode, "lang": a.lang}))
        print(f"connected to {url} as {a.user} ({a.lang}). Type a line and press Enter; Ctrl-D to quit.", flush=True)

        async def recv():
            nonlocal audio, said
            async for raw in ws:
                if isinstance(raw, bytes):
                    audio += len(raw)
                    continue
                m = json.loads(raw)
                t = m.get("type")
                if t == "say":
                    s = m.get("text", "")
                    new = s[len(said) :].strip() if said and s.startswith(said) else s
                    said = s
                    if new:
                        show("Maga:", new)
                elif t == "transcript" and m.get("final"):
                    show("you:", m.get("text", ""))
                elif t == "state":
                    s = m.get("status")
                    if s == "idle" or (s == "listening" and m.get("window_ms")):
                        said = ""
                        if audio:
                            show("(audio)", f"{audio // 32} ms of speech")
                            audio = 0
                        ready.set()
                    elif s in ("thinking", "acting"):
                        show("(state)", s)
                elif t == "tool":
                    show("tool:", f"{m.get('name')} {json.dumps(m.get('args'), ensure_ascii=False)}")
                    ok = a.pretend
                    data = {"simulated": True} if ok else {"error": "no phone attached (CLI)"}
                    await ws.send(json.dumps({"type": "tool_result", "id": m.get("id"), "ok": ok, "data": data}))
                    show("", f"-> simulated {'ok' if ok else 'failure'}")
                elif t == "confirm":
                    show("confirm:", f"{m.get('question', '')}  (answer on the next line: haan / nahi)")
                    ready.set()
                elif t == "alert":
                    show("alert:", f"[{m.get('severity')}] {m.get('text', '')}")
                elif t not in ("audio_start", "audio_end", "transcript", "confirm_done"):
                    show(f"({t})", json.dumps(m, ensure_ascii=False)[:200])

        reader = asyncio.create_task(recv())
        loop = asyncio.get_running_loop()
        try:
            await asyncio.wait_for(ready.wait(), 15)  # the server sends idle right after start
        except TimeoutError:
            pass
        while not reader.done():
            line = await loop.run_in_executor(None, sys.stdin.readline)
            if not line:
                break
            if not line.strip():
                continue
            ready.clear()
            await ws.send(json.dumps({"type": "text", "text": line.strip(), "lang": a.lang}))
            try:
                await asyncio.wait_for(ready.wait(), a.wait)
            except TimeoutError:
                show("(timeout)", f"no idle after {a.wait:.0f} s")
        await asyncio.sleep(1)  # let the last frames land
        reader.cancel()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
