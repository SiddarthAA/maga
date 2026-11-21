"""Voice layer: streaming STT and TTS behind core.contracts, provider picked by .env.

    from voice import make_stt, make_tts
    stt, tts = make_stt(), make_tts()
    async for t in stt.stream(pcm_chunks, "hi-IN", session=sid, keyterms=["Ravi", "Metformin"]):
        ...  # t.final == False: caption t.text;  t.final: Turn(text=t.english, native=t.text)
    async for pcm in tts.stream(llm_text_chunks, "hi-IN", None, session=sid):
        ...  # 16 kHz mono s16le, send as binary frames
    pcm = await tts.ack("hi-IN")   # instant 'haan maa' while the brain thinks (call await tts.warm() at startup)
"""
import os


def make_stt():
    p = os.environ.get("STT_PROVIDER", "sarvam")
    if p == "sarvam":
        from .sarvam import SarvamSTT
        return SarvamSTT()
    if p == "openai":
        from .openai_stt import OpenAISTT
        return OpenAISTT()
    raise ValueError(f"unknown STT_PROVIDER {p!r}")


def make_tts():
    p = os.environ.get("TTS_PROVIDER", "sarvam")
    if p == "sarvam":
        from .sarvam import SarvamTTS
        return SarvamTTS()
    if p == "aws":
        from .aws import AwsTTS
        return AwsTTS()
    if p == "elevenlabs":
        from .eleven import ElevenTTS
        return ElevenTTS()
    raise ValueError(f"unknown TTS_PROVIDER {p!r}")
