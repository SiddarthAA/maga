"""Pass-through recorder for the Pixel: adb reverse tcp:8700 -> this proxy on :8702 -> the backend on :8700.

Every JSON frame (both directions) is appended to FRAMES with a timestamp; images and audio are logged as sizes only,
so the log holds what Maga said, the tools she ran, the confirms and the screens (text) without pictures.

    server/.venv/bin/python bench/demo/proxy.py /path/to/frames.jsonl
    adb -s <pixel> reverse tcp:8700 tcp:8702      # undo: adb -s <pixel> reverse tcp:8700 tcp:8700
"""

import asyncio
import json
import re
import sys
import time

import httpx
import uvicorn
import websockets
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket

UP, PORT = "127.0.0.1:8700", 8702
# safety net for Sid's real Uber account: a tap on a Book/Confirm/Request/Pay node is never forwarded (the tester never
# says yes, so the brain should never send one; if it does, that's a finding, logged as BLOCKED)
DANGER = re.compile(r"\b(book|confirm|request|pay|place order|buy|choose)\b|बुक|भुगतान", re.I)  # choose: Uber may request on "Choose Uber X"
FRAMES = open(sys.argv[1] if len(sys.argv) > 1 else "frames.jsonl", "a", buffering=1)


def log(d: str, m: dict | None = None, **kw):
    if m:
        m = {k: (f"<{len(v)} b64>" if k in ("jpeg_b64", "jpeg") and isinstance(v, str) else v) for k, v in m.items()}
    FRAMES.write(json.dumps({"t": round(time.time(), 3), "d": d, "m": m, **kw}, ensure_ascii=False) + "\n")


async def ws_proxy(ws: WebSocket):
    await ws.accept()
    log("open", q=str(ws.url.query))
    labels: dict[str, str] = {}  # node id -> label on the latest screen the app sent

    def remember(m: dict):
        nodes = list(m.get("nodes") or []) + [n for w in m.get("windows") or [] for n in w.get("nodes") or []]
        if nodes:
            labels.clear()
            labels.update({str(n.get("id")): f"{n.get('text') or ''} {n.get('desc') or ''}".strip() for n in nodes})

    async with websockets.connect(f"ws://{UP}/v1/session?{ws.url.query}", max_size=None) as up:

        async def a2s():
            while True:
                m = await ws.receive()
                if m["type"] == "websocket.disconnect":
                    return
                if m.get("bytes") is not None:
                    await up.send(m["bytes"])
                elif m.get("text") is not None:
                    j = json.loads(m["text"])
                    if j.get("type") == "screen":
                        remember(j)
                    elif j.get("type") == "tool_result" and isinstance(j.get("data"), dict):
                        remember(j["data"])
                    log("up", j)
                    await up.send(m["text"])

        async def s2a():
            n = 0
            async for m in up:
                if isinstance(m, bytes):
                    n += len(m)
                    await ws.send_bytes(m)
                else:
                    j = json.loads(m)
                    if j.get("type") in ("audio_start", "audio_end"):
                        log("down", {"type": j["type"], "bytes_before": n})
                    else:
                        log("down", j)
                    a = j.get("args") or {}
                    if (
                        j.get("type") == "tool"
                        and j.get("name") == "ui_action"
                        and a.get("action") in ("tap", "type")
                        and DANGER.search(labels.get(str(a.get("node_id")), ""))
                    ):
                        log("BLOCKED", j, label=labels.get(str(a.get("node_id"))))
                        await up.send(
                            json.dumps(
                                {
                                    "type": "tool_result",
                                    "id": j.get("id"),
                                    "ok": False,
                                    "data": {"error": "blocked by the Pixel tester (Book/Confirm tap)"},
                                }
                            )
                        )
                        continue
                    await ws.send_text(m)

        tasks = [asyncio.create_task(a2s()), asyncio.create_task(s2a())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except Exception as e:
            log("err", error=repr(e))
        finally:
            for t in tasks:
                t.cancel()
            log("close")


async def http_proxy(req: Request):
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.request(
            req.method,
            f"http://{UP}{req.url.path}",
            params=req.query_params,
            content=await req.body(),
            headers={"content-type": req.headers.get("content-type", "")},
        )
    return Response(r.content, r.status_code, media_type=r.headers.get("content-type"))


app = Starlette(
    routes=[WebSocketRoute("/v1/session", ws_proxy), Route("/{p:path}", http_proxy, methods=["GET", "POST", "PUT", "DELETE", "PATCH"])]
)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
