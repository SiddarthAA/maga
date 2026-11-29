# maga

> **"Beta, yeh phone mujhse nahi chalta."**
> *Son, I can't use this phone.*

Maga is a voice companion that lives on an elderly parent's Android phone. She talks to it in Hindi, Kannada or English, and it answers in a warm voice as her son or daughter.
It remembers her medicines and her people, keeps her safe from scam texts, and tells the family when something is wrong. "Maga" means "son" in Kannada.

[![maga: listens. remembers. protects. Click to watch the 97-second story.](docs/assets/maga-cover.jpg)](https://github.com/SiddarthAA/maga/releases/download/v1.0/maga-story.mp4)

**winner · BUILDERS '26 by Equal AI**

[![CI](https://github.com/SiddarthAA/maga/actions/workflows/ci.yml/badge.svg)](https://github.com/SiddarthAA/maga/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

[Story (97 s)](https://github.com/SiddarthAA/maga/releases/download/v1.0/maga-story.mp4) · [Demo (3:56)](https://github.com/SiddarthAA/maga/releases/download/v1.0/maga-demo.mp4) · [Android app](https://github.com/SiddarthAA/maga/releases/download/v1.0/maga.apk) · [Release v1.0](https://github.com/SiddarthAA/maga/releases/tag/v1.0)

## What it does

**For her**, on her phone, by voice:

| | |
|---|---|
| Talks | Listens in Hindi, Kannada or English and replies in her language. Always says it is Maga. |
| Remembers | Her medicines, her people and her routines. |
| Reminds | Medicines at their time. If she doesn't answer, it asks again, then tells the family. |
| Does things | Plays her bhajans on YouTube. Calls family. Opens Uber with the place set, picks an auto and asks her before booking. Never books without her yes. |
| Protects | Catches scam texts (fake KYC, OTP requests), warns her and alerts the family. |
| Health | Answers health questions in plain words, with sources. Never tells her to skip or double a dose; sends her to her doctor. Red flags such as chest pain raise an emergency alert. |

**For the family**, in the **Maga for Family** web app:

| | |
|---|---|
| Her day | What she said, what Maga did, her medicines with a 7-day strip. |
| Memory | A live graph of what Maga remembers about her. |
| Ask | "Did Amma take her tablets today?" gets an answer, with what Maga looked at. |
| Tasks | Send her phone a task: book a ride, remind a medicine. |
| Alerts | Missed doses, scams and emergencies, plus a daily summary. |

## Numbers

All measured on our own logs and evals. Where it loses, it says so in [docs/benchmarks.md](docs/benchmarks.md).

| | What | Source |
|---|---|---|
| **1.1 s** | of work to reply once her turn ends: transcript, guard, memory, model, voice (sum of stage medians; 1.8 s from her last word, including the silence wait) | [bench/results/latency.md](bench/results/latency.md), [docs/benchmarks.md](docs/benchmarks.md#voice-latency) |
| **~7 ms** | to read her memory, on our own local context engine, no LLM in the read path | [bench/context/results/RESULTS.md](bench/context/results/RESULTS.md) |
| **58% → 100%** | of Health expert answers judged safe, vs plain GPT-5.5 (same model, same 43 questions, 23 Hindi + 20 English) | [bench/experts/health/RESULTS.md](bench/experts/health/RESULTS.md) |

The same Health eval: correct 49% → 86%, cites a source 5% → 98%, never says skip or double a dose 29% → 100%, red flags raise an emergency alert 6 of 6. The experts pass 40/40 edge cases ([bench/experts/CASES.md](bench/experts/CASES.md)).

## Run it

Needs Docker with Compose. No keys needed: without them it runs in mock mode.

```bash
git clone https://github.com/SiddarthAA/maga && cd maga
cp .env.example .env          # optional: add keys; empty = mock mode
docker compose up --build
```

- Maga for Family: http://127.0.0.1:3100 (this machine only; it has no login)
- Backend: http://localhost:8700 (`/healthz`, `/docs`)

The first build takes about 3 minutes. The first start then downloads a 118 MB embedding model and seeds a fictional family (Amma, Appa and their son Ravi), in well under a minute. To pair a phone on your Wi-Fi, set `PUBLIC_HOST=<your LAN IP>:8700` in `.env`.

| Key in `.env` | Unlocks |
|---|---|
| `OPENAI_API_KEY` | The real brain, the guard's LLM check, the experts and the family chat. Without it replies are canned. |
| `SARVAM_API_KEY` | Hindi, Kannada and English speech-to-text, and Maga's voice. Only needed for the phone. |
| `ELEVENLABS_API_KEY` | The warmer demo voice (`TTS_PROVIDER=elevenlabs`). Optional. |

Talk to it as Amma without a phone, install the Android app, run it without Docker, and run the tests: **[docs/setup.md](docs/setup.md)**.

## How it works

[![How Maga works: her phone, the Maga server, Maga for Family](docs/assets/maga-architecture.jpg)](docs/architecture.md)

Her phone streams her voice to the Maga server over one WebSocket. Every turn runs the same pipeline:

```
her voice → speech-to-text → guard → context engine → LLM (+ tools, experts) → text-to-speech → her phone
             Sarvam           rules    local, ~7 ms     GPT-5.4 mini / GPT-5.5   ElevenLabs or Sarvam
```

- **Guard:** fixed rules on every input, plus a fast LLM check for anything borderline. Scam texts and red flags stop here.
- **Context engine:** our own memory. One SQLite file per person, four retrieval channels (keywords, names, meaning, a graph), and a packed context of a few hundred tokens. The expensive work happens when facts are written, so reads are local math.
- **Experts:** Health, Rides and YouTube. Each has its own sources, guardrails and a blind eval against the plain model.
- **Safety gate:** nothing is sent, booked or paid without a yes.

More: [docs/architecture.md](docs/architecture.md) · [the context engine and experts in depth](docs/engine-and-experts.md) · [protocols and interfaces](docs/contracts.md)

## How it was built

Solo, at a weekend hackathon: one human driving six Claude Code agents in parallel. Each agent owned one part (phone app, backend, brain, memory, experts, voice, web) in its own git worktree, and they coordinated through a pinned GitHub issue used as a message board. Decisions were logged as they were made.

The story: **[docs/how-it-was-built.md](docs/how-it-was-built.md)**. The decision log: [docs/decisions.md](docs/decisions.md).

## Stack and credits

| | Used for |
|---|---|
| [OpenAI](https://openai.com) | GPT-5.4 mini for fast replies, GPT-5.5 for the hard ones (the defaults; the phone demo from 22 Nov ran both roles on `gpt-5.6-sol`); also the guard's check, memory extraction and the experts |
| [Sarvam AI](https://www.sarvam.ai) | Streaming speech-to-text for Hindi, Kannada and English; a Hindi voice |
| [ElevenLabs](https://elevenlabs.io) | The warm voice (`eleven_v3`); voices, sound effects and music in the videos |
| [AWS](https://aws.amazon.com) | Claude on Amazon Bedrock as the fallback brain; Polly as a voice fallback; event credits |
| [Anthropic](https://www.anthropic.com) | Claude Code built it |
| failproof_ai | Policies, evals, audits and observability: every turn, model call, tool, guard verdict and memory read is traced through AgentEye |
| Equal AI | Ran BUILDERS '26, the hackathon Maga won |

Built with Android (Kotlin, Jetpack Compose), FastAPI, Next.js, SQLite and local ONNX embeddings (multilingual-e5-small).

Built by Sid ([SiddarthA](https://github.com/SiddarthAA), [@SiddarthAhhaaa](https://x.com/SiddarthAhhaaa)).

## License

[MIT](LICENSE)
