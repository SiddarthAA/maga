# Latency of real voice turns, stage by stage

Medians over every turn the backend logged from 21 to 29 Nov 2026 (real Hindi and English turns on a Pixel and the emulator, plus test runs), read from the backend's latency log. `latency_stages.jsonl` is a text-free extract of that log (timings, stage, model, provider only); rerun with `python3 -I bench/results/latency_stages.py`.

| stage | median ms | n |
|---|---:|---:|
| endpoint (silence detected) | 980.0 | 707 |
| speech-to-text final | 96.1 | 707 |
| guard | 0.2 | 719 |
| context engine | 6.7 | 969 |
| LLM first token (fast model) | 787.8 | 1567 |
| TTS first byte, ElevenLabs | 219.9 | 628 |
| TTS first byte, Sarvam | 318.0 | 208 |
| end to end (ttfa) | 1,792.4 | 637 |

processing once her speech has ended (stt + guard + context + llm + ElevenLabs tts): 1,111 ms
end to end from her last voiced frame (includes the ~1 s silence window): 1,792 ms

**How to read it.** Maga needs about **1.1 s of work** once her speech has ended: final transcript, safety guard, memory read, the model's first token, the voice's first audio. **From her last voiced frame, the median reply starts after 1.8 s**, because the endpointing waits for a short silence (`STT_SILENCE_MS=1000`) before deciding she has finished. A controlled run of the same pipeline is in [ttfa.md](ttfa.md) (1.7 s warm p50).

The fast model in this log is a mix of `gpt-5.4-mini` (most turns) and `gpt-5.6-sol` (from 22 Nov); the TTS row counts only real network calls (rows under 5 ms are cached, pre-made lines).
