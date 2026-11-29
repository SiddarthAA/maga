"""One voice turn against a running server; prints every frame and the client-side time to first audio.

    cd server && uv run python -m api.probe [ws://localhost:8700] [clip.wav|clip.pcm]

Without a clip it sends 1 s of silence (fine for the stub STT). A WAV must be 16 kHz mono s16le.
"""

import asyncio
import json
import sys
import time
import wave

import websockets


async def main(base: str, clip: str | None):
    if clip and clip.endswith(".wav"):
        with wave.open(clip) as w:
            pcm = w.readframes(w.getnframes())
    else:
        pcm = open(clip, "rb").read() if clip else b"\x00\x00" * 16000
    async with websockets.connect(f"{base}/v1/session?tenant=maga&user=amma", max_size=None) as ws:
        await ws.send(json.dumps({"type": "start", "mode": "instruct", "lang": "hi-IN"}))
        for i in range(0, len(pcm), 640):  # 20 ms frames, real time
            await ws.send(pcm[i : i + 640])
            await asyncio.sleep(0.02)
        await ws.send(json.dumps({"type": "end_of_speech"}))
        eos, first, audio, busy = time.perf_counter(), None, 0, False
        while True:
            m = await asyncio.wait_for(ws.recv(), 30)
            if isinstance(m, bytes):
                first = first or time.perf_counter()
                audio += len(m)
                continue
            msg = json.loads(m)
            print(msg)
            if msg["type"] == "tool":  # pretend the device did it
                await ws.send(json.dumps({"type": "tool_result", "id": msg["id"], "ok": True, "data": {}}))
            busy = busy or (msg["type"] == "state" and msg["status"] == "thinking")
            if msg["type"] == "state" and msg["status"] == "listening" and busy:
                break
    print(f"ttfa_client_ms={(first - eos) * 1000 if first else -1:.1f} audio_s={audio / 32000:.2f}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "ws://localhost:8700", sys.argv[2] if len(sys.argv) > 2 else None))
