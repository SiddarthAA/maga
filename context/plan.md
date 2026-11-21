# Build plan (source of truth)

This supersedes `brief.md` wherever they differ. `brief.md` still holds the principles (consent, honest numbers, reliability, latency, safety) and the hackathon rules. Written 2026-11-21; build window is **~8 hours**, then polish, videos and slides before the Sunday 2 PM freeze.

## The problem

Phone assistants work for people who already know what they want and how to ask. They fail people who don't, like an elderly parent living alone. The hard part isn't the voice. It's **knowing the person**: who "Ravi" is, which pills she takes at night, that she always watches bhajans in the morning, and that the "KYC update" SMS is a scam. That's a **context** problem.

So we build two things:

1. **The engine (the moat).** One multi-tenant context engine. Each tenant (a use case or persona) and each user builds up a knowledge graph over time. On every turn it fetches *the right amount of the right context at the right time*, fast, and switches context between users and tenants cheaply. We engineer it and prove it: latency, recall and precision, tokens, compared with baselines. Charts.
2. **Maga (the showcase).** A voice buddy on grandma's phone that stands in for the son or daughter. It runs on the engine.

## Maga's modes

| Mode | What it does | Stops at |
|---|---|---|
| **Instruct** | Guides her step by step ("tap the green button at the bottom") and highlights on screen what to tap. She does the tapping. | n/a |
| **Auto** | She says it and Maga does it: call Ravi, play bhajans, open the granddaughter's photos, explain this medicine strip, book a cab to the temple. | **Critical points**: payments, sending money, OTPs, deleting things. Always asks first. |
| **Guardian** | Always on. Reads incoming messages and notifications, flags scams (fake KYC, OTP requests, lottery, "your son is in trouble"), warns her calmly, alerts the family. Handles emergencies ("my chest hurts"). | Never gives medical dosage advice; escalates instead |

**Family side, in the same app:** the son sets up contacts, routines, medicines, permissions, which mode she uses, the voice and consent, and receives alerts. Parental controls cover which apps auto mode may touch and spending limits (auto mode never pays without confirmation).

**Voice:** use a cloned voice of the son if Phase 0 shows a provider can do it well enough (with consent, and Maga always says it's Maga). Otherwise a warm standard voice.

## Deliverables

1. **Maga app**: elder side and family side, running on the emulator and the Pixel.
2. **Core context engine**: a standalone package with a benchmark harness and **latency/accuracy charts**.
3. **Landing page.**
4. Demo video and cinematic video (later, after the build).
5. 4-5 slides (later).

## Verticals (one Claude session each)

| Handle | Vertical | Builds |
|---|---|---|
| `lead` | Architecture and integration | Contracts (`context/contracts.md`, `server/core/`), wiring end to end, the benchmark harness and results tables (`bench/`), keeping the plan and to-do lists current |
| `frontend` | Android app (Kotlin + Compose) | The elder UI (one big talk button, captions, mode indicator), the family UI (setup, contacts, consent, alerts, controls), device actions (intents first, AccessibilityService for auto mode and instruct-mode overlays), the NotificationListener for guardian, mic and playback. Later: the landing page |
| `backend` | API, database, CRUD | FastAPI app, the session WebSocket (audio and events), the local SQLite database, CRUD for tenants, users, people, routines, consent, alerts and settings, alert delivery to the family |
| `brain` | Inference and the agent loop | One gateway for Bedrock, OpenAI and Sarvam, fast/strong model routing, tool calling, the auto-mode loop (screen in, actions out, confirmation gate), persona packs (Maga is one), and the **guard** (scam/abuse/emergency checks on every input before anything acts) |
| `context` | The engine | Write path (extraction into entities, relations and embeddings), read path (entity linking, graph expansion, hybrid search, reranking, token-budget packing), multi-tenancy, caching, and its benchmark against baselines |
| `voice` | Voice layer | Streaming STT, streaming TTS, speech-to-speech, voice cloning, endpointing that tolerates elderly pauses, barge-in, pre-recorded acknowledgements, and the Phase 0 provider comparison |

## Timeline (hours from kickoff)

| When | Milestone | Done means |
|---|---|---|
| **H0-H1** | Contracts and skeletons | Each vertical has a running stub that matches `contracts.md`; the Android toolchain is installed; research lands; Sid decides language, voice provider and store |
| **H1-H3** | **One voice turn end to end** | On the emulator: tap, speak, STT, guard, brain (context fetched, tool chosen), TTS, she hears the answer. Latency logged per stage. Context engine v1 plus first benchmark numbers. Family mode can add people and consent |
| **H3-H5** | Modes | Auto: call, YouTube, photos, camera-explain through intents, plus **one** accessibility-driven flow (e.g. cab booking) that stops at payment. Instruct: overlay highlights. Guardian: notification scam flag, warning, family alert. Emergency flow. Context v2: graph plus hybrid plus rerank, multi-tenant |
| **H5-H6** | Speed | Streaming everywhere, instant acknowledgements, measured time-to-first-audio p50/p95, latency and recall charts |
| **H6-H8** | Ship | Landing page, polish, 10+ full demo runs, fix every flake, results table |

## Demo beats (what has to be flawless)

1. "Hi Maga": she's greeted warmly, in her language.
2. "Call Ravi": it knows who Ravi is (context) and calls.
3. "Put on bhajans": YouTube plays.
4. "What is this?": the camera opens, Maga coaches her to hold it steady, then explains the medicine strip.
5. A scam SMS arrives: Maga warns her and the son gets an alert.
6. "Book a cab to the temple": auto mode, which stops at payment and asks.
7. "My chest hurts": calm questions, an immediate family alert, and an offer to call the son.

## Rules

- **Local first.** Everything runs on this machine. Cloud is for model inference only (Bedrock, OpenAI, Sarvam).
- **One generalist engine.** Nothing Maga-specific inside `context/`, `brain/` core, or `voice/`. Maga lives in a persona pack and in the app.
- **Every claim gets a number from `bench/`.**
- **Reliability over breadth.** If a beat flakes, cut scope, not quality.
