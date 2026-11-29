"""AWS fallback: Polly speaks Hindi (Kajal, neural, bilingual hi-IN/en-IN; Polly has no male Hindi voice).
Used per clause when Sarvam TTS fails (TTS_FALLBACK=aws, the default) or as TTS_PROVIDER=aws.
Note: our AWS creds are temporary STS keys, so this fallback dies when they expire."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator

from .common import ClauseTTS


class PollyTTS(ClauseTTS):
    name, model = "polly", "neural"

    def __init__(self):
        import boto3

        self.polly = boto3.client("polly", region_name=os.environ.get("AWS_REGION") or "us-west-2")
        self.voice = os.environ.get("POLLY_VOICE", "Kajal")

    def resolve(self, voice: str | None) -> str:
        return self.voice  # Polly has one Hindi voice (Kajal) for son and daughter alike

    async def _api(self, text: str, lang: str, voice: str) -> AsyncIterator[bytes]:
        def call():
            r = self.polly.synthesize_speech(
                Text=text,
                VoiceId=voice,
                Engine="neural",
                OutputFormat="pcm",
                SampleRate="16000",
                LanguageCode=lang if lang in ("hi-IN", "en-IN") else "hi-IN",
            )
            return r["AudioStream"].read()  # ponytail: whole clause at once; clauses are short (~0.3 s to synth)

        yield await asyncio.to_thread(call)


AwsTTS = PollyTTS
