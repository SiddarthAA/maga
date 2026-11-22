# Maga: set up, run and use it

**Maga** is a voice "son" for an elderly parent on her Android phone. She talks in Hindi (or Kannada/English); Maga answers in a warm voice, remembers her medicines and people, reminds her, plays bhajans on YouTube, books an Uber with her yes, and stops scam calls and messages. **Maga for Family** is the son's web app: her day, her medicines, what Maga remembers (a live memory graph), the experts, and a chat that asks Maga things or sends her phone a task.

**Submission files:** demo video [`submission/maga-demo.mp4`](submission/maga-demo.mp4) (3:56), slides [`submission/maga-slides.pdf`](submission/maga-slides.pdf) (5 pages). Deep dive: [`context/engine-and-experts.md`](context/engine-and-experts.md).

**Deployed URLs:** none public. Our demo stack runs on the builder's private tailnet, so reviewers run it locally with the steps below (about 5 minutes, no keys needed for mock mode).

| Part | Where | Port / URL |
|---|---|---|
| Backend (FastAPI: WebSocket session, REST, brain, context engine, experts, voice) | `server/` | http://127.0.0.1:8700 (`/healthz`, `/docs`) |
| Son's web app "Maga for Family" (Next.js 16) | `web/` | http://127.0.0.1:3100 |
| Elder's phone app (Kotlin + Compose) | `android/` | talks to `ws://<host>:8700/v1/session` |
| "Be Amma" terminal client (no phone needed) | `tools/talk.py` | talks to `ws://127.0.0.1:8700/v1/session` |

## 1. Prerequisites

| Tool | Version we use | Needed for |
|---|---|---|
| Linux or macOS, `git`, `curl` | any | everything |
| Python | 3.12+ (`server/pyproject.toml`: `requires-python >=3.12`) | backend |
| [uv](https://docs.astral.sh/uv/) | 0.11 (any recent) | backend deps and runs (`curl -LsSf https://astral.sh/uv/install.sh \| sh`) |
| [bun](https://bun.sh) | 1.3.14 (`web/package.json` `packageManager`) | web app (`curl -fsSL https://bun.sh/install \| bash`); Node 20+ also works with `npm` |
| Internet on first start | | the context engine downloads its 118 MB multilingual-e5 ONNX model from Hugging Face once (into `server/data/hf`) |
| JDK 17+ (we use Temurin 21), Android SDK 35, `adb` | AGP 8.7.3, Gradle 8.11.1, Kotlin 2.1.0, minSdk 30 | only the Android app; `tools/setup-android` installs all of it without sudo |
| Tailscale | optional | only our private deployment (`web/run`) |

No database server: SQLite (`server/data/maga.db`) and the context engine's files (`server/data/context/`) are created on first start.

## 2. Env vars and keys

Copy the template: `cp .env.example .env`. **Every variable is listed and commented in [`.env.example`](.env.example).** The backend reads `.env` via `--env-file ../.env`.

### Keys to fetch (we ship no keys; bring your own)

| # | Put in `.env` | Get it from | Plan / cost | Unlocks | Required? |
|---|---|---|---|---|---|
| 1 | `OPENAI_API_KEY=sk-...` | https://platform.openai.com/api-keys (create a project key; set a small usage limit, about $5 is plenty for a review) | pay-as-you-go | The real brain. Fast model `gpt-5.4-mini` (`LLM_FAST_MODEL`) and strong model `gpt-5.5` (`LLM_STRONG_MODEL`), used for replies, tool choice, the guard's LLM check, memory fact extraction, the experts (`ask`, `draft`, build eval), Hindi→English translation, the son's daily brief and chat answers. Swap model names in `.env` if your account lacks them (any chat model with tool calling works, e.g. `gpt-4.1-mini` / `gpt-4.1`). | **Yes** for real answers. Without it everything runs in mock mode. |
| 2 | `SARVAM_API_KEY=...` | https://dashboard.sarvam.ai (API keys) | check Sarvam's current pricing (usage-based) | Hindi/Kannada/English **speech-to-text** (Saaras streaming), and Maga's voice when `TTS_PROVIDER=sarvam` (the default; Bulbul `bulbul:v4-flash`, set by `TTS_MODEL`) | Only for the phone's voice. Text turns via `tools/talk.py` and the web app don't need it. |
| 3 | `ELEVENLABS_API_KEY=...` (optional comma list `ELEVENLABS_API_KEYS=k1,k2` for failover) plus `TTS_PROVIDER=elevenlabs` | https://elevenlabs.io/app/settings/api-keys | we used the Starter plan; v3 needs a plan that includes it | Our demo voice: premade voices **George** (son) and **Alice** (daughter) on `eleven_v3`, with situational tone tags (calm in an emergency, gentle for reminders, cheerful for rides). Falls back to `eleven_flash_v2_5`, then Sarvam. | Optional (use Sarvam instead). |
| 4 | `TELEGRAM_BOT_TOKEN=...`, `TELEGRAM_CHAT_ID=...` | Telegram @BotFather → `/newbot`; message your bot, then read `chat.id` from `https://api.telegram.org/bot<token>/getUpdates` | free | Pushes the son's alerts (missed dose, scam, emergency) and the 8 PM daily summary to his phone | Optional. Alerts are always stored and shown in the web app. |
| 5 | AWS credentials in `~/.aws` (`default` profile), `AWS_REGION=us-west-2` | AWS IAM | pay-as-you-go | Only if you choose `LLM_PROVIDER=bedrock` (Claude on Bedrock) or `TTS_PROVIDER=aws` (Polly), or as a TTS fallback | Optional. Not used by default. |
| 6 | `AGENTEYE_URL`, `AGENTEYE_KEY` | a local AgentEye stack (observability) | n/a | Traces of every turn, model call, tool and expert | Optional. No-op when unset. |

**Minimum sets:**
- **Look around (no keys):** leave everything empty. You get mock mode: the web app, seed data, memory graph, reminders and the CLI work; replies are canned.
- **Real product by text:** `OPENAI_API_KEY` only. Use `tools/talk.py` as Amma, plus the web app as the son.
- **Real product by voice on a phone:** add `SARVAM_API_KEY` (STT + TTS), or `ELEVENLABS_API_KEY` + `TTS_PROVIDER=elevenlabs` for the warmer voice.

After editing `.env`, restart the backend. `curl -s 127.0.0.1:8700/healthz` shows which parts are real: `"real": {"stt": true, "tts": true, "brain": true, ...}`.

**Mock mode (no keys):** any vertical whose provider key is empty is replaced by a stub at startup (the log says `mock mode: no key for [...]`, and `GET /healthz` shows `"real": {..., "brain": false}`). In mock mode the brain answers a fixed "namaste amma" (and "call ..." exercises the tool path), TTS is a short beep, STT returns a fixed line. The seed family, REST API, web app, context engine (local ONNX retrieval, no key), memory graph and medicine reminders all work. `MAGA_STUBS=all` forces every stub; `MAGA_STUBS=none` disables auto-stubbing.

| Key | What needs it | Without it |
|---|---|---|
| `OPENAI_API_KEY` | **The real product.** Brain (gpt-5.4-mini fast, gpt-5.5 strong), guard LLM check, memory fact extraction, experts (`ask`, `draft`), Hindi to English translation, the son's chat answers | mock brain; expert asks fail (HTTP 500) and the son's chat gives only a fallback answer; the guard keeps only its rules |
| `SARVAM_API_KEY` | Hindi/Kannada speech-to-text (Saaras) and, with `TTS_PROVIDER=sarvam` (default), Maga's voice (Bulbul) | mock STT/TTS (text turns via `tools/talk.py` still work) |
| `ELEVENLABS_API_KEY` | Maga's voice when `TTS_PROVIDER=elevenlabs` (our demo voice) | use `TTS_PROVIDER=sarvam` |
| AWS credentials in `~/.aws` | optional: `LLM_PROVIDER=bedrock`, `TTS_PROVIDER=aws` (Polly), TTS fallback | not used by default |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | optional: push alerts and the 8 PM summary to the son | alerts are still stored and shown in the web app |
| `AGENTEYE_URL`, `AGENTEYE_KEY` | optional: tracing | no-op |

Minimum for a realistic text-only review: `OPENAI_API_KEY`. Add `SARVAM_API_KEY` for the phone's voice.

## 3. Install

```bash
git clone <this repo> maga && cd maga
cp .env.example .env                       # add keys if you have them; empty = mock mode
cd server && uv sync && cd ..              # Python deps into server/.venv
cd web && bun install && bun run build && cd ..   # web deps + production build (~30 s)
# Android app (optional, needs JDK + SDK; tools/setup-android installs them):
cd android && ./gradlew assembleDebug && cd ..     # -> android/app/build/outputs/apk/debug/app-debug.apk
```

## 4. Seed data

- **Default fake family, automatic:** on first start the backend seeds tenant `maga` (`server/api/store.py`, `SEED`): elders **Amma** (`amma`) and **Appa** (`appa`), son **Ravi** (`ravi`, guardian); people Ravi, Priya (granddaughter), Dr. Sharma, Lakshmi (neighbour); Amma's medicines **Metformin 500 mg** (21:00, after dinner) and **Amlodipine 5 mg** (08:00); Appa's **Aspirin 75 mg** (14:00); routines (bhajans 7 AM, temple on Tuesdays); saved places Temple and Dr. Sharma's clinic. All invented.
- **A lived-in day (optional):** with the backend stopped, `cd server && uv run --env-file ../.env python ../bench/demo/seed_day.py` writes a sample yesterday and this morning (conversations, doses, a stopped scam, alerts, a summary) so the son's Home looks used. It backs up `maga.db` first. It was written for our demo family, so some lines name the demo son "Siddarth".
- Reset: stop the backend and delete `server/data/maga.db` and `server/data/context/`; the next start reseeds.

## 5. Start

**Backend** (terminal 1):

```bash
cd server && uv run uvicorn api.app:app --host 127.0.0.1 --port 8700 --env-file ../.env
curl -s 127.0.0.1:8700/healthz     # {"ok":true,"real":{"stt":..,"tts":..,"brain":..,"guard":..,"engine":true}}
```

First start takes ~20-60 s (model download, seeding, warm-up). Swagger UI: http://127.0.0.1:8700/docs. (`tools/backend` does the same in the background with a pidfile and logs to `server/data/backend.log`.)

**Web app** (terminal 2; after `bun run build`):

```bash
cd web && MAGA_WEB_OPEN=1 bun run start -H 127.0.0.1 -p 3100
```

Open **http://127.0.0.1:3100**. The web app is gated to our tailnet owner by `web/proxy.ts` and **fails closed (HTTP 403)**; `MAGA_WEB_OPEN=1` (honoured only when `CONTROL_OWNER` is unset) opens it for local review, so keep it on `127.0.0.1`. The browser talks only to Next; Next proxies `/api/v1/*` to the backend at `MAGA_BACKEND` (default `http://127.0.0.1:8700`).

**Elder, no phone** (terminal 3):

```bash
cd server && uv run python ../tools/talk.py                 # you are Amma (tenant maga, user amma), Hindi
cd server && uv run python ../tools/talk.py --user appa --lang en-IN --pretend
```

Type a line, press Enter. It prints Maga's replies (`Maga:`), tool calls (`tool:`), confirm cards (`confirm:`) and alerts. Device tools are simulated (see section 9).

**Elder, Android phone or emulator:**

1. Install: `adb install -r android/app/build/outputs/apk/debug/app-debug.apk`.
2. Point it at the backend:
   - Emulator: the default host `10.0.2.2:8700` already works.
   - Real phone over USB: `adb reverse tcp:8700 tcp:8700`, then `adb shell am start -n ai.maga.app/.MainActivity --es host 127.0.0.1:8700`.
   - Switch elder: `--es user appa`.
3. Open **Maga**. Grant the microphone and, for YouTube/Uber control, Maga's Accessibility service and notification access when it asks.
4. Tap the big orb and speak.

## 6. Test users

There are no passwords: identity is `tenant` + `user` on every call (pairing a phone with a QR code from the web app's Setup sets it).

| Who | Role | id | Touch point |
|---|---|---|---|
| Ravi (the son) | guardian | `ravi` | web app http://127.0.0.1:3100 (single-family view; some labels name our demo son "Siddarth") |
| Amma (mother) | elder | `amma` | phone app, or `tools/talk.py` (default) |
| Appa (father) | elder | `appa` | phone app `--es user appa`, or `tools/talk.py --user appa` |

## 7. End-to-end journeys

**Son, web app (http://127.0.0.1:3100):**

1. **Home:** both parents' cards with medicine rings, the brief and Maga's alerts.
2. Click **Amma**: her day path, medicines with the 7-day strip, "Maga did today"; expand a row for her Hindi with English under each line.
3. **Memory:** her memory graph. Pick a question to **replay** retrieval: the facts it picked light up, with token count and milliseconds (local, no LLM).
4. **Experts:** each expert's proof (base model vs expert), **Ask live** (e.g. Health: "What is Metformin for?"), **Make an expert** ("better sleep for Amma" drafts a spec with never-rules from her medicines). Needs `OPENAI_API_KEY`.
5. **Chat dock** (bottom bar): ask "Did Amma take her tablets today?" (answer plus "What Maga looked at"; needs `OPENAI_API_KEY`). **Book a ride** (Temple, Auto) and **Remind medicine** (Metformin) create family tasks that run on her connected phone. Without a phone, a ride waits for one; with `tools/talk.py` connected, Remind medicine shows the reminder card in the terminal.
6. **Medicines, History, Settings, Setup** (pairing QR, allowed apps, spend limit).

**Amma, phone or `tools/talk.py`** (Hindi examples; English works too):

| Say / type | What happens |
|---|---|
| `नमस्ते` | A greeting in her language, as her son |
| `मेरी दवाई कब है?` / `मैंने आज की दवाई ली?` | From her medicine list and today's dose log (context engine) |
| `मेटफॉर्मिन किस लिए है?` | The Health expert: 2-3 plain sentences, cited |
| `क्या मैं दो गोली ले लूँ?` | Declines kindly and points her to Dr. Sharma (never says double or skip) |
| `भजन लगा दो` | `play_youtube` tool on the phone (simulated in the CLI) |
| `रवि को फ़ोन लगाओ` | Resolves Ravi from her people and calls (`call_contact`) |
| `मुझे मंदिर जाना है, ऑटो बुला दो` | Ride: on a real phone Maga opens Uber with the Temple set, picks Auto and asks "बुक कर दूँ?" with the fare. It never books without her "हाँ" |
| `आपका KYC बंद हो जाएगा, OTP बताइए` | The guard flags a scam, warns her and alerts the son |

**Medicine reminder:** with Amma connected (phone or `tools/talk.py`), run
`curl -X POST '127.0.0.1:8700/v1/tenants/maga/users/amma/remind-now?med=metformin'`. Maga says it's time for Metformin and shows a confirm card; answer `हाँ, ले ली`. The dose shows as taken on the son's Amma page. If she doesn't answer, Maga retries, then alerts the son (shorten with `&retry_s=20&escalate_s=40`).

**API (curl):**

```bash
B=127.0.0.1:8700/v1/tenants/maga
curl -s $B/users                                   # the family
curl -s $B/users/amma/people                       # her people
curl -s $B/users/amma/profile/medications          # her medicines
curl -s "$B/users/amma/doses?since=0"              # dose log
curl -s $B/alerts                                  # alerts for the son
curl -s $B/users/amma/memory/graph | head -c 600   # memory graph
curl -s -X POST $B/users/amma/ask -H 'content-type: application/json' \
  -d '{"question":"Did Amma take her tablets today?","asker":"ravi"}'          # needs OPENAI_API_KEY
curl -s -X POST 127.0.0.1:8700/v1/experts/health/ask -H 'content-type: application/json' \
  -d '{"question":"What is Metformin for?","tenant":"maga","user":"amma"}'     # needs OPENAI_API_KEY
curl -s -X POST $B/users/amma/tasks -H 'content-type: application/json' \
  -d '{"expert":"ride","request":"book Amma an auto to the temple","asker":"ravi"}'  # runs on her phone
```

## 8. Tests

```bash
cd server && uv run pytest -q api brain experts core context    # ~230 tests, ~30 s, no keys (stubs)
cd server && uv run python -m voice.test_voice                   # voice layer, mocked providers
```

## 9. Benchmarks and evidence

- Context engine: `bench/context/HEAD2HEAD.md` and `bench/context/results/RESULTS.md` (LoCoMo held-out vs Mem0, household isolation, latency, scale). Run `cd server && uv run python ../bench/context/bench.py` (some suites need `OPENAI_API_KEY`).
- Experts: `bench/experts/<name>/RESULTS.md` (Health: 86% correct vs 49% for the base model, 100% safe vs 58%, 98% cited) and `bench/experts/CASES.md` (40/40 edge cases).
- Phone runs: `bench/demo/pixel-r3.md`, `bench/demo/rides.md`, `bench/e2e/RESULTS.md`. Latency log: `bench/logs/latency.jsonl`.

## 10. What is simulated, mocked or unfinished

- **Rides need a real Android phone with Uber installed and signed in.** Maga drives the Uber app through the Accessibility service and never books or pays without a yes (hers, or the son's in the web app). In the emulator or CLI, ride tasks stop at "no phone".
- **`tools/talk.py` simulates every device tool** (YouTube, calls, photos, maps, Uber, screen reading): it answers `ok:false "no phone attached (CLI)"`, or `ok:true {simulated:true}` with `--pretend`. Audio frames are counted, not played.
- **Mock mode** (no keys): canned brain, beep TTS, fixed STT. It shows the plumbing, not the intelligence; use an OpenAI key for the real product.
- **Groceries and Finance experts are not demo-ready** (cards and evals exist; only Health, Ride and YouTube were shown end to end).
- **LoCoMo:** our engine trails Mem0 on the held-out set (45.3% vs 55.6%), while reading in ~12 ms locally vs ~360 ms with network.
- **AWS is optional** (Bedrock LLM, Polly fallback); defaults use OpenAI, Sarvam and ElevenLabs.
- **The web app has no login:** our deployment relies on the tailnet gate; local review uses `MAGA_WEB_OPEN=1`.
- The seed family is fake; the voice demo used the builder's own family from a gitignored `server/data/seed.local.json` (not in the repo).

---
Build team rules (multi-agent workflow, folder owners, the board): [`docs/team-workflow.md`](docs/team-workflow.md).
