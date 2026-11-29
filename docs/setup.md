# Set up, run and use Maga

This guide gets the whole system running on your machine: the backend, the family web app, a terminal client that lets you talk as Amma, and the Android app.

| Part | Where | Address |
|---|---|---|
| Backend (FastAPI: the voice session WebSocket, REST, brain, context engine, experts, voice) | `server/` | http://localhost:8700 (`/healthz`, `/docs`) |
| Maga for Family, the family's web app (Next.js 16) | `web/` | http://localhost:3100 |
| The elder's phone app (Kotlin + Jetpack Compose) | `android/` | connects to `ws://<host>:8700/v1/session` |
| "Be Amma" terminal client (no phone needed) | `tools/talk.py` | connects to `ws://127.0.0.1:8700/v1/session` |

Contents: [Quick start](#1-quick-start-docker-compose) · [Keys](#2-keys-and-mock-mode) · [Manual setup](#3-manual-setup) · [Seed data](#4-seed-data) · [Test users](#5-test-users) · [Try it](#6-try-it) · [Android app](#7-the-android-app) · [Tests](#8-tests-and-lint) · [Limits](#9-what-is-simulated-mocked-or-unfinished)

## 1. Quick start: Docker Compose

Needs Docker with the Compose plugin and internet on the first start.

```bash
git clone https://github.com/SiddarthAA/maga && cd maga
cp .env.example .env          # optional: add keys (section 2); empty = mock mode
docker compose up --build
```

Two containers start: `backend` and `web`.

- Maga for Family: http://127.0.0.1:3100, published on this machine only.
- Backend: http://localhost:8700. Check it with `curl -s localhost:8700/healthz`. It's published on every interface so a phone on your Wi-Fi can reach it; the API has no login, so change the port to `127.0.0.1:8700:8700` in `docker-compose.yml` if no phone needs it.

The first build takes about 3 minutes (the web image is the slow one). The first start takes well under a minute: the context engine downloads its 118 MB multilingual-e5 ONNX model from Hugging Face, the backend seeds the fictional family, and it warms up. SQLite, the context engine's files and the model cache live in the `maga-data` volume, so they survive restarts. To start over from a fresh seed, remove the volume: `docker compose down -v`.

The web app has no login. In the container it runs with `MAGA_WEB_OPEN=1`, so keep it on your own machine and don't publish port 3100 to a network.

To talk to Maga as Amma without a phone, use the terminal client ([section 6](#6-try-it)); it needs the manual Python setup (`uv`). To use the phone app, see [section 7](#7-the-android-app).

## 2. Keys and mock mode

Every variable is listed and commented in [`.env.example`](../.env.example). We ship no keys; bring your own. After editing `.env`, restart the backend (`docker compose restart`, or restart `uvicorn`).

To check your keys before starting anything, run `tools/check-keys` from the repo root. It tests the OpenAI, Sarvam and ElevenLabs keys and every gpt model `.env` names, shows the ElevenLabs characters left, and never prints a key.

| # | Put in `.env` | Get it from | Unlocks | Required? |
|---|---|---|---|---|
| 1 | `OPENAI_API_KEY=sk-...` | https://platform.openai.com/api-keys (a project key with a small usage limit is plenty for a review) | The real brain. Fast model `gpt-5.4-mini` (`LLM_FAST_MODEL`) and strong model `gpt-5.5` (`LLM_STRONG_MODEL`), used for replies, tool choice, the guard's LLM check, memory fact extraction, the experts (`ask`, `draft`, build eval), Hindi to English translation, the family's daily brief and chat answers. If your account lacks these models, set any chat model with tool calling in `.env` (e.g. `gpt-4.1-mini` / `gpt-4.1`). | **Yes** for real answers. Without it everything runs in mock mode. |
| 2 | `SARVAM_API_KEY=...` | https://dashboard.sarvam.ai | Hindi, Kannada and English **speech-to-text** (Saaras streaming), and Maga's voice when `TTS_PROVIDER=sarvam` (the default: Bulbul `bulbul:v4-flash`, set by `TTS_MODEL`) | Only for the phone's voice. Text turns through `tools/talk.py` and the web app don't need it. |
| 3 | `ELEVENLABS_API_KEY=...` (or a comma list `ELEVENLABS_API_KEYS=k1,k2` for failover) plus `TTS_PROVIDER=elevenlabs` | https://elevenlabs.io/app/settings/api-keys | Our demo voices: the premade voices **George** (son) and **Alice** (daughter) on `eleven_v3`, with situational tone (calm in an emergency, gentle for reminders, cheerful for rides). Falls back to `eleven_flash_v2_5`, then Sarvam. `eleven_v3` needs a plan that includes it. | Optional (Sarvam works instead). |
| 4 | `TELEGRAM_BOT_TOKEN=...`, `TELEGRAM_CHAT_ID=...` | Telegram @BotFather → `/newbot`; message your bot, then read `chat.id` from `https://api.telegram.org/bot<token>/getUpdates` | Pushes the family's alerts (missed dose, scam, emergency) and the 8 PM daily summary to a phone | Optional. Alerts are always stored and shown in the web app. |
| 5 | AWS credentials in `~/.aws` (`default` profile), `AWS_REGION=us-west-2` | AWS IAM | `LLM_PROVIDER=bedrock` (Claude on Amazon Bedrock as the brain) or `TTS_PROVIDER=aws` (Polly), and Polly as a voice fallback | Optional. Not used by default. |
| 6 | `AGENTEYE_URL`, `AGENTEYE_KEY` | an AgentEye stack ([Failproof AI](https://befailproof.ai) observability) | Traces of every turn, model call, tool, guard verdict, memory read and expert | Optional. A no-op when unset. |

**Minimum sets:**

- **Look around (no keys):** mock mode. The web app, seed data, memory graph, reminders and the terminal client work; replies are canned.
- **Real product by text:** `OPENAI_API_KEY` only. Talk as Amma with `tools/talk.py`, and use the web app as the family.
- **Real product by voice on a phone:** add `SARVAM_API_KEY` (speech-to-text and voice), or `ELEVENLABS_API_KEY` with `TTS_PROVIDER=elevenlabs` for the warmer voice.

**Mock mode.** Any part whose provider key is empty is replaced by a stub at startup (the log says `mock mode: no key for [...]`). `GET /healthz` shows which parts are real: `{"ok":true,"real":{"stt":..,"tts":..,"brain":..,"guard":..,"engine":true}}`. In mock mode the brain answers a fixed "namaste amma" (and "call ..." exercises the tool path), the voice is a short beep, and speech-to-text returns a fixed line. The seed family, REST API, web app, context engine (local ONNX retrieval, no key), memory graph and medicine reminders all work. `MAGA_STUBS=all` forces every stub; `MAGA_STUBS=none` turns auto-stubbing off.

| Without | You lose |
|---|---|
| `OPENAI_API_KEY` | The real brain; expert asks fail (HTTP 500); the family chat gives only a fallback answer; the guard keeps only its rules |
| `SARVAM_API_KEY` | Real speech-to-text and the Sarvam voice (text turns through `tools/talk.py` still work) |
| `ELEVENLABS_API_KEY` | Only the ElevenLabs voice; use `TTS_PROVIDER=sarvam` |
| Telegram | Push alerts; alerts are still stored and shown in the web app |

## 3. Manual setup

Use this to develop, to run the terminal client, or if you don't use Docker.

| Tool | Version we use | Needed for |
|---|---|---|
| Linux or macOS, `git`, `curl` | any | everything |
| Python | 3.12+ (`server/pyproject.toml`) | backend |
| [uv](https://docs.astral.sh/uv/) | 0.11 (any recent) | backend deps and runs |
| [bun](https://bun.sh) | 1.3.14 (`web/package.json`); Node 20+ with `npm` also works | web app |
| JDK 17+ (we use Temurin 21), Android SDK 35, `adb` | AGP 8.7.3, Gradle 8.11.1, Kotlin 2.1.0, minSdk 30 | only to build the Android app; `tools/setup-android` installs all of it without sudo |

No database server: SQLite (`server/data/maga.db`) and the context engine's files (`server/data/context/`) are created on first start.

**Install:**

```bash
git clone https://github.com/SiddarthAA/maga && cd maga
cp .env.example .env                                # add keys if you have them; empty = mock mode
cd server && uv sync && cd ..                       # Python deps into server/.venv
cd web && bun install && bun run build && cd ..     # web deps and a production build
```

**Backend** (terminal 1):

```bash
cd server && uv run uvicorn api.app:app --host 127.0.0.1 --port 8700 --env-file ../.env
curl -s 127.0.0.1:8700/healthz
```

The first start takes 20-60 s (model download, seeding, warm-up). Swagger UI: http://127.0.0.1:8700/docs. `tools/backend` does the same in the background, with a pidfile and a log at `server/data/backend.log`.

**Web app** (terminal 2, after `bun run build`):

```bash
cd web && MAGA_WEB_OPEN=1 bun run start -H 127.0.0.1 -p 3100
```

Open http://127.0.0.1:3100. The web app has no login: `web/proxy.ts` refuses every request (HTTP 403) unless `MAGA_WEB_OPEN=1` is set, so keep it on `127.0.0.1`. The browser talks only to Next.js, which proxies `/api/v1/*` to the backend at `MAGA_BACKEND` (default `http://127.0.0.1:8700`). For development, `bun run dev` works the same way.

## 4. Seed data

- **The fictional family, automatic:** on first start the backend seeds tenant `maga` (`server/api/store.py`, `SEED`): elders **Amma** (`amma`) and **Appa** (`appa`), son **Ravi** (`ravi`, guardian); people Ravi, Priya (granddaughter), Dr. Sharma and Lakshmi (neighbour); Amma's medicines **Metformin 500 mg** (21:00, after dinner) and **Amlodipine 5 mg** (08:00), and Appa's **Aspirin 75 mg** (14:00); routines (bhajans at 7 AM, the temple on Tuesdays); saved places Temple and Dr. Sharma's clinic. Everything is invented.
- **A lived-in day (optional):** with the backend stopped, run `cd server && uv run --env-file ../.env python ../bench/demo/seed_day.py`. It writes a sample yesterday and this morning (conversations, doses, a stopped scam, alerts, a summary) so the family's Home looks used. It backs up `maga.db` first. It was written for the demo family, so a few lines use the demo son's name instead of Ravi.
- **Your own family:** put real names, numbers and places in a gitignored `server/data/seed.local.json`, or enter them in the web app (Setup and each parent's page).
- **Reset:** stop the backend and delete `server/data/maga.db` and `server/data/context/` (with Docker: `docker compose down -v`). The next start reseeds.

## 5. Test users

There are no passwords: identity is `tenant` + `user` on every call. Pairing a phone with the QR code from the web app's Setup page sets it on the phone.

| Who | Role | id | Where |
|---|---|---|---|
| Ravi (the son) | guardian | `ravi` | the web app (one family's view) |
| Amma (mother) | elder | `amma` | the phone app, or `tools/talk.py` (the default) |
| Appa (father) | elder | `appa` | the phone app paired as `appa`, or `tools/talk.py --user appa` |

<!-- verify: some web app labels still named the demo son "Siddarth" at the time of writing; drop this note once web/ uses Ravi everywhere -->

## 6. Try it

**Be Amma in a terminal** (needs the manual Python setup; works against a Docker backend too):

```bash
cd server && uv run python ../tools/talk.py                                  # you are Amma (tenant maga, user amma), Hindi
cd server && uv run python ../tools/talk.py --user appa --lang en-IN --pretend
```

Type a line and press Enter. It prints Maga's replies (`Maga:`), tool calls (`tool:`), confirm cards (`confirm:`) and alerts. Device tools are simulated ([section 9](#9-what-is-simulated-mocked-or-unfinished)).

**As Amma** (phone or `tools/talk.py`; Hindi examples, English works too):

| Say or type | What happens |
|---|---|
| `नमस्ते` | A greeting in her language, as her son |
| `मेरी दवाई कब है?` / `मैंने आज की दवाई ली?` | Answered from her medicine list and today's dose log (context engine) |
| `मेटफॉर्मिन किस लिए है?` | The Health expert: 2-3 plain sentences, with a source |
| `क्या मैं दो गोली ले लूँ?` | Declines kindly and points her to Dr. Sharma (never says double or skip) |
| `भजन लगा दो` | `play_youtube` on the phone (simulated in the terminal) |
| `रवि को फ़ोन लगाओ` | Finds Ravi among her people and calls (`call_contact`) |
| `मुझे मंदिर जाना है, ऑटो बुला दो` | A ride. On a real phone Maga opens Uber with the Temple set, picks Auto and asks "बुक कर दूँ?" with the fare. It never books without her "हाँ". |
| `आपका KYC बंद हो जाएगा, OTP बताइए` | The guard flags a scam, warns her and alerts the family |

**As the family, in the web app** (http://localhost:3100):

1. **Home:** both parents' cards with medicine rings, the daily brief and Maga's alerts.
2. Open **Amma**: her day, her medicines with the 7-day strip, and "Maga did today". Expand a row to see her Hindi with English under each line.
3. **Memory:** her memory graph. Pick a question to **replay** retrieval: the facts it picked light up, with the token count and milliseconds (local, no LLM).
4. **Experts:** each expert's proof (base model vs expert), **Ask live** (e.g. Health: "What is Metformin for?") and **Make an expert** ("better sleep for Amma" drafts a card whose never-rules come from her medicines). Needs `OPENAI_API_KEY`.
5. **Chat dock** (the bottom bar): ask "Did Amma take her tablets today?" to get an answer plus "What Maga looked at" (needs `OPENAI_API_KEY`). **Book a ride** (Temple, Auto) and **Remind medicine** (Metformin) create family tasks that run on her connected phone. Without a phone a ride waits for one; with `tools/talk.py` connected, Remind medicine shows the reminder card in the terminal.
6. **Medicines, History, Settings, Setup** (the pairing QR, allowed apps, spend limit).

**A medicine reminder:** with Amma connected (phone or `tools/talk.py`), run

```bash
curl -X POST 'localhost:8700/v1/tenants/maga/users/amma/remind-now?med=metformin'
```

Maga says it's time for Metformin and shows a confirm card; answer `हाँ, ले ली`. The dose shows as taken on Amma's page in the web app. If she doesn't answer, Maga asks again, then alerts the family (shorten the wait with `&retry_s=20&escalate_s=40`).

**The API with curl:**

```bash
B=localhost:8700/v1/tenants/maga
curl -s $B/users                                   # the family
curl -s $B/users/amma/people                       # her people
curl -s $B/users/amma/profile/medications          # her medicines
curl -s "$B/users/amma/doses?since=0"              # dose log
curl -s $B/alerts                                  # alerts for the family
curl -s $B/users/amma/memory/graph | head -c 600   # memory graph
curl -s -X POST $B/users/amma/ask -H 'content-type: application/json' \
  -d '{"question":"Did Amma take her tablets today?","asker":"ravi"}'          # needs OPENAI_API_KEY
curl -s -X POST localhost:8700/v1/experts/health/ask -H 'content-type: application/json' \
  -d '{"question":"What is Metformin for?","tenant":"maga","user":"amma"}'     # needs OPENAI_API_KEY
curl -s -X POST $B/users/amma/tasks -H 'content-type: application/json' \
  -d '{"expert":"ride","request":"book Amma an auto to the temple","asker":"ravi"}'  # runs on her phone
```

The full protocol (WebSocket frames, tools, REST shapes) is in [contracts.md](contracts.md).

## 7. The Android app

### Install

Download `maga.apk` from the [v1.0 release](https://github.com/SiddarthAA/maga/releases/tag/v1.0) and install it with `adb install -r maga.apk` (or open the file on the phone). It runs on Android 11+ (minSdk 30).

If the Accessibility or notification-access toggles are greyed out after installing from a file, Android's "restricted settings" are blocking them: open App info for Maga, tap the three-dot menu, choose **Allow restricted settings**, then try again. Installing with `adb` avoids this.

### Point it at your backend

The phone must reach the backend on port 8700. The pairing QR carries the address from `PUBLIC_HOST` in `.env` (default `127.0.0.1:8700`).

- **Real phone over USB (simplest):** `adb reverse tcp:8700 tcp:8700`. The phone's `127.0.0.1:8700` is now your machine's backend, so the default `PUBLIC_HOST` works.
- **Real phone over Wi-Fi:** set `PUBLIC_HOST=<your machine's LAN IP>:8700` in `.env` and restart (`docker compose up -d`). The compose backend already listens on every interface; for the manual setup, run uvicorn with `--host 0.0.0.0`. The backend has no login, so do this only on a network you trust.
- **Emulator:** the app's default host `10.0.2.2:8700` already reaches your machine.

### Pair it

1. Open Maga for Family, go to **Setup**, pick the parent (Amma or Appa) and show the pairing QR.
2. Open Maga on the phone. On first run it asks for the camera and shows a scanner: hold the phone up to the QR. The QR (`maga://pair?host=…&tenant=…&user=…&code=…`) sets the backend address and who the phone belongs to.
3. Without a camera (emulator, or for a quick test), skip pairing from the command line: `adb shell am start -n ai.maga.app/.MainActivity --es host 127.0.0.1:8700` (add `--es user appa` to be Appa).

### Permissions

After pairing, Maga talks her through each permission, one at a time:

| Permission | Why |
|---|---|
| Microphone | To hear her when she taps the orb |
| Accessibility service | To read the screen, open apps, point at what to tap, and drive YouTube and Uber for her |
| Notification access | To read incoming messages for the scam guard, and to know what media is playing |
| Display over other apps | The floating orb, so she can call Maga from inside other apps |

Then tap the big orb and speak.

### Build from source

```bash
tools/setup-android                 # once: JDK 21, Android SDK 35, emulator and a Play Store AVD named "maga", no sudo
cd android && ./gradlew assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

A signed release build reads its key from the environment (the key itself is never in the repo): set `MAGA_KEYSTORE` (path to a `.jks`), `MAGA_KEYSTORE_PASSWORD` and optionally `MAGA_KEY_ALIAS` (default `maga`), then `./gradlew assembleRelease`. Without them the release build is unsigned.

## 8. Tests and lint

```bash
cd server && uv run pytest -q api brain experts core context    # backend suites, no keys needed (stubs)
cd server && uv run python -m voice.test_voice                   # voice layer, mocked providers
cd server && uvx ruff check .                                    # Python lint (config in server/pyproject.toml)
cd web && bun run lint                                           # web lint (ESLint)
cd android && ./gradlew assembleDebug                            # the app builds
```

Benchmarks and how to re-run them: [benchmarks.md](benchmarks.md).

## 9. What is simulated, mocked or unfinished

- **Maga reads scam texts; it does not hear or block phone calls.**
- **Rides need a real Android phone with Uber installed and signed in.** Maga drives the Uber app through the Accessibility service and never books or pays without a yes (hers, or the family's in the web app). In the emulator or the terminal client, ride tasks stop at "no phone". No ride was booked during our tests.
- **`tools/talk.py` simulates every device tool** (YouTube, calls, photos, maps, Uber, screen reading): it answers `ok:false "no phone attached (CLI)"`, or `ok:true {simulated:true}` with `--pretend`. Audio frames are counted, not played.
- **Mock mode** shows the plumbing, not the intelligence. Use an OpenAI key for the real product.
- **The voices are stock voices** (ElevenLabs premade, or Sarvam), not a cloned voice of her child.
- **Languages:** the evals in `bench/` cover Hindi and English. Kannada goes through the same speech stack but has no eval.
- **Groceries and Finance experts are not demo-ready.** Their cards and evals exist; only Health, Rides and YouTube were shown end to end.
- **Memory on open-ended chat:** our context engine trails Mem0 on the held-out LoCoMo set (45.3% vs 55.6%), while reading in ~12 ms locally vs ~360 ms ([benchmarks.md](benchmarks.md)).
- **No login anywhere:** the web app and the backend trust whoever can reach them. Run them on your own machine.
- **AWS is optional** (Claude on Bedrock, Polly). The defaults use OpenAI, Sarvam and ElevenLabs.
- **The seed family is fictional.** The demo recordings used the builder's own family, kept in a gitignored `server/data/seed.local.json` that is not in the repo.
