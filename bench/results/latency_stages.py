"""Per-stage latency of real voice turns, from the backend's latency log (bench/logs/latency.jsonl, gitignored).

    python3 -I bench/results/latency_stages.py            # writes latency_stages.jsonl (a text-free extract) and prints the table

Stages, all medians over every logged turn:
  endpoint      VAD: from her last voiced frame until the server decides she has finished (silence window)
  stt_final     Sarvam: time to the final transcript once she has finished (finalize_ms)
  guard         the scam / emergency rule check
  context       the context engine read (local, no LLM)
  llm           first token from the fast model
  tts           first byte of Maga's reply audio from the TTS provider (real network calls only: rows under 5 ms are local
                cache hits for pre-made lines)
  ttfa          end to end: her last voiced frame to the first byte of Maga's reply audio
"""

import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).parent
LOG, OUT = HERE.parent / "logs" / "latency.jsonl", HERE / "latency_stages.jsonl"
KEEP = (
    "ts",
    "stage",
    "ms",
    "finalize_ms",
    "silence_ms",
    "model",
    "provider",
    "purpose",
)

if LOG.exists():  # refresh the extract from the full log (only timing fields, no text)
    rows = [json.loads(line) for line in LOG.open() if line.strip()]
    rows = [
        r
        for r in rows
        if r.get("stage")
        in ("endpoint", "stt_final", "guard", "context", "llm_first_token", "ttfa")
        or (r.get("stage") == "tts_first_byte" and r.get("ms", 0) > 5)
    ]
    OUT.write_text(
        "".join(json.dumps({k: r[k] for k in KEEP if k in r}) + "\n" for r in rows)
    )
rows = [json.loads(line) for line in OUT.open()]


def med(values):
    values = [v for v in values if v is not None]
    values = [v for v in values if v is not None]
    return f"{statistics.median(values):,.1f}" if values else "n/a"


pick = {
    "endpoint (silence detected)": [r["ms"] for r in rows if r["stage"] == "endpoint"],
    "speech-to-text final": [
        r["finalize_ms"]
        for r in rows
        if r["stage"] == "stt_final" and "finalize_ms" in r
    ],
    "guard": [r["ms"] for r in rows if r["stage"] == "guard"],
    "context engine": [r["ms"] for r in rows if r["stage"] == "context"],
    "LLM first token (fast model)": [
        r["ms"]
        for r in rows
        if r["stage"] == "llm_first_token" and r.get("purpose") == "fast"
    ],
    "TTS first byte, ElevenLabs": [
        r["ms"]
        for r in rows
        if r["stage"] == "tts_first_byte"
        and r["ms"] > 5
        and r.get("provider") == "elevenlabs"
    ],
    "TTS first byte, Sarvam": [
        r["ms"]
        for r in rows
        if r["stage"] == "tts_first_byte"
        and r["ms"] > 5
        and r.get("provider") == "sarvam"
    ],
    "end to end (ttfa)": [r["ms"] for r in rows if r["stage"] == "ttfa"],
}
print("| stage | median ms | n |\n|---|---:|---:|")
for name, values in pick.items():
    print(f"| {name} | {med(values)} | {sum(v is not None for v in values)} |")
m = {k: statistics.median([v for v in vs if v is not None]) for k, vs in pick.items()}
work = sum(
    m[k]
    for k in (
        "speech-to-text final",
        "guard",
        "context engine",
        "LLM first token (fast model)",
        "TTS first byte, ElevenLabs",
    )
)
print(
    f"\nprocessing once her speech has ended (stt + guard + context + llm + ElevenLabs tts): {work:,.0f} ms"
)
print(
    f"end to end from her last voiced frame (includes the ~1 s silence window): {m['end to end (ttfa)']:,.0f} ms"
)
sys.exit(0)
