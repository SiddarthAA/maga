"""Offline checks (no API calls): cd server && uv run python -m voice.test_voice"""
import asyncio

from array import array
import math

from voice.common import cut, ends_with_filler, peak, split_clauses
from voice.openai_stt import turns


def _tone(ms, amp=3000):
    return array("h", (int(amp * math.sin(i / 3)) for i in range(16 * ms))).tobytes()


async def _turns(pcm, silence_ms=1000):
    async def gen():
        for i in range(0, len(pcm), 640):   # 20 ms frames, like the app
            yield pcm[i:i + 640]
    return [len(t) // 32 async for t, _ in turns(gen(), silence_ms, 300)]


async def _clauses(chunks):
    async def gen():
        for c in chunks:
            yield c
    return [c async for c in split_clauses(gen())]


def test():
    # first clause goes out at the first comma; later ones wait for sentence ends
    assert asyncio.run(_clauses(["हाँ माँ, ", "रवि का फ़ोन ", "आया था। ", "वो कल आएगा, शाम को, ", "पक्का।"])) == \
        ["हाँ माँ,", "रवि का फ़ोन आया था।", "वो कल आएगा, शाम को, पक्का।"]
    # "Dr. Sharma" and "2.5" are not sentence ends; a period split across chunks waits for the next char
    assert asyncio.run(_clauses(["Dr", ". Sharma ne 2", ".5 mg bola. Theek", " hai?"])) == \
        ["Dr. Sharma ne 2.5 mg bola.", "Theek hai?"]
    assert cut("abc", True) is None
    assert asyncio.run(_clauses(["बिना किसी विराम के " * 20])) and len(asyncio.run(_clauses(["क " * 200]))) >= 2
    assert ends_with_filler("प्रिया से कहना कि और।") and ends_with_filler("प्रिया से कहना कि और") and ends_with_filler("ravi ko bolo toh...")
    assert not ends_with_filler("दूध ले आए।") and not ends_with_filler("")
    assert peak(b"\x00\x80" + b"\xff\x7f") == 32768 and peak(b"") == 0
    # local VAD (OpenAI fallback): an 800 ms pause stays one turn, a 1.2 s pause splits, a 100 ms blip is dropped,
    # and a turn still open when the audio ends is flushed
    sil = lambda ms: bytes(32 * ms)
    assert asyncio.run(_turns(sil(500) + _tone(1000) + sil(800) + _tone(600) + sil(1500))) == [300 + 1000 + 800 + 600 + 1000]
    assert len(asyncio.run(_turns(_tone(1000) + sil(1200) + _tone(500) + sil(300) + _tone(100) + sil(1500)))) == 2
    assert asyncio.run(_turns(sil(300) + _tone(100) + sil(2000))) == []
    assert asyncio.run(_turns(_tone(700))) == [700]
    print("voice offline checks ok")


if __name__ == "__main__":
    test()
