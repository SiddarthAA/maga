"""Tiny stand-in for the backend session, to drive the app's device tools by hand.

Run:   uv run --with websockets python android/mock/drive.py            (listens on :8702)
Point: adb shell am start -n ai.maga.app/.MainActivity --es host 10.0.2.2:8702
Send:  uv run --with websockets python android/mock/drive.py send '{"type":"tool","id":"t1","name":"read_screen","args":{}}'
The server prints every frame the app sends (binary frames as a byte count).
"""

import asyncio
import json
import sys

import websockets

app = set()


async def handler(ws):
    if ws.request.path.startswith("/drive"):
        async for msg in ws:
            for a in list(app):
                await a.send(msg)  # text or binary, passed through
        return
    app.add(ws)
    print("app connected", ws.request.path, flush=True)
    audio = 0
    try:
        async for msg in ws:
            if isinstance(msg, bytes):
                audio += len(msg)
                if audio % 32000 < len(msg):
                    print(f"audio {audio} bytes", flush=True)
            else:
                o = json.loads(msg)
                if o.get("type") == "screen":
                    print(
                        "screen",
                        o["app"],
                        len(o["nodes"]),
                        "nodes",
                        "windows:",
                        [(w["type"], w.get("title", "")[:20], w.get("pip"), len(w["nodes"])) for w in o.get("windows", [])],
                        flush=True,
                    )
                    for n in o["nodes"]:
                        print("  ", json.dumps(n, ensure_ascii=False), flush=True)
                elif o.get("type") == "image":
                    print("image", o["id"], len(o["jpeg_b64"]), "b64 chars", flush=True)
                else:
                    print(msg, flush=True)
    finally:
        app.discard(ws)


async def main():
    if sys.argv[1:2] == ["send"]:
        async with websockets.connect("ws://localhost:8702/drive") as ws:
            for m in sys.argv[2:]:  # "@pcm:<file>" sends the file's bytes as one binary frame (TTS audio)
                await ws.send(open(m[5:], "rb").read() if m.startswith("@pcm:") else m)
        return
    async with websockets.serve(handler, "0.0.0.0", 8702):
        await asyncio.Future()


asyncio.run(main())
