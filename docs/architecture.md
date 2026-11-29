# Architecture

Maga has three parts: the app on her phone, the Maga server, and Maga for Family, the family's web app. The phone and the web app talk only to the server.

![How Maga works: her phone, the Maga server, Maga for Family](assets/maga-architecture.jpg)

```
 her phone (Android)                    Maga server (FastAPI, one process)                 Maga for Family (Next.js)
 ┌─────────────────────┐   voice    ┌───────────────────────────────────────────┐   her day   ┌──────────────────────┐
 │ tap-to-talk orb     │ ─────────▶ │ /v1/session WebSocket (one per phone)     │ ──────────▶ │ her day and doses    │
 │ mic + playback      │            │   speech-to-text → guard → context engine │             │ memory graph         │
 │ Accessibility:      │ ◀───────── │   → brain (tools, experts) → voice        │ ◀────────── │ ask Maga             │
 │  read, tap, point   │   reply,   │ REST /v1/tenants/... (family, profile,    │    tasks,   │ send her a task      │
 │ notifications:      │   tools    │   doses, alerts, tasks, memory, experts)  │    asks     │ alerts, summaries    │
 │  scam texts, media  │            │ SQLite + the context engine's files       │             └──────────────────────┘
 └─────────────────────┘            └───────────────────────────────────────────┘ ──▶ Telegram (alerts, 8 PM summary)
```

| Part | Code | What it does |
|---|---|---|
| Phone app | `android/` (Kotlin, Jetpack Compose) | Streams 16 kHz audio while she talks, plays Maga's voice, and runs device tools: calls, YouTube, Maps, photos, the camera, and an Accessibility service that reads the screen, taps, and draws a pointer for her. A notification listener feeds incoming messages to the guard. |
| Server | `server/` (Python 3.12, FastAPI) | Packages: `api` (session, REST, SQLite, alerts, tasks), `voice` (speech in and out), `brain` (model gateway, tools, the guard, the screen agent), `context` (the memory engine), `experts`, `core` (contracts, latency log, tracing). |
| Web app | `web/` (Next.js 16) | The family's view. Proxies `/api/v1/*` to the server. |

Identity is `tenant` + `user` on every call (`maga` / `amma`). A household groups elders (`amma`, `appa`) and a guardian (`ravi`). The full protocol is in [contracts.md](contracts.md).

## One turn

1. **She taps the orb and speaks.** The phone streams PCM frames over the WebSocket.
2. **Speech-to-text** (Sarvam Saaras, streaming, `hi-IN` / `kn-IN` / `en-IN`). A final transcript carries her own words (for captions) and an English version: the brain and the memory work in English, and the reply is written directly in her language, so there is no translation step on the way out. A partial transcript already starts a memory **prefetch** while she is still talking.
3. **Guard and context engine, in parallel.** The guard checks every input (her speech, notifications, screen text) for scams, abuse and emergencies. The context engine returns a small typed context pack, usually 150-450 tokens, about the person speaking.
4. **Brain.** Fixed rules handle the common, high-stakes intents first (calls, media controls, rides, dose questions, maps); the model (fast `gpt-5.4-mini`, strong `gpt-5.5`) handles the rest and picks tools. A turn that needs an expert calls `experts.ask`.
5. **Tools.** Device tools go to the phone (`call_contact`, `play_youtube`, `open_ride`, `read_screen`, `ui_action`, `highlight`, `confirm`...); server tools run in the backend (`alert_family`, `remember`, `recall`).
6. **Voice.** The reply streams clause by clause to text-to-speech (ElevenLabs or Sarvam) and back to the phone as audio, with captions.
7. **Write-back.** The conversation, her actions and any dose she confirms are written to the context engine, searchable on the next turn and enriched in the background.

### Latency budget

Median time per stage over every logged turn ([bench/results/latency.md](../bench/results/latency.md), computed from the latency log `server/core/latency.py` writes):

| Stage | Median |
|---|---:|
| Speech-to-text: final transcript after the end of her turn | 96 ms |
| Guard (rules; the LLM only on a weak risk signal) | 0.2 ms |
| Context engine read | 6.7 ms |
| First LLM token, fast model | 788 ms |
| First audio byte from text-to-speech (ElevenLabs) | 220 ms |
| **Total, end of her turn to Maga's first audio** | **~1.1 s** |

These start once the server decides she has finished speaking. Before that, the endpointing waits for a short silence (`STT_SILENCE_MS`, default 1000 ms, with Sarvam's own voice detection firing earlier). Measured from her last voiced audio frame, the median over all logged turns is **1.8 s**; in a controlled run, warm turns took **1.7 s p50** to the first reply audio, 1.9 s p95 ([bench/results/ttfa.md](../bench/results/ttfa.md)); endpointing was the largest stage there.

What keeps it fast:

- **No LLM or network in the memory read.** All of it is local math (below).
- **Guard and memory run in parallel**, and the guard's LLM check only runs on her speech when a weak risk signal shows up.
- **Prefetch** on the partial transcript, plus a small memo per person, so the final read is often already done.
- **Streaming everywhere:** the LLM streams, the reply is spoken clause by clause, and repeated lines come from a disk cache.
- **A cached acknowledgement** ("हाँ माँ") plays if the brain has said nothing 800 ms after her final transcript (`ACK_AFTER_MS`).
- **Warm-up:** a throwaway brain turn and memory query at startup and after idle periods, so the first turn doesn't pay for TLS, prompt caches or lazy loads.

## The context engine

Maga's memory is our own engine in `server/context/`. The idea: do the expensive thinking when facts are **written**, and make every **read** local math on data already in RAM.

- **Storage:** one SQLite file per person (`amma.db`, `appa.db`, ...) plus one per household for shared facts (people, relations, doctors). Isolation is physical: a lookup opens only the asker's files.
- **Write path:** a fact is searchable the moment it's written. A background LLM call then adds multi-script keywords (Devanagari, Hinglish, Kannada), aliases, and atomic facts with dates. Old facts are superseded, never overwritten. Maga's own lines are never sent to extraction, so it can't plant a fact by saying it.
- **Read path:** four channels fused with weighted reciprocal rank fusion: BM25 keywords (exact medicine names), aliases (रवि = Ravi = बेटा), dense vectors from a local multilingual-e5-small ONNX model (paraphrase), and personalised PageRank over the entity graph (multi-hop). An intent router (no LLM) sets the token budget: a call gets a contact card, a medicine question gets today's computed dose status.
- **Numbers:** ~7 ms per read; 99% of the needed facts at 432 tokens on our family set; 0 leaks across 1,000 households; on the public LoCoMo set it trails Mem0 (45.3% vs 55.6%) while reading in ~12 ms locally vs ~360 ms. See [benchmarks.md](benchmarks.md#context-engine).

Everything (schema, fusion formula, packing order, a real lookup): [engine-and-experts.md, part 1](engine-and-experts.md#part-1-the-context-engine).

## Experts

An expert is a YAML card in `server/experts/cards/`: a persona, its own knowledge library (Wikipedia, web pages, YouTube transcripts) indexed into its own namespace in the same context engine, her data from the engine, tools, guardrails, and an eval.

- **Knowledge experts** (Health) answer in at most three short sentences with numbered citations. Code checks the answer after the model: red flags raise `risk=emergency` and an alert to the family; the never-list (no dose changes, no diagnosis) is enforced; a missed-dose answer can never say "skip" or "double".
- **Action experts** (Rides) produce a plan the brain runs on her phone: Uber opens on a deep link with the drop already set, a screen agent picks the vehicle, and a fixed safety gate stops at Book for her yes.
- **Media** (YouTube) finds and ranks the right video from her preferences.
- **Make an expert:** the family types one line ("help Amma with her knee pain"); an LLM drafts the card with never-rules taken from her medicines, fetches only sources that respond, builds it and runs a quick eval.

Every expert is measured against the plain model on the same questions with a blind judge: [benchmarks.md](benchmarks.md#experts). Depth: [engine-and-experts.md, part 2](engine-and-experts.md#part-2-experts).

## Safety: the guard and the gate

**The guard** (`server/brain/guard.py`) runs on every input before the brain acts:

1. Fixed rules first. They are instant and work with the LLM down. Strong rules are final: an OTP or PIN being asked for, remote-access apps, `.apk` or raw-IP links, "digital arrest", a relative in trouble asking for money, and emergency phrases in Hindi and English (chest pain, a fall, stroke signs, suicidal talk).
2. The fast model for anything borderline. Notifications always get the LLM check; her speech only when a weak signal shows up. Messages from her known contacts are safe unless a strong rule fires.

A scam gets a spoken warning to her and a critical alert to the family. An emergency alerts the family first, then Maga stays with her calmly.

**The gate** (`server/brain/screen.py`) is fixed code the model can't override. Payment and banking apps, secure screens, UPI PIN and password fields are handed back to her. A Book, Confirm, Request or ₹ button needs a yes: hers by voice, or the family's in the web app for a task they started.

## The family side

- **Maga for Family** reads the same store: her day, doses, conversations (her Hindi with English under it), the memory graph, the Context X-ray (what Maga read on each turn), experts and alerts.
- **Ask:** `POST /users/{u}/ask` answers the family's question from the context engine and today's doses, alerts and tasks, and returns the trace of what it looked at.
- **Family tasks:** `POST /users/{u}/tasks` (ride, YouTube, medicine). Maga tells her in one calm line, runs it on her phone, and the family approves the critical step. They can watch a low-resolution live view of her screen while it runs, and cancel.
- **Proactive Maga:** medicine reminders at their time, a gentler second reminder, then an alert to the family; a short daily summary at 8 PM. Alerts go to the web app and, if configured, Telegram.

## Telemetry

- **Latency log:** every stage calls `mark()` / `timed()` (`server/core/latency.py`), one JSON line per stage: STT, endpoint, guard, context, first token, first audio, `ttfa`, every tool.
- **Context X-ray:** the engine records each read (intent, items, why each was picked, tokens, milliseconds), shown in the web app.
- **AgentEye** ([Failproof AI](https://befailproof.ai)): every turn, family task, model call (with tokens), device tool, guard verdict, memory read, expert and screen-agent run is traced (`server/core/agenteye.py`, a no-op unless `AGENTEYE_URL` and `AGENTEYE_KEY` are set). Details: [research/agenteye.md](research/agenteye.md).

## Providers and fallbacks

Provider choice is config: `.env` selects the implementation, and missing keys fall back to stubs ([setup.md](setup.md#2-keys-and-mock-mode)).

| Layer | Default | Fallbacks |
|---|---|---|
| LLM | OpenAI: `gpt-5.4-mini` (fast), `gpt-5.5` (strong) | Claude on Amazon Bedrock (`LLM_PROVIDER=bedrock`) |
| Speech-to-text | Sarvam Saaras (streaming) | OpenAI transcription, replaying the turn's audio when a Sarvam stream fails (`STT_FALLBACK=openai`) |
| Text-to-speech | Sarvam Bulbul, or ElevenLabs (`eleven_v3`, voices George and Alice) | ElevenLabs `eleven_flash_v2_5`, then Sarvam; a clause that still fails can be spoken by Polly (`TTS_FALLBACK`) |
| Embeddings | multilingual-e5-small int8 ONNX, local | embeddinggemma-300m (`CONTEXT_EMBEDDER=gemma`) |
| Memory extraction | `gpt-5.4-mini`, in the background | Claude Haiku on Bedrock |

## Further reading

- [engine-and-experts.md](engine-and-experts.md): the context engine and experts in depth
- [contracts.md](contracts.md): the WebSocket protocol, tools, REST shapes and Python interfaces
- [decisions.md](decisions.md): what was chosen during the build, and why
- [research/](research/README.md): the build-time research and measurements per part
