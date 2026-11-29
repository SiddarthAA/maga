"""Offline checks (no API calls): cd server && uv run python -m voice.test_voice"""

import asyncio
import json
import math
from array import array
from contextlib import asynccontextmanager
from types import SimpleNamespace as NS

from voice.common import cut, detect_lang, ends_with_filler, hindi_number, normalize_for_tts, peak, split_clauses
from voice.openai_stt import turns


def _tone(ms, amp=3000):
    return array("h", (int(amp * math.sin(i / 3)) for i in range(16 * ms))).tobytes()


async def _turns(pcm, silence_ms=1000):
    async def gen():
        for i in range(0, len(pcm), 640):  # 20 ms frames, like the app
            yield pcm[i : i + 640]

    return [len(t) // 32 async for t, _ in turns(gen(), silence_ms, 300)]


async def _clauses(chunks):
    async def gen():
        for c in chunks:
            yield c

    return [c async for c in split_clauses(gen())]


class FakeWS:
    """Replays a scripted Sarvam realtime event list; session.end only after the client sent `end`."""

    def __init__(self, events):
        self.events, self.ended = events, asyncio.Event()

    async def send_realtime_audio_input(self, m):
        pass

    async def send_realtime_ping(self, m):
        pass

    async def send_realtime_end(self, m):
        self.ended.set()

    async def __aiter__(self):
        for e in self.events:
            await asyncio.sleep(0.01)
            yield NS(**e)
        await self.ended.wait()
        yield NS(event="session.end")


def _fake_stt(script):
    import voice.sarvam as sv

    @asynccontextmanager
    async def connect(mode, **kw):
        yield FakeWS(script[mode])

    stt = sv.SarvamSTT.__new__(sv.SarvamSTT)
    stt.client = NS(speech_to_text_realtime_streaming=NS(connect=connect))
    stt.silence_ms, stt.hold_ms, stt.stream_type, stt.fallback = 1000, 1500, "fast", None
    stt._spares, stt._users, stt._fails, stt._breaker_until = {}, {}, 0, 0.0
    return stt


async def _run_fake(script):
    async def audio():
        yield _tone(100)
        await asyncio.sleep(0.3)

    return [(t.final, t.text, t.english) async for t in _fake_stt(script).stream(audio(), "hi-IN", session="test")]


def _ev(event, idx=0, text=None):
    return {"event": event, "utterance_idx": idx, **({"text": text} if text is not None else {})}


def test_caption():
    import voice.sarvam as sv

    sv.PAIR_WAIT = 0.2
    hi = [
        _ev("transcript.partial", 0, "रवि"),
        _ev("transcript.partial", 0, "रवि को फ़ोन लगाओ"),
        _ev("transcript.partial", 0, "रवि"),
        _ev("vad.speech_end"),
        _ev("transcript.partial", 0, "को फ़ोन लगाओ लगाओ"),
        _ev("transcript.final", 0, "रवि को फ़ोन लगाओ।"),
    ]
    en = [_ev("vad.speech_end"), _ev("transcript.final", 0, "Call Ravi.")]
    out = asyncio.run(_run_fake({"codemix": hi, "translate": en}))
    # the post-speech-end re-decode (first word dropped, last doubled) is never shown; the final is the clean one
    assert out == [(False, "रवि", None), (False, "रवि को फ़ोन लगाओ", None), (True, "रवि को फ़ोन लगाओ।", "Call Ravi.")], out
    # caption socket never finalizes: the English stands in, never a partial
    out = asyncio.run(_run_fake({"codemix": hi[:5], "translate": en}))
    assert out[-1] == (True, "Call Ravi.", "Call Ravi.") and sum(f for f, *_ in out) == 1, out
    # a final that shows up again for an emitted utterance doesn't make a second turn
    out = asyncio.run(_run_fake({"codemix": hi + [_ev("transcript.final", 0, "रवि को फ़ोन लगाओ")], "translate": en}))
    assert sum(f for f, *_ in out) == 1, out


def _pool_stt(pairs: list[tuple[list, list]], fallback=True):
    """A SarvamSTT whose n-th opened pair replays pairs[n] = (translate events, codemix events)."""
    from core.contracts import Transcript

    opened = {"translate": 0, "codemix": 0}

    @asynccontextmanager
    async def connect(mode, **kw):
        i = opened[mode]
        opened[mode] += 1
        en, hi = pairs[min(i, len(pairs) - 1)]
        yield FakeWS(en if mode == "translate" else hi)

    class FakeOpenAI:
        async def stream(self, audio, lang, session="", keyterms=None):
            async for _ in audio:
                yield Transcript(text="openai", final=True, lang="hi-IN", english="openai")

    stt = _fake_stt({})
    stt.client = NS(speech_to_text_realtime_streaming=NS(connect=connect))
    stt.fallback = FakeOpenAI() if fallback else None
    return stt, opened


async def _utterances(stt, n, gap=0.3):
    async def audio():
        yield bytes(3200 * 5)  # silence alone never opens a session
        await asyncio.sleep(gap)
        for _ in range(n):
            yield _tone(100)
            await asyncio.sleep(gap)

    return [(t.text, t.english) async for t in stt.stream(audio(), "hi-IN", session="test") if t.final]


def test_sessions():
    import voice.sarvam as sv

    sv.PAIR_WAIT = 0.2
    ok = ([_ev("transcript.final", 0, "Call Ravi.")], [_ev("transcript.final", 0, "रवि को फ़ोन लगाओ।")])
    cap = {"event": "error", "code": "session_time_limit_exceeded", "is_fatal": True, "message": "1800s", "utterance_idx": 0}
    boom = {"event": "error", "code": "internal", "is_fatal": True, "message": "boom", "utterance_idx": 0}
    # one session per utterance: 3 utterances open 3 pairs (+1 spare kept ready)
    stt, opened = _pool_stt([ok])
    assert asyncio.run(_utterances(stt, 3)) == [("रवि को फ़ोन लगाओ।", "Call Ravi.")] * 3
    assert 3 <= opened["translate"] <= 4, opened  # 3 utterances + the spare kept ready; none for the silence
    # Sarvam's 1800 s cap mid-utterance: reconnect and replay, no failover
    stt, _ = _pool_stt([([cap], [cap]), ok])
    assert asyncio.run(_utterances(stt, 1)) == [("रवि को फ़ोन लगाओ।", "Call Ravi.")]
    # a failure moves only that utterance to OpenAI; the next one is Sarvam again
    stt, _ = _pool_stt([([boom], [boom]), ok])
    assert asyncio.run(_utterances(stt, 2)) == [("openai", "openai"), ("रवि को फ़ोन लगाओ।", "Call Ravi.")]
    # breaker: after 3 failures in a row, OpenAI is used without trying Sarvam (pair count stops growing)
    stt, opened = _pool_stt([([boom], [boom])])
    out = asyncio.run(_utterances(stt, 5))
    assert out == [("openai", "openai")] * 5 and stt._breaker_until > 0 and opened["translate"] <= 5, (out, opened)


def test_barge_in():
    """Closing tts.stream mid-clause (backend cancels it on barge_in) closes the provider stream, never starts the
    next clause, and doesn't cache the half-spoken clause."""
    import tempfile
    from pathlib import Path

    import voice.common as vc

    vc.CACHE = Path(tempfile.mkdtemp())
    log = []

    class Slow(vc.ClauseTTS):
        name, model, voice = "fake", "m", "v"

        async def _api(self, text, lang, voice):
            log.append(("start", text))
            try:
                for _ in range(10):
                    await asyncio.sleep(0.01)
                    yield bytes(640)
            finally:
                log.append(("closed", text))

    async def run():
        async def text():
            yield "पहला वाक्य है। दूसरा वाक्य है।"

        g = Slow().stream(text(), "hi-IN", None, session="test")
        await anext(g)  # first audio...
        await g.aclose()  # ...then she barges in
        await asyncio.sleep(0.05)

    asyncio.run(run())
    assert log == [("start", "पहला वाक्य है।"), ("closed", "पहला वाक्य है।")], log
    assert not list(vc.CACHE.iterdir())


def test_eleven_keys():
    """ELEVENLABS_API_KEYS: 401/402/quota kill a key for the session, 429 rests it, the clause moves to the next key;
    when every key is gone Sarvam (the fallback) speaks. Offline: httpx.MockTransport, no characters spent."""
    import os
    import tempfile
    from pathlib import Path

    import httpx

    import voice.common as vc
    from voice import eleven

    vc.CACHE = Path(tempfile.mkdtemp())
    saved = {k: os.environ.pop(k) for k in ("ELEVENLABS_API_KEY", "ELEVENLABS_API_KEYS") if k in os.environ}
    os.environ.update({"ELEVENLABS_API_KEYS": "k-dead, k-busy ,k-good", "TTS_FALLBACK": "none", "ELEVENLABS_VOICE_ID": "george"})
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        key = req.headers["xi-api-key"]
        calls.append(key)
        status = {"k-dead": 401, "k-busy": 429, "k-good": 200, "k-quota": 400}[key]
        body = b'{"detail":{"status":"quota_exceeded"}}' if key == "k-quota" else b"\x01\x00" * 800
        return httpx.Response(status, content=body if status in (200, 400) else b'{"detail":"no"}')

    class Fallback(vc.ClauseTTS):
        name, voice = "sarvam-fake", "v"

        async def _api(self, text, lang, voice):
            yield b"\x02\x00" * 800

    async def speak(tts, text):
        async def chunks():
            yield text

        return b"".join([b async for b in tts.stream(chunks(), "hi-IN", None, session="test")])

    tts = eleven.ElevenTTS()
    tts.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    assert tts.keys == ["k-dead", "k-busy", "k-good"]
    assert asyncio.run(speak(tts, "पहला।")).startswith(b"\x01")  # spoken by the third key
    assert calls == ["k-dead", "k-busy", "k-good"]
    calls.clear()
    asyncio.run(speak(tts, "दूसरा।"))  # dead and resting keys are skipped
    assert calls == ["k-good"], calls
    # every key gone (a quota error counts too): Sarvam speaks, nothing is silent
    os.environ["ELEVENLABS_API_KEYS"] = "k-dead,k-quota"
    tts = eleven.ElevenTTS()
    tts.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    tts.fallback = Fallback()
    assert asyncio.run(speak(tts, "तीसरा।")).startswith(b"\x02")
    assert tts.resting.keys() == {0, 1}
    for k in ("ELEVENLABS_API_KEYS", "TTS_FALLBACK", "ELEVENLABS_VOICE_ID"):
        os.environ.pop(k, None)
    os.environ.update(saved)


def test_voice_per_parent():
    """docs/decisions.md #54: voice='son'/'daughter' picks George/Alice on ElevenLabs and rahul/kavya on Sarvam, the cache
    key includes the voice, a raw id still works, and a daughter clause falls back to the daughter Sarvam voice."""
    import os
    import tempfile
    from pathlib import Path

    import httpx

    import voice.common as vc
    from voice import eleven, sarvam

    vc.CACHE = Path(tempfile.mkdtemp())
    saved = {
        k: os.environ.pop(k)
        for k in (
            "ELEVENLABS_API_KEY",
            "ELEVENLABS_API_KEYS",
            "ELEVENLABS_VOICE_ID",
            "ELEVENLABS_VOICE_SON",
            "ELEVENLABS_VOICE_DAUGHTER",
            "TTS_VOICE",
        )
        if k in os.environ
    }
    os.environ.update({"ELEVENLABS_API_KEYS": "k-good", "TTS_FALLBACK": "none"})
    os.environ.setdefault("SARVAM_API_KEY", "x")  # SarvamTTS() below never calls the network
    hits = []

    def handler(req: httpx.Request) -> httpx.Response:
        if req.headers["xi-api-key"] == "k-dead":
            return httpx.Response(401, content=b"{}")
        hits.append((req.url.path.split("/")[3], json.loads(req.content)["model_id"]))
        return httpx.Response(200, content=b"\x01\x00" * 800)

    async def speak(tts, voice, text="नमस्ते माँ।"):
        async def chunks():
            yield text

        return b"".join([b async for b in tts.stream(chunks(), "hi-IN", voice, session="test")])

    tts = eleven.ElevenTTS()
    tts.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    for v in ("son", "daughter", "son", "daughter", None, "rahul_hi_conversational"):
        asyncio.run(speak(tts, v))
    george, alice = eleven.GEORGE, eleven.ALICE
    assert hits == [(george, "eleven_v3"), (alice, "eleven_v3")], hits  # repeats are cache hits
    asyncio.run(speak(tts, "AAAAAAAAAAAAAAAAAAA1"))  # a raw voice id still works
    assert hits[-1] == ("AAAAAAAAAAAAAAAAAAA1", "eleven_flash_v2_5")
    assert tts.acks("hi-IN", "daughter")[-1] == "देखती हूँ" and tts.acks("hi-IN", "son")[-1] == "देखता हूँ"
    os.environ["ELEVENLABS_VOICE_SON"] = "eric"
    assert eleven.ElevenTTS().resolve("son") == "eric"
    # Sarvam: son -> rahul (pace 0.9, temp 0.3), daughter -> kavya (pace 1.0); ElevenLabs names map back to the son
    sv = sarvam.SarvamTTS()
    assert [sv.resolve(v) for v in ("son", "daughter", None, george, "george", "shubh")] == [
        "rahul_hi_conversational",
        "kavya_hi_conversational",
        "rahul_hi_conversational",
        "rahul_hi_conversational",
        "rahul_hi_conversational",
        "shubh",
    ]
    assert sv.cache_key("rahul_hi_conversational") != sv.cache_key("kavya_hi_conversational")
    # every ElevenLabs key dead: the daughter clause is spoken by Sarvam's daughter voice
    used = []

    class FakeSarvam(vc.ClauseTTS):
        name, voice = "sarvam-fake", "rahul_hi_conversational"

        def resolve(self, v):
            return "kavya_hi_conversational" if v == "daughter" else self.voice

        async def _api(self, text, lang, voice):
            used.append(voice)
            yield b"\x02\x00" * 800

    os.environ["ELEVENLABS_API_KEYS"] = "k-dead"
    tts = eleven.ElevenTTS()
    tts.http, tts.fallback = httpx.AsyncClient(transport=httpx.MockTransport(handler)), FakeSarvam()
    asyncio.run(speak(tts, "daughter", "दूसरी बात।"))
    asyncio.run(speak(tts, "son", "दूसरी बात।"))
    assert used == ["kavya_hi_conversational", "rahul_hi_conversational"], used
    for k in ("ELEVENLABS_API_KEYS", "TTS_FALLBACK", "ELEVENLABS_VOICE_SON"):
        os.environ.pop(k, None)
    os.environ.update(saved)


def test_listen_windows():
    """Pixel r3: (1) in a window opened by Maga's question the assistant's name is dropped from the keyterms, so
    'मॉल।' isn't pulled to 'मगा।'; (2) a new listen id drops audio still pending from the old listen, so a
    previous 'नहीं' is never merged into her next sentence."""
    import voice.sarvam as sv
    from core.contracts import Transcript  # noqa: F401

    sv.PAIR_WAIT = 0.2
    opened = []

    @asynccontextmanager
    async def connect(mode, **kw):
        terms = json.loads(kw.get("keyterms") or "[]")
        opened.append((mode, terms))
        biased = any("मगा" in t or "Maga" in t for t in terms)
        word = "मगा।" if biased else "मॉल।"
        n = sum(1 for m, _ in opened if m == mode)
        if script.get("stale") and n == 1:  # the first pair: she said 'नहीं', no final before the window closed
            ev = [_ev("transcript.partial", 0, "नहीं")] if mode == "codemix" else []
        else:
            ev = [_ev("transcript.final", 0, script.get("text", word) if mode == "codemix" else "en")]
        yield FakeWS(ev)

    async def run(listen, gap_switch=None, terms=None):
        stt = _fake_stt({})
        stt.client = NS(speech_to_text_realtime_streaming=NS(connect=connect))
        cur = {"lid": "l1"}

        async def audio():
            yield _tone(100)
            await asyncio.sleep(0.3)
            if gap_switch:
                cur["lid"] = "l2"  # backend opened a new listen
                yield _tone(100)
                await asyncio.sleep(0.3)

        lf = (lambda: (cur["lid"], listen)) if listen is not None else None
        return [t.text async for t in stt.stream(audio(), "hi-IN", session="test", keyterms=terms, listen=lf) if t.final]

    script = {}
    names = ["Maga", "Hey Maga", "मगा", "नमस्ते मगा", "Ravi", "Mall", "मॉल", "शरत सिटी"]
    assert asyncio.run(run(True, terms=names)) == ["मॉल।"]  # a reply window: no name bias
    assert asyncio.run(run(False, terms=names)) == ["मगा।"]  # a tap-to-talk window keeps the name (fake bias)
    assert any(t == ["Ravi", "Mall", "मॉल", "शरत सिटी"] for _, t in opened)
    opened.clear()
    script.update(stale=True, text="कल रात की ली थी।")
    assert asyncio.run(run(False, gap_switch=True)) == ["कल रात की ली थी।"], "the stale 'नहीं' must not merge in"


def test_v3_tone():
    """eleven_v3 with situational tone: the classifier table, the tag prefix (never in the flash text), the v3 ->
    flash fallback on an error and on a slow first byte (not cached as v3), and cache keys per model and tone."""
    import os
    import tempfile
    from pathlib import Path

    import httpx

    import voice.common as vc
    from voice import eleven
    from voice.common import tone_for

    cases = {
        "[calm, reassuring, slow]": ["माँ, घबराइए मत, मैं यहीं हूँ।", "Stay calm, is it chest pain?"],
        "[gently]": ["माँ, रात की दवाई का समय हो गया।", "Maa, it's time for your medicine."],
        "[serious, firm but kind]": ["ये मैसेज धोखा लग रहा है।", "This looks like a scam message."],
        "[softly, apologetic]": ["माफ़ कीजिए माँ, यह मुझसे नहीं हो पाया।", "Sorry Maa, that didn't work."],
        "[cheerfully]": ["गाड़ी आ रही है, दस मिनट में पहुँचेगी।", "Your cab is on the way."],
        "[warmly, happy]": ["बहुत अच्छा माँ, मैंने लिख लिया।", "Well done, Maa."],
        "[warmly, curious]": ["क्या मैं रवि को फ़ोन लगा दूँ?", "Shall I call Ravi?"],
        "[warmly]": ["नमस्ते माँ, मैं मगा हूँ।", "Good morning, Maa."],
    }
    for tag, lines in cases.items():
        for line in lines:
            assert tone_for(line) == tag, (line, tone_for(line), tag)

    vc.CACHE = Path(tempfile.mkdtemp())
    saved = {
        k: os.environ.pop(k)
        for k in ("ELEVENLABS_API_KEY", "ELEVENLABS_API_KEYS", "ELEVENLABS_MODEL", "ELEVENLABS_VOICE_SON", "ELEVENLABS_VOICE_ID")
        if k in os.environ
    }
    os.environ.update({"ELEVENLABS_API_KEYS": "k", "TTS_FALLBACK": "none"})
    sent, mode = [], {"v3": "ok"}

    async def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        sent.append((body["model_id"], body["text"], "speed" in body["voice_settings"]))
        if body["model_id"] == "eleven_v3" and mode["v3"] == "error":
            return httpx.Response(500, content=b'{"detail":"boom"}')
        if body["model_id"] == "eleven_v3" and mode["v3"] == "slow":
            await asyncio.sleep(0.5)
        return httpx.Response(200, content=b"\x01\x00" * 800)

    async def speak(tts, text):
        async def chunks():
            yield text

        return b"".join([b async for b in tts.stream(chunks(), "hi-IN", "son", session="test")])

    tts = eleven.ElevenTTS()
    tts.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    asyncio.run(speak(tts, "माँ, घबराइए मत। मैं यहीं हूँ।"))
    assert sent == [
        ("eleven_v3", "[calm, reassuring, slow] माँ, घबराइए मत।", False),  # tag on v3, no speed,
        ("eleven_v3", "[calm, reassuring, slow] मैं यहीं हूँ।", False),
    ], sent  # carried to the 2nd clause
    sent.clear()
    asyncio.run(speak(tts, "मैं यहीं हूँ।"))  # same text, another tone ([warmly]): a separate cache entry
    assert sent == [("eleven_v3", "[warmly] मैं यहीं हूँ।", False)], sent
    sent.clear()
    mode["v3"] = "error"
    assert asyncio.run(speak(tts, "नई बात।"))
    assert sent == [("eleven_v3", "[warmly] नई बात।", False), ("eleven_flash_v2_5", "नई बात।", True)], sent
    sent.clear()
    mode["v3"] = "slow"
    eleven.V3_FIRST_BYTE_S = 0.2
    asyncio.run(speak(tts, "नई बात।"))  # the flash audio wasn't cached as v3: v3 is asked again
    assert [m for m, *_ in sent] == ["eleven_v3", "eleven_flash_v2_5"], sent
    eleven.V3_FIRST_BYTE_S = 2.0
    for k in ("ELEVENLABS_API_KEYS", "TTS_FALLBACK"):
        os.environ.pop(k, None)
    os.environ.update(saved)


def test():
    # first clause goes out at the first comma; later ones wait for sentence ends
    assert asyncio.run(_clauses(["हाँ माँ, ", "रवि का फ़ोन ", "आया था। ", "वो कल आएगा, शाम को, ", "पक्का।"])) == [
        "हाँ माँ,",
        "रवि का फ़ोन आया था।",
        "वो कल आएगा, शाम को, पक्का।",
    ]
    # "Dr. Sharma" and "2.5" are not sentence ends; a period split across chunks waits for the next char
    assert asyncio.run(_clauses(["Dr", ". Sharma ne 2", ".5 mg bola. Theek", " hai?"])) == ["Dr. Sharma ne 2.5 mg bola.", "Theek hai?"]
    assert cut("abc", True) is None
    assert asyncio.run(_clauses(["बिना किसी विराम के " * 20])) and len(asyncio.run(_clauses(["क " * 200]))) >= 2
    assert ends_with_filler("प्रिया से कहना कि और।") and ends_with_filler("प्रिया से कहना कि और") and ends_with_filler("ravi ko bolo toh...")
    assert not ends_with_filler("दूध ले आए।") and not ends_with_filler("")
    assert peak(b"\x00\x80" + b"\xff\x7f") == 32768 and peak(b"") == 0
    # per-turn language from the codemix caption (docs/decisions.md #35)
    assert detect_lang("Please call Ravi and tell him I have taken my medicine.", "auto") == "en-IN"
    assert detect_lang("D. R. Sharma के साथ मेरी appointment कब है?", "auto") == "hi-IN"
    assert detect_lang("रवि को phone लगाओ।", "hi-IN") == "hi-IN" and detect_lang("Please रवि को call करो", "auto") == "hi-IN"
    assert detect_lang("What time is my appointment with Dr. Sharma tomorrow?", "hi-IN") == "en-IN"
    # loanwords and digits -> Devanagari (Hindi only)
    assert normalize_for_tts("आपके phone पर OTP आया, WhatsApp पर YouTube video भेजो") == "आपके फ़ोन पर ओटीपी आया, व्हाट्सऐप पर यूट्यूब वीडियो भेजो"
    assert normalize_for_tts("Metformin 500 mg, Dr. Sharma, 2.5 गोली") == "मेटफॉर्मिन पाँच सौ एमजी, डॉक्टर Sharma, दो दशमलव पाँच गोली"
    assert normalize_for_tts("नंबर 9840950950 है") == "नंबर नौ आठ चार शून्य नौ पाँच शून्य नौ पाँच शून्य है"
    assert hindi_number(1999) == "एक हज़ार नौ सौ निन्यानबे" and hindi_number(250000) == "दो लाख पचास हज़ार"
    assert normalize_for_tts("1,500 रुपये") == "एक हज़ार पाँच सौ रुपये" and normalize_for_tts("call me", "en-IN") == "call me"
    assert normalize_for_tts("Shopping बंद") == "Shopping बंद"  # only whole words ("shop" isn't "sho+pping")
    assert normalize_for_tts("लगभग ₹140-190 लगेंगे।") == "लगभग एक सौ चालीस से एक सौ नब्बे रुपये लगेंगे।"
    assert normalize_for_tts("Rs. 1,250 बाकी") == "एक हज़ार दो सौ पचास रुपये बाकी"
    assert normalize_for_tts("2-3 दिन") == "दो से तीन दिन" and normalize_for_tts("डोलो 650") == "डोलो छह सौ पचास"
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
    test_caption()
    print("caption checks ok")
    test_sessions()
    print("session checks ok")
    test_barge_in()
    print("barge-in check ok")
    test_eleven_keys()
    print("elevenlabs key failover check ok")
    test_voice_per_parent()
    print("voice per parent check ok")
    test_listen_windows()
    print("listen window checks ok")
    test_v3_tone()
    print("v3 tone checks ok")
