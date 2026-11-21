# Backend notes (`server/api/`)

## Layout

| File | What |
|---|---|
| `app.py` | FastAPI app: REST CRUD under `/v1/tenants/{tenant}/...`, `/healthz`, the `/v1/session` WebSocket, the memory hook (people/routines into `engine.write`) |
| `store.py` | stdlib `sqlite3` at `server/data/maga.db`, schema, idempotent seed (tenant `maga`, `amma`, `ravi`, 4 people, 4 routines, settings) |
| `session.py` | The orchestrator: STT -> Turn -> (guard ∥ context) -> brain -> TTS, tools, confirm, alerts, barge-in, guardian notifications, episode write-back |
| `stubs.py` | Stub STT/TTS/brain/guard/engine and `load()`: real factory per vertical, stub on import/init failure. `MAGA_STUBS=all` (or `stt,brain`) forces stubs |
| `probe.py` | One turn against a running server, prints frames and client-side ttfa |

## Behaviour worth knowing

- One `stt.stream` per utterance; the audio iterator ends on `end_of_speech`. If STT returns after self-endpointing, the next stream reads the same queue.
- `say.text` is the full reply so far in the turn (replace, don't append).
- On a `ToolCall` the current TTS segment finishes first (so "calling Ravi" is heard before the dialer opens), then the tool runs, then `brain.tool_result`.
- `confirm`: the backend speaks the question, then sends the `confirm` frame; 60 s timeout. Device tools: 20 s (camera 60 s).
- Guard `emergency` on her speech -> critical alert immediately (not waiting for the model); a later `alert_family` in the same turn is deduped.
- Notifications: guard with `source="notification"`; scam -> critical alert, suspicious -> attention alert; both speak a canned calm warning (Hindi/English), queued after any answer in progress.
- Parental controls: each turn's ContextPack gets a `settings` item (allowed apps, spend limit); `open_app` outside `allowed_apps` is refused server-side.
- Episodes: the conversation so far is written as `kind="episode"` after 90 s of quiet, or on disconnect.
- Seed: `server/data/seed.local.json` (gitignored) replaces any of `users/people/routines/settings`; a content change wipes and reseeds the tenant's rows on the next start.
- Photos: `GET /v1/tenants/{t}/photos[?person=]` serves `server/data/family/photos/<Person>/`, else committed scenery placeholders in `server/api/placeholder_photos/`.
- Alerts: every alert goes through `store.add_alert` (DB for the app's `?since=` poll, plus Telegram `sendMessage` when `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID` are set).
- Acks: if the brain has produced no text `ACK_AFTER_MS` (800) after the final, voice's cached "हाँ माँ" plays (logged as stage `ack`).
- ttfa starts at her last voiced mic frame (peak >= 800, same threshold as voice), else the `end_of_speech` hint, else the final.
- `highlight` waits for the app's tool_result (her tap), 30 s timeout; brain's instruct loop depends on it.
- Failures fail soft: guard error -> safe, context error -> empty pack, brain error -> spoken "please say that again", STT error -> restart after 0.5 s.

## Measured

| What | Number | How |
|---|---|---|
| ttfa, all stubs, server-side (`bench/logs` stage `ttfa`) | 0.6-2.3 ms (5 runs) | `uv run python -m api.probe` x5 against uvicorn on localhost |
| ttfa, all stubs, client-side | 1.0-4.4 ms | same runs, probe's own clock |
| ttfa, real context engine + other stubs, server-side | 2.6-5.7 ms (3 runs); context retrieve 0.2-0.3 ms in-engine, 0.6-1.1 ms with the thread hop | same probe |

| ttfa, ALL REAL (Sarvam STT/TTS, OpenAI gpt-5.4-mini, context engine), warm turn | 1.92 s from her last voiced frame: stt_final 849 ms (endpoint 604, STT_SILENCE_MS=1000) + context 2 ms + brain first text 745 ms + TTS first byte 257 ms | probe with a Sarvam-synthesized clip "रवि को फ़ोन लगाओ", reply "रवि को phone लगा रहा हूँ, अम्मा।" then call_contact |
| ttfa, all real, first turn after startup | 4.39 s (OpenAI cold connect: brain first text 2.1 s) | same |

The stub rows are the orchestrator's own overhead; real ttfa will be STT final + max(guard, context) + LLM first token + TTS first byte.
