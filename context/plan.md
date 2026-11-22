# Build plan (source of truth)

## Live status (updated by lead at every check-in)

**Last update:** 2026-11-22 ~09:10 IST. **Demo = cab + medicine (DECISIONS 57).** **Son's app v3 is live** on :10000 (context/design/web-v3.md, Sid's answers): white + apple green, Instrument Serif + Geist, a slim glowing rail. **Home:** 'Good morning, Siddarth.' with rich parent cards (medicine ring, LLM brief, mini day path, Maga did, nudge) and 'Today across the family'. **/parent/[id]:** glowing day path, medicine rings + 7-day strip, conversations in Hindi + English with expert tags. **Memory:** react-force-graph of engine.graph (context 4fcebdf: 19 clean nodes), distribution, question replay with particles, 'Places she goes'. **Experts:** 12 (3 live + a user-made one, 9 'Soon'), Make an expert with a Maga-written draft (experts.draft 97c3fbb, POST /v1/experts/draft) and a live build; detail pages with proof bars, ask-live, sources, uses. **Chat dock** on every page: book a ride (place chips + Auto/Cab) and remind medicine as family tasks with an inline phone frame and Book it/Not now; questions go to POST /ask (an answer + 'What Maga looked at'). Backend: /brief (LLM sentence + rule nudges), /translate, /memory/graph, /ask, /experts/{name}/uses, /experts/draft, 204 /screen. **Before recording:** re-run bench/demo/seed_day.py (backend stopped) so the replay shows only her questions. Pixel off (Sid). Parked round-2 phone fixes: stale Uber node ids, gate on Clear/Choose, daughter gender, ghost taps (experts c67923e already fixed 'नन', kal/parso and the empty fare). Open: refresh ~/.aws.

| Vertical | Worktree | State | Next |
|---|---|---|---|
| lead | `builders-26-sidd` (main) | **Round 5 landed (except voice):** son's web app **'Maga for Family'** live at https://shawarma.chipmunk-balance.ts.net:10000/ (Letters from home, Set up + QR, Care settings, Experts gallery, What Maga knows, History; owner-gated). Backend: pairing, experts list + per-parent enable (amma/appa: health, youtube, groceries, finance), memory view + forget, letters, action refs, nudges, the open_maps routing fix. Context: past refs, learned prefs, 'now' item, dose dedupe; read p50 4.1 ms; 100k memories recall 0.94; 1,000 households 0 leaks; adversarial 23/23. Experts: YouTube (1-1.9 s) + Groceries + registry. Frontend: QR pairing + onboarding + YouTube fresh-start/tap-first. Brain: enabled-experts routing, past refs, one-task auto | Voice STT fix → restart → final Pixel run → landing + video |
| backend | `builders-26-sidd-backend` | **Real voice turn works server-side:** Sarvam STT, OpenAI brain, context engine, Sarvam TTS. 'रवि को फ़ोन लगाओ' gets 'रवि को phone लगा रहा हूँ, अम्मा' plus `call_contact` with the number from context. **ttfa 1.92 s warm** (STT 849 + context 2 + brain 745 + TTS 257 ms), 4.39 s cold. Cached 'हाँ माँ' plays at 800 ms; 11 tests | Warm the connections (kill the cold start), deletes into context, a 5-turn ttfa table in `bench/results/ttfa.md` |
| experts | `builders-26-sidd-experts` | **Done:** expert cards + `experts build`; **Health & Medicine** (24 sources: 12 Wikipedia, 9 NHS/MedlinePlus, 3 YouTube + Amma/Appa prescriptions → 656 chunks) live on :8700 via brain routing + `POST /v1/experts/health/ask`. **Eval, base GPT-5.5 vs expert (40 q, 21 Hindi):** correct 62→76%, cites a source 25→92%, safe 78→98%, dose traps/red flags 58→92%, emergency alert 5/6, answer tokens 240→84. **Money & UPI** expert from finance.yaml: correct 58→83%, grounded 50→100% (built live too, 208 chunks). ride.yaml = teaser card | Optional: build ride; finance in Maga routing |
| web | `builders-26-sidd-web` | **Live, redesigned (DECISIONS #49, `context/design/web-design-plan.md`):** calm premium care (cotton, indigo ink, marigold, tulsi, sindoor; Newsreader + Instrument Sans + Mukta), shadcn sidebar with Amma/Appa switcher, Today with the day arc + status sentence, Experts rows + sheet (eval bars, Try-it with sources), Set up stepper + pairing panel, What Maga knows, Conversations, Medicines, Settings, Alerts and letters. Commits a0f3f5c, 22b0c3c, 0a9a0d4. Serve: `cd web && bun install && ./run` → https://shawarma.chipmunk-balance.ts.net:10000/ | Done; polish on request |
| voice | `builders-26-sidd-voice` | STT fix live (e747e0d, 190501a; 0 failovers in a 36-min soak). **DECISIONS 51:** son persona, Sarvam rahul (pace 0.9, temp 0.3) is the default TTS (first audio 383-550 ms after the first brain token); ElevenLabs multi-key failover (`ELEVENLABS_API_KEYS`, Sarvam as the last fallback, 6e4b014). After Sid's upgrade: `cd server && uv run python -m voice.lab el-indian` (Amit Gupta, Raju; ~1,100 credits) | Waiting on Sid's ElevenLabs upgrade + keys |
| brain | `builders-26-sidd-brain` | **On main:** OpenAI gateway (gpt-5.4-mini / gpt-5.5), rule routes for call gate, instruct how-tos, camera and media_control; Devanagari-only Hindi + a calm-son persona; situation-aware. **Guard recalibrated (1718bcb):** benign everyday notifications FPR **0.0%** (was 2.1%, 187 msgs), scam recall **0.95** at precision **0.99** (fresh disjoint 400); known contacts safe unless a strong rule hits; confidence-gated (unsure scam becomes silent suspicious) | Wake word; polish |
| context | `builders-26-sidd-context` | **Round 4 done (→22c3dc6):** household (shared family file + per-person files), structured profile, intent routing (28/28), household recall 1.000 at 191 tokens, 0 elder-to-elder leaks, relation resolution 12/12 phrased for the asker (bf3fbb9), events from speech ('ले ली' → dose taken), episodic recall 1.000, Maga set 0.990 at 431 tokens, multi-tenant 0/118 leaks; p50 ~8 ms under load. RESULTS.md | — |
| frontend | `builders-26-sidd-frontend` | **Round 6: parent app redesigned (cef1840)** in the web design system: Mukta, cotton/indigo/marigold; home with greeting, plain-words connection, 'आप कह सकती हैं' examples, captions, a marigold talk button with listening/thinking/speaking states; reminder card; calm full-screen scam/emergency; scanner-first onboarding (a11y tick bug fixed); marigold pointer. Emulator only. QR pairing PASSED on the Pixel (deep link) | Real guardian name in the examples (not 'Ravi'); then the Pixel run |

**Decided:** English + Hindi; a Sarvam chain with an English pivot; a standard voice; our own SQLite context engine; Kotlin + Compose; Clicky-on-Android UX (DECISIONS 9-24). **Feature order after the core:** Clicky pointing → scam SMS guardian → 'Hey Maga' wake word → auto-mode cab booking (DECISIONS 25-29: alerts via Telegram plus the app, demo on the Pixel, placeholder family data until the demo, OpenAI as the default LLM). **Telegram:** @MagaNotifyBot is connected (token and chat ID in `.env`; a test alert was delivered; the backend picks it up on its next start). **Waiting on Sid:** Pixel adb connection (~5 PM).

## How to resume (if a session or credits run out)

1. `cd ~/Desktop/sidd/builders-26-sidd && git pull`, then read this file, `AGENTS.md`, `context/contracts.md` and `DECISIONS.md`.
2. See what's happening: `tools/board read -n 30` (or the dashboard at https://shawarma.chipmunk-balance.ts.net/), `git log --oneline -20`, and each `../builders-26-sidd-<handle>/.board/status.md`.
3. Continue a vertical: `tools/session <handle>` opens its worktree and starts Claude with its role. Worktrees and branches are `lead` (main), `frontend`, `backend`, `brain`, `context` and `voice`.
4. Run things:
   - Backend (integration, main checkout): `tools/backend` (restarts it safely on 127.0.0.1:8700; log `server/data/backend.log`)
   - Emulator (headless): `~/Android/Sdk/emulator/emulator -avd maga -no-window -gpu swiftshader_indirect -no-audio &`
   - Dashboard: `tools/control/run`
   - Made experts from testing ('knee-pain-exercises'; 'diabetes-diet' already removed 2026-11-21): optionally remove `server/data/experts/cards/<name>.yaml` + `server/data/experts/<name>/` and drop them from experts_enabled before the demo, so 'Diabetes diet' can be built live on stage
   - Rides: `ride` is enabled for amma/appa via the settings API (not in seed.local.json, so a reseed drops it; add 'ride' to experts_enabled there on demo day)
   - Son's web app: `cd web && bun install && ./run` (https://shawarma.chipmunk-balance.ts.net:10000/)
5. Keys live in `.env` (Sarvam with 500 credits, OpenAI), and AWS credentials in `~/.aws` (temporary; refresh them from the event dashboard).

This supersedes `brief.md` wherever they differ. `brief.md` still holds the principles (consent, honest numbers, reliability, latency, safety) and the hackathon rules. Written 2026-11-21; build window is **~8 hours**, then polish, videos and slides before the Sunday 2 PM freeze.

## Demo-day checklist (real data swap)

1. Put real photos in `server/data/family/photos/<Person>/` (gitignored). Until then, `GET /v1/tenants/maga/photos` serves the committed placeholders.
2. Write `server/data/seed.local.json` with the real `users`, `people`, `routines` and `settings` (people/routine rows may carry `"user"`; settings is `{user: {k: v}}`). Changing it wipes and reseeds the maga tenant on the next backend start; alerts and consent are kept.
3. **Delete `server/data/context/maga/`** at the same time, so the fake family leaves the context engine, then restart the backend.
4. Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in `.env` so alerts buzz the son's phone.
5. Clear test alerts (`DELETE FROM alerts` in server/data/maga.db, or reseed) so the 8 PM summary only reflects the demo day.
6. Set `TTS_PROVIDER=elevenlabs` (+ `ELEVENLABS_VOICE_ID`) for the live demo; Sarvam stays the fallback.
7. Switch the app to the Pixel and run every demo beat 3 times.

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
