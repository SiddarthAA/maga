<p align="center">
  <a href="https://github.com/SiddarthAA/maga/releases/download/v1.0/maga-story.mp4"><img src="docs/assets/maga-banner.png" alt="maga: listens. remembers. protects. Any language, and it drives the phone for your parents." width="100%"></a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/winner-BUILDERS%20'26%20by%20Equal%20AI-7CC242?style=for-the-badge&labelColor=0c0f0d" alt="Winner, BUILDERS '26 by Equal AI">
  <a href="https://github.com/SiddarthAA/maga/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/SiddarthAA/maga/ci.yml?branch=main&style=for-the-badge&label=CI&labelColor=0c0f0d" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-ecebe7?style=for-the-badge&labelColor=0c0f0d" alt="MIT license"></a>
  <a href="#run-it-yourself"><img src="https://img.shields.io/badge/docker%20compose-up-2496ED?style=for-the-badge&logo=docker&logoColor=white&labelColor=0c0f0d" alt="docker compose up"></a>
  <a href="https://github.com/SiddarthAA/maga/releases/tag/v1.0"><img src="https://img.shields.io/badge/android-11%2B-3DDC84?style=for-the-badge&logo=android&logoColor=white&labelColor=0c0f0d" alt="Android 11+"></a>
</p>

<p align="center">
  <b><a href="https://github.com/SiddarthAA/maga/releases/download/v1.0/maga-story.mp4">▶ Watch the film (97 s)</a></b>
  &nbsp;·&nbsp; <a href="https://github.com/SiddarthAA/maga/releases/download/v1.0/maga-demo.mp4">Demo (3:56)</a>
  &nbsp;·&nbsp; <a href="https://github.com/SiddarthAA/maga/releases/download/v1.0/maga.apk">Android app</a>
  &nbsp;·&nbsp; <a href="#run-it-yourself">Run it</a>
  &nbsp;·&nbsp; <a href="docs/architecture.md">Architecture</a>
  &nbsp;·&nbsp; <a href="docs/benchmarks.md">Benchmarks</a>
</p>

<br>

> **"Beta, yeh phone mujhse nahi chalta."**<br>
> *"Son, I can't work this phone."*<br>
> If your parents live in India and you don't, you've heard this on a call.

**Maga** is a voice that lives on an elderly parent's Android phone. She just talks to it, in whatever language she speaks, and Maga drives the phone for her: if it can be done on a screen, Maga can do it. It answers in a warm voice as her son or daughter (and always says it is Maga), remembers her medicines and her people, keeps scam texts away, and quietly tells the family when something is wrong. *Maga* means "son" in Kannada.

The family gets **Maga for Family**, a web app that shows her day.

<br>

## A day with Amma

<a href="https://github.com/SiddarthAA/maga/releases/download/v1.0/maga-story.mp4"><img src="docs/assets/maga-day.png" alt="Six moments from the film: a scam text stopped at 9:41 pm, Amma at dawn, bhajans by voice, a safe answer about a missed dose, an auto to the temple, and her son's call at night." width="100%"></a>

<sub>Frames from the 97-second film. The bhajans and the Uber ride in it are screen recordings from a phone running Maga.</sub>

## What it does

<table>
<tr>
<th width="50%" align="left">On her phone, by voice</th>
<th width="50%" align="left">For the family, in Maga for Family</th>
</tr>
<tr valign="top">
<td>

- **Talks** in whatever language she speaks (built and tested in Hindi, Kannada and English)
- **Remembers** her medicines, people and routines
- **Reminds** her at dose time; asks again, then tells the family
- **Drives the phone:** anything she could do on the screen, she can now just ask for: bhajans on YouTube, a call to family, an Uber with the place set. It never books without her yes
- **Protects:** catches scam texts (fake KYC, OTP requests) before she shares a code
- **Health:** plain answers with sources; never says skip or double a dose; red flags raise an alert

</td>
<td>

- **Her day** on one arc: doses, talks, scams, with a one-line brief
- **Memory:** a live graph of what Maga knows about her
- **Ask:** "Did Amma take her tablets today?" gets an answer, with what Maga looked at
- **Tasks:** remind a medicine or book her a ride, run on her phone
- **Alerts:** missed doses, scams and emergencies, plus a daily summary
- **Pairing:** one QR scan, no accounts or passwords on her side

</td>
</tr>
</table>

<img src="docs/assets/maga-phone.png" alt="Four screens of the phone app: a scam text explained, a medicine reminder, bhajans playing by voice, and Maga pointing at what to tap in Settings." width="100%">

<img src="docs/assets/maga-family.png" alt="Maga for Family: her day on one arc with a one-line brief, and the pairing QR." width="100%">

## By the numbers

Measured on our own logs and evals, with the losses written down too ([docs/benchmarks.md](docs/benchmarks.md)).

<table>
<tr>
<td align="center" width="25%"><h2>1.1 s</h2>of work to reply once her turn ends<br><sub>1.8 s from her last word, incl. the silence wait<br><a href="bench/results/latency.md">latency.md</a></sub></td>
<td align="center" width="25%"><h2>~7 ms</h2>to read her memory, on a local engine with no LLM in the loop<br><sub><a href="bench/context/results/RESULTS.md">context RESULTS.md</a></sub></td>
<td align="center" width="25%"><h2>58% → 100%</h2>health answers judged safe, plain GPT-5.5 vs Maga's expert<br><sub>same model, same 43 questions<br><a href="bench/experts/health/RESULTS.md">health RESULTS.md</a></sub></td>
<td align="center" width="25%"><h2>40 / 40</h2>expert edge cases pass: rides, YouTube, health, groceries, from her voice and the family's app<br><sub><a href="bench/experts/CASES.md">CASES.md</a></sub></td>
</tr>
</table>

Same Health eval: correct 49% → 86%, cites a source 5% → 98%, never says skip or double a dose 29% → 100%, red flags raise an emergency alert 6 of 6. And the honest one: on the LoCoMo memory benchmark our engine trails Mem0 (45.3% vs 55.6%) while reading in ~12 ms locally instead of ~360 ms over the network.

## How it works

Her phone holds one WebSocket to the Maga server. The server runs every turn through the same pipeline and keeps the family's web app in sync.

```mermaid
flowchart LR
  subgraph phone["Her phone · Kotlin + Compose"]
    mic["tap or 'Hey Maga'<br/>mic stream"]
    act["device actions<br/>YouTube · calls · Uber · camera<br/>(Accessibility service)"]
  end
  subgraph server["Maga server · FastAPI"]
    direction LR
    stt["speech-to-text<br/>Sarvam"] --> guard["guard<br/>scams · red flags"] --> ctx["context engine<br/>her memory"] --> brain["brain<br/>GPT + tools + experts"] --> tts["text-to-speech<br/>ElevenLabs · Sarvam"]
  end
  subgraph family["Maga for Family · Next.js"]
    web["her day · memory · chat · tasks"]
  end
  phone <-->|"audio + tool calls"| server
  server -->|"alerts · daily brief"| family
  family -->|"tasks: remind · book a ride"| server
```

### One turn, measured

Median of every logged turn ([bench/results/latency.md](bench/results/latency.md)):

```mermaid
sequenceDiagram
  actor A as Amma
  participant P as Phone
  participant S as STT
  participant G as Guard
  participant C as Context engine
  participant L as LLM
  participant T as TTS
  A->>P: "मेरी दवाई कब है?"
  P->>S: 20 ms audio frames
  Note over P,S: a ~1 s silence window decides she has finished
  S->>G: final transcript · 96 ms
  G->>C: safe · 0.2 ms
  C->>L: her medicines, people, today's doses · 6.7 ms
  L->>T: first token · 788 ms
  T->>P: first audio · 220 ms
  P->>A: "रात नौ बजे, खाने के बाद, माँ।"
```

### Her memory: the context engine

Our own engine, not a cloud vector DB: one SQLite file per person, and every read is local math. The expensive work (entities, aliases, the graph) happens when a fact is written, so a read is four cheap lanes fused into a small typed context.

```mermaid
flowchart LR
  q["her words"] --> k["keywords<br/>FTS5 · BM25"]
  q --> n["names<br/>aliases: रवि · ravi · beta"]
  q --> m["meaning<br/>multilingual-e5 · ONNX"]
  q --> g["graph<br/>personalised PageRank"]
  k & n & m & g --> f["weighted rank fusion<br/>+ priors"] --> p["packed context<br/>~150-450 tokens, by intent"]
```

### Experts and the safety gate

- **Experts** (Health, Rides, YouTube) are cards: sources, persona, never-rules and an eval. Each is tested blind against the plain model on the same questions, and new ones can be drafted from a sentence ("better sleep for Amma").
- **The guard** runs fixed rules on every input and calls a fast LLM only on a weak risk signal. Scam texts and red flags stop there.
- **The safety gate:** nothing is sent, booked or paid without a yes, hers or the family's.

<details>
<summary><b>The architecture poster</b></summary>
<br>
<img src="docs/assets/maga-architecture.jpg" alt="Architecture poster: her phone, the Maga server and Maga for Family, with the turn pipeline, context engine, experts and safety gate." width="100%">
</details>

Deeper: [architecture](docs/architecture.md) · [the context engine and experts](docs/engine-and-experts.md) · [protocols and interfaces](docs/contracts.md) · [decision log](docs/decisions.md)

## Run it yourself

You need Docker with Compose. **No keys needed:** without them Maga runs in mock mode (canned replies, a beep for a voice) and everything else works: the seed family, the web app, the memory graph, reminders.

```bash
git clone https://github.com/SiddarthAA/maga && cd maga
cp .env.example .env            # optional: add keys for the real brain and voice
docker compose up --build
```

| Open | What |
|---|---|
| http://127.0.0.1:3100 | **Maga for Family**, with a fictional family: Amma, Appa and their son Ravi |
| http://localhost:8700/docs | the backend's API (FastAPI / Swagger) |
| http://localhost:8700/healthz | which parts are real and which are mocked |

The first build takes about 3 minutes; the first start downloads a 118 MB embedding model.

<details>
<summary><b>Keys: what each one unlocks</b></summary>
<br>

| Key in `.env` | Unlocks | Needed? |
|---|---|---|
| `OPENAI_API_KEY` | The real brain, the guard's LLM check, memory extraction, the experts and the family chat | For real answers |
| `SARVAM_API_KEY` | Hindi, Kannada and English speech-to-text, and a Hindi voice | For the phone |
| `ELEVENLABS_API_KEY` + `TTS_PROVIDER=elevenlabs` | The warmer demo voice | Optional |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Alerts and the daily summary pushed to a phone | Optional |

Every variable is commented in [`.env.example`](.env.example). After editing `.env`, run `docker compose up -d` again.
</details>

<details>
<summary><b>Put it on a real phone</b></summary>
<br>

1. Install [`maga.apk`](https://github.com/SiddarthAA/maga/releases/download/v1.0/maga.apk) (Android 11+): `adb install -r maga.apk`, or open the file on the phone.
2. Set `PUBLIC_HOST=<your computer's LAN IP>:8700` in `.env` and restart, so the pairing QR points at your machine.
3. In Maga for Family, open **Setup**, pick the parent and scan the QR with the phone.
4. Grant the microphone, then Accessibility and notification access (for YouTube, Uber and scam texts).

Over USB instead of Wi-Fi: `adb reverse tcp:8700 tcp:8700` and keep the default `PUBLIC_HOST`. More in [docs/setup.md](docs/setup.md#7-the-android-app).
</details>

<details>
<summary><b>Talk to it as Amma, without a phone</b></summary>
<br>

```bash
cd server && uv sync
uv run python ../tools/talk.py                                      # you are Amma, in Hindi
uv run python ../tools/talk.py --user appa --lang en-IN --pretend   # Appa, English, device tools faked
```

Try `मेरी दवाई कब है?`, `भजन लगा दो` or `आपका KYC बंद हो जाएगा, OTP बताइए`.
</details>

<details>
<summary><b>Without Docker, and the tests</b></summary>
<br>

```bash
cd server && uv sync && uv run uvicorn api.app:app --port 8700 --env-file ../.env
cd web && bun install && bun run build && MAGA_WEB_OPEN=1 bun run start -p 3100
cd server && uv run pytest -q api brain experts core context     # 241 tests, no keys needed
```

Full guide: [docs/setup.md](docs/setup.md).
</details>

## Repo map

```
android/   the phone app: Kotlin, Jetpack Compose, an Accessibility service, "Hey Maga" on-device
server/    FastAPI: the session, the brain, the guard, the context engine, experts, voice
web/       Maga for Family: Next.js 16, Tailwind, shadcn
bench/     every benchmark behind every number: scripts, raw runs, results
media/     the films, as code: HTML stages rendered frame by frame (headless Chrome + ffmpeg)
docs/      setup, architecture, benchmarks, contracts, decisions, research
tools/     talk.py (be Amma in a terminal), backend, setup-android
```

## How it was built

Solo, over one hackathon weekend: **one human driving six Claude Code agents in parallel**. Each agent owned a part (the phone app, backend, brain, memory, experts, voice, web) in its own git worktree, they talked through a pinned GitHub issue used as a message board, everyone pushed straight to `main`, and every call went into a [decision log](docs/decisions.md). The films in `media/` were made the same way: written as HTML, voiced and scored with ElevenLabs, rendered with headless Chrome.

The full story: **[docs/how-it-was-built.md](docs/how-it-was-built.md)**.

## Built with

<p>
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/Kotlin-7F52FF?style=flat-square&logo=kotlin&logoColor=white" alt="Kotlin">
  <img src="https://img.shields.io/badge/Jetpack%20Compose-4285F4?style=flat-square&logo=jetpackcompose&logoColor=white" alt="Jetpack Compose">
  <img src="https://img.shields.io/badge/Next.js-16-000000?style=flat-square&logo=nextdotjs&logoColor=white" alt="Next.js">
  <img src="https://img.shields.io/badge/TypeScript-3178C6?style=flat-square&logo=typescript&logoColor=white" alt="TypeScript">
  <img src="https://img.shields.io/badge/SQLite-003B57?style=flat-square&logo=sqlite&logoColor=white" alt="SQLite">
  <img src="https://img.shields.io/badge/ONNX-005CED?style=flat-square&logo=onnx&logoColor=white" alt="ONNX">
  <img src="https://img.shields.io/badge/uv-DE5FE9?style=flat-square&logo=uv&logoColor=white" alt="uv">
  <img src="https://img.shields.io/badge/Bun-000000?style=flat-square&logo=bun&logoColor=white" alt="Bun">
  <img src="https://img.shields.io/badge/Docker-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker">
</p>

| | Used for |
|---|---|
| **[OpenAI](https://openai.com)** | The brain: GPT-5.4 mini for fast replies, GPT-5.5 for the hard ones (the defaults; the phone demo ran both on `gpt-5.6-sol`), plus the guard's check, memory extraction and the experts |
| **[Sarvam AI](https://www.sarvam.ai)** | Streaming speech-to-text for Hindi, Kannada and English, and a Hindi voice |
| **[ElevenLabs](https://elevenlabs.io)** | Maga's warm voice (`eleven_v3`), and the voices, sound and music of the films |
| **[AWS](https://aws.amazon.com/bedrock/)** | Claude on Amazon Bedrock as the fallback brain, Polly as a fallback voice |
| **[Anthropic](https://www.anthropic.com/claude-code)** | Claude Code, which built it |
| **[Failproof AI](https://befailproof.ai)** | Policies, evals, audits and observability: every turn, model call, tool, guard verdict and memory read is traced |
| **Equal AI** | Ran BUILDERS '26, the hackathon Maga won |

<br>

<p align="center">
  Built by <b>Sidd</b> · <a href="https://github.com/SiddarthAA">SiddarthA</a> · <a href="https://x.com/SiddarthAhhaaa">@SiddarthAhhaaa</a> · <a href="LICENSE">MIT</a><br>
  <sub>Every parent deserves someone who listens.</sub>
</p>
