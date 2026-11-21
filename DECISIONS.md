# Decisions

Running log of what we chose and why (owned by `lead`; other sessions post `DECISION:` on the board). Newest at the bottom. Status is **decided**, **pending Sid**, or **revisit**.

| # | Date | Decision | Why | Status |
|---|---|---|---|---|
| 1 | 2026-11-21 | Repo layout: `android/`, `web/`, `server/`, `bench/`, with `context/` as the docs folder | Follows the brief's suggestion; `context/` already holds the brief and the AWS inventory | decided |
| 2 | 2026-11-21 | ~~Six sessions `lead`, `voice`, `memory`, `android`, `web`, `bench`~~ (superseded by #15) | | superseded |
| 3 | 2026-11-21 | Sessions push straight to `main` (rebase, no PRs) | Sid's call: continuous integration, zero PR overhead; folder ownership prevents conflicts | decided |
| 4 | 2026-11-21 | Coordination through the agent board: pinned issue #2 and `tools/board`, adapted from `azizu06/hackathon-agent-board` for one GitHub account (handles from branch names, `#handle` tags) | Handoffs between sessions without Sid relaying; a durable log he can read from his phone | decided |
| 5 | 2026-11-21 | Cloud: AWS `us-west-2` (fallback `us-east-1`); Bedrock models through `us.*` inference profiles | The event account only allows those two regions; Bedrock invokes are exempt, so cross-region profiles work | decided |
| 6 | 2026-11-21 | Secrets in a gitignored `.env`, symlinked into each worktree; AWS credentials in `~/.aws` | The brief says never commit secrets | decided |
| 7 | 2026-11-21 | Credits available: AWS (event account), OpenAI, Sarvam (100 credits). Spend Sarvam on measurement, not exploration | 100 credits is a small budget | decided |
| 8 | 2026-11-21 | Develop local first; pick the deploy target later (candidates: AWS Lambda or Fargate, see `context/README.md`) | The brief says local first; live voice streaming may need Fargate rather than Lambda | revisit after Phase 1 |
| 9 | 2026-11-21 | Demo language (Hindi or Kannada) | Decided from Phase 0 measurements | **pending Sid** |
| 10 | 2026-11-21 | Voice provider(s) and the voice-cloning gate (§6d) | Needs `voice`'s measured matrix | **pending Sid** |
| 11 | 2026-11-21 | Context engine store(s) | Research agent's comparison in `context/research/context-engines.md`, then `context` proposes | **pending Sid** |
| 12 | 2026-11-21 | Backend: Python 3.12 + FastAPI + uvicorn, one `uv` project at `server/` | Best ecosystem for audio, ML and Indic models and for the benchmark harness; typed with dataclasses/pydantic | decided |
| 13 | 2026-11-21 | Control dashboard `tools/control` (Next 16 + shadcn), kept minimal: one feed (Sid, `lead`, and anything tagging `#sid`), one input, and a dot per session showing whether it is running. Served tailnet-only over HTTPS at `https://shawarma.chipmunk-balance.ts.net/` (`.ts.net` is HSTS-preloaded, so plain HTTP never loads), and only Sid's Tailscale login gets in | Sid manages six sessions from his Pixel without opening each terminal; reuses the board, so there's no new backend | decided |
| 14 | 2026-11-21 | **Pivot:** the product is a multi-tenant **context engine** (the moat); Maga is the showcase tenant, with instruct, auto and guardian modes. `context/plan.md` is the source of truth | Sid's problem statement: context is king; one engine adapts to many use cases | decided |
| 15 | 2026-11-21 | Sessions: `lead`, `frontend`, `backend`, `brain`, `context`, `voice` (owner table in `AGENTS.md`) | Matches the plan's verticals; the web dashboard is dropped because the app carries both elder and family sides | decided |
| 16 | 2026-11-21 | App: Kotlin + Jetpack Compose, tested on the `maga` emulator (API 35, Play Store image) and the Pixel | Wake word, foreground service, AccessibilityService and NotificationListener are first-class in native code | decided (Sid can veto) |
| 17 | 2026-11-21 | "Equal AI hook" means our own guard on every input (her speech, notifications, screen text), plugging in an Equal AI API if research finds one | Safety check before anything acts; vendor-neutral | pending research |
| 18 | 2026-11-21 | Contracts: `context/contracts.md` + `server/core/` (WebSocket protocol, Python interfaces, tool list, latency log) | Lets five sessions build in parallel and still plug together | decided |
