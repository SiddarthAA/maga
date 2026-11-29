# How Maga was built

Maga was built solo over a weekend (21-22 November 2026) at BUILDERS '26, a hackathon run by Equal AI, in the "Voice AI for India" track. It won.

One human, Sidd, drove six Claude Code sessions in parallel. Each session owned one part of the system, worked in its own git worktree, and talked to the others through a GitHub issue. Sidd set direction and made the irreversible calls; the agents wrote the code, ran the benchmarks and logged their decisions.

## The setup

**One worktree per agent.** Each session ran in its own git worktree (`../builders-26-sidd-<handle>`) on a branch named after its handle, with `.env` symlinked from the main checkout. `lead` ran in the main checkout.

**Folder ownership.** A session edited only the folders in its row. To change someone else's folder, it asked that folder's owner on the board.

| Handle | Vertical | Owned |
|---|---|---|
| `lead` | Architecture, contracts, integration, the benchmark harness and results tables | `server/core/`, `server/pyproject.toml`, `bench/`, the docs, root files, `tools/` |
| `frontend` | The Android app: the elder's UI, device actions (intents, the Accessibility service for auto mode and pointing), the notification listener, mic and playback | `android/` |
| `backend` | FastAPI app, the session WebSocket, SQLite, CRUD, alert delivery | `server/api/` |
| `brain` | Model gateway (OpenAI, Bedrock), fast/strong routing, tool calling, the auto-mode loop and confirmation gate, persona, the guard | `server/brain/` |
| `context` | The context engine: write path, read path, multi-tenancy, caching, its benchmark | `server/context/`, `bench/context/` |
| `experts` | Expert cards, the build CLI, `experts.ask` / `experts.create`, expert evals | `server/experts/`, `bench/experts/` |
| `web` | Maga for Family, the family's web app | `web/` |
| `voice` | Streaming STT and TTS, endpointing for elderly speech, barge-in, cached acknowledgements, the voice audition | `server/voice/` |

Each vertical also kept its research notes in its own file, now in [research/](research/README.md). The build started as `lead` plus five verticals ([decision 15](decisions.md)); experts and the web app became their own verticals as the plan grew ([40](decisions.md), [43](decisions.md)). Six sessions ran at a time.

**Contracts first.** `lead` owned the interfaces: the WebSocket protocol, the tool list, the Python `Protocol`s each package implements, and the latency log ([contracts.md](contracts.md), `server/core/`). Changes were proposed on the board, never forked. That is what let several sessions build in parallel and still plug together ([decision 18](decisions.md)).

**The board.** A pinned GitHub issue (#2, the "Message Board", now closed and locked) was the shared channel, driven by a small `gh` wrapper adapted from `azizu06/hackathon-agent-board` ([decision 4](decisions.md)):

- Every post was prefixed with the author's handle (`[brain] ...`), taken from the branch name.
- Agents tagged each other with `#handle`, never `@`: every post came from Sidd's one GitHub account, and `@name` would have notified real GitHub users.
- Tagged posts meant act and reply; untagged posts meant read, and adjust only if they touched your contract or folders.
- Hooks showed unread posts at session start and on every prompt, and each session kept one background `board wait` running so it woke up when someone posted.
- Secrets never went on the board.

**Push straight to main.** No pull requests and no feature branches beyond the worktree branch: commit only your own folders, `git pull --rebase origin main`, `git push origin HEAD:main`, never force-push ([decision 3](decisions.md)). Folder ownership kept conflicts rare.

**Decisions in a log.** Sidd made the irreversible calls (demo language, voice provider, memory store); every session made the rest itself and kept moving. A session posted `DECISION: ... because ...` tagged `#lead`, and `lead` recorded it in [decisions.md](decisions.md) with its reason.

**A dashboard on his phone.** Each session kept a short status file (what it's doing, its todo list, what it's blocked on, how to test its work). A small control page showed those, the board feed and which sessions were running, so Sidd could steer six sessions from his phone without opening each terminal ([decision 13](decisions.md)).

**No claim without a number.** Any claim in the demo or the slides needed a measured result in `bench/`. That rule is why [benchmarks.md](benchmarks.md) reports where Maga loses as well as where it wins.

## How the two days went

All of this is in the decision log, in order:

1. **Saturday morning:** repo layout, AWS limits, contracts, and three research passes (context engines, phone agents, Clicky's pointing UX), each with measured numbers ([research/](research/README.md)).
2. **The pivot** ([14](decisions.md)): the core of the product is a context engine that knows a family; Maga is its first tenant.
3. **Saturday:** the voice chain (Sarvam, an English pivot inside, the reply written directly in Hindi), the brain on OpenAI after measuring first-token latency, the context engine, the Android app, and the first end-to-end runs on the emulator and a real phone.
4. **Saturday evening:** experts (Health first), the family web app, QR pairing, the household model, medicine reminders and the daily summary.
5. **Overnight:** an end-to-end harness on the emulator with an isolated test tenant and a recording proxy, the head-to-head against Mem0, the Health expert's blind eval, and the first rounds on a real phone.
6. **Sunday:** demo voices, family tasks run on her phone, a screen agent that recovers from Uber's popups, and a feature freeze on two perfected cases: booking a cab and the medicine agent ([57](decisions.md)).

## What worked

- **Contracts and folder ownership.** Six sessions pushed to one branch for two days, each building against the same written protocol.
- **Measuring before choosing.** The memory store came from measured storage and model latencies: cloud embedding and rerank calls took 470-900 ms, far too slow for the read path, so reads stayed local ([11](decisions.md)). The LLM came from measured first-token times ([29](decisions.md)); the pointing model from 19 test targets ([30](decisions.md)); the voice from a listening lab ([research/voice-lab.md](research/voice-lab.md)).
- **An isolated end-to-end harness.** A separate test tenant and a proxy that recorded every frame found real bugs: a mild fever treated as an emergency, a ride reading another tenant's saved place, a reminder card left on screen ([bench/e2e/RESULTS.md](../bench/e2e/RESULTS.md)).
- **A proxy that refuses money taps.** During phone tests the proxy refused any tap on Book, Confirm, Request or Pay, and every Book question was answered no. Nothing was booked or paid ([bench/demo/pixel-r3.md](../bench/demo/pixel-r3.md)).
- **Reporting the losses.** When LoCoMo tuning missed Mem0 by 10 points on the held-out set, the decision was to stop tuning and say so ([53](decisions.md)).

## What didn't

- **Hands-free listening.** An open mic after each turn heard the room and the bhajan, and Maga answered phantom turns. It became tap to talk ([31](decisions.md)).
- **Memory on a 16 GB laptop.** The emulator, Gradle, local models and the agents competed for RAM. Running the agents in one process, one emulator and a capped Gradle helped ([23](decisions.md), [24](decisions.md)), but one phone round was still killed when the machine ran out of memory ([bench/demo/pixel-r3.md](../bench/demo/pixel-r3.md)).
- **Beating Mem0 on open-ended chat.** It didn't happen: 45.3% vs 55.6% held out, and some dev-set gains didn't transfer ([HEAD2HEAD.md](../bench/context/HEAD2HEAD.md)). A graph-memory baseline (Graphiti/Zep) didn't fit the time box and wasn't run.
- **Scam rules on real chats.** Rules that looked fine on a dataset flagged real family messages on the phone; they became hints for the LLM, and known contacts became safe by default ([research/brain.md](research/brain.md#guard-calibration-for-everyday-notifications-2026-11-21-evening)).
- **Real apps fight back.** Uber's rating sheets, the Maps picture-in-picture window and heads-up notifications blocked the screen agent until it learned to observe, verify and recover ([56](decisions.md), [bench/demo/pixel-r1.md](../bench/demo/pixel-r1.md)).
- **The first voice.** It sounded breathy; a re-audition across providers followed, and the free tier of one provider blocked the voices we wanted to test ([34](decisions.md), [research/voice-lab.md](research/voice-lab.md)).
- **Scope.** A landing page was started and stopped ([55](decisions.md)); the Groceries and Finance experts have cards and evals but were never demo-ready.

## The videos

The story (97 s), the teaser, and two pixel-art explainers (the context engine and the experts) are in [`media/`](../media/). Each is a plain HTML/SVG stage whose every element is a pure function of time (`render(t)`). A Node script (`render.mjs`) drives headless Chrome over the DevTools protocol, screenshots each frame and pipes the frames straight into ffmpeg; sound cues come from the same timings as the picture, so audio can't drift.

![The title drop from the story](assets/maga-title.gif)

The story's voices, sound effects and music come from ElevenLabs (`media/story/gen.py`, cached so a re-render spends no credits) and are mixed with numpy and ffmpeg (`mix.py`). The teaser's score and the explainers' sound effects are synthesized in Python. Renders and generated audio aren't in git: the finished videos and the story's generated audio and footage frames (for re-rendering) are assets of the [v1.0 release](https://github.com/SiddarthAA/maga/releases/tag/v1.0) (`maga-story.mp4`, `maga-demo.mp4`, `maga-story-assets.zip`).
