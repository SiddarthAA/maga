"""Offline checks (no API calls): cd server && uv run python -m voice.test_voice"""
import asyncio

from voice.common import cut, ends_with_filler, peak, split_clauses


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
    print("voice offline checks ok")


if __name__ == "__main__":
    test()
