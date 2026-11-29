# Working on Maga

A guide for contributors and coding agents. What Maga is: [README.md](README.md). How it fits together: [docs/architecture.md](docs/architecture.md).

## Layout

| Path | What | Stack |
|---|---|---|
| `server/api/` | FastAPI app: the `/v1/session` WebSocket, REST, SQLite store, alerts, family tasks, reminders | Python 3.12, uv |
| `server/brain/` | Model gateway, rules and tool calling, the guard, the screen agent and its safety gate | |
| `server/context/` | The context engine: write path, read path, households | SQLite FTS5, numpy, scipy, ONNX |
| `server/experts/` | Expert cards (`cards/*.yaml`), build, runtime, evals | |
| `server/voice/` | Streaming speech-to-text and text-to-speech providers | |
| `server/core/` | Contracts (`contracts.py`), the latency log, AgentEye tracing | |
| `web/` | Maga for Family, the family's web app | Next.js 16, bun |
| `android/` | The elder's phone app | Kotlin, Jetpack Compose |
| `bench/` | Benchmarks, evals and their results | |
| `tools/` | `talk.py` (be Amma in a terminal), `backend` (run it in the background), `check-keys` (are the keys in .env still good?), `setup-android` | |
| `media/` | Sources of the videos (renders live in the GitHub release) | HTML, Node, ffmpeg |
| `docs/` | Setup, architecture, benchmarks, contracts, the decision log, research | |

## Run

Full guide: [docs/setup.md](docs/setup.md). The short version:

```bash
cp .env.example .env                       # empty keys = mock mode
docker compose up --build                  # web 127.0.0.1:3100, backend :8700

# or by hand
cd server && uv sync && uv run uvicorn api.app:app --host 127.0.0.1 --port 8700 --env-file ../.env
cd web && bun install && bun run build && MAGA_WEB_OPEN=1 bun run start -H 127.0.0.1 -p 3100
cd server && uv run python ../tools/talk.py # talk as Amma
```

## Pick it back up

Coming back after a break? Four steps:

1. **Check the keys:** `tools/check-keys`. It tests every key in `.env` and every gpt model `.env` names, and shows how many ElevenLabs characters are left. It never prints a key. A `FAIL` line means: get a new key, replace that line in `.env`, and run it again.
2. **Start it:** `docker compose up --build`, or `tools/backend` and `web/run` to serve the web app on the tailnet.
3. **Confirm:** `curl localhost:8700/healthz`. Under `"real"`, each provider shows `true` when it uses its key and `false` when it falls back to a stub.
4. **Talk to it:** `cd server && uv run python ../tools/talk.py`.

`.env` is the only env file. The backend and Docker Compose read it; the web app takes its few settings from the shell. These three keys make Maga real; everything else in `.env.example` is optional:

| Key | Powers | Without it | Get one |
|---|---|---|---|
| `OPENAI_API_KEY` | The brain, the guard, memory extraction, the experts, translation, the family chat | A mock brain that says "namaste amma" | [platform.openai.com/api-keys](https://platform.openai.com/api-keys) |
| `SARVAM_API_KEY` | Speech-to-text, and the voice when `TTS_PROVIDER=sarvam` | Mock speech-to-text | [dashboard.sarvam.ai](https://dashboard.sarvam.ai) |
| `ELEVENLABS_API_KEY` | The voice when `TTS_PROVIDER=elevenlabs`. A failed line, for example when the monthly quota runs out, is spoken by Sarvam instead | The Sarvam voice | [elevenlabs.io/app/settings/api-keys](https://elevenlabs.io/app/settings/api-keys) |

If a model in `.env` (`LLM_FAST_MODEL`, `LLM_STRONG_MODEL`, ...) shows as unavailable, delete that line and the code default is used (gpt-5.4-mini fast, gpt-5.5 strong).

## Test and lint

```bash
cd server && uv run pytest -q api brain experts core context    # no keys needed: providers are stubbed
cd server && uv run python -m voice.test_voice
cd server && uvx ruff check .
cd web && bun run lint
cd android && ./gradlew assembleDebug
```

Run the tests for the package you changed before you commit. Benchmarks and evals (some need keys): [docs/benchmarks.md](docs/benchmarks.md).

## Conventions

- **No secrets in git.** Keys live only in `.env` (gitignored); `.env.example` lists every variable. Never hardcode, print, log or commit a key. AWS credentials come from `~/.aws`.
- **Provider choice is config.** `.env` selects the implementation; code never assumes one provider.
- **Mock mode must keep working.** With no keys, every provider falls back to a stub (`server/api/stubs.py`) and the tests run offline. A new provider needs a stub path too.
- **Contracts first.** The WebSocket frames, tools, REST shapes and Python interfaces are in [docs/contracts.md](docs/contracts.md) and `server/core/contracts.py`. Change the contract and its callers together.
- **No claim without a bench number.** Any number in the README, docs, slides or a video needs a measured result in `bench/`, with the command to reproduce it. Report losses too.
- **Real data stays out of git.** The seed family (Amma, Appa, Ravi, Priya, Dr. Sharma, Lakshmi) is fictional. Real names, numbers and photos go in gitignored files under `server/data/`.
- **Safety gates are code, not prompts.** Anything that books, pays or sends goes through the confirmation gate in `server/brain/screen.py`; the guard's strong rules stay final. Don't route around them.
- **Hindi replies are in Devanagari**, including English loanwords (यूट्यूब, ओटीपी), so captions and speech stay consistent.
- Keep commits small, with a message that says what changed and why.
