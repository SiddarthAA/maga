# Decisions

Running log of what we chose and why (owned by `lead`; other sessions post `DECISION:` on the board). Newest at the bottom. Status is **decided**, **pending Sid**, or **revisit**.

| # | Date | Decision | Why | Status |
|---|---|---|---|---|
| 1 | 2026-11-21 | Repo layout: `android/`, `web/`, `server/`, `bench/`, with `context/` as the docs folder | Follows the brief's suggestion; `context/` already holds the brief and the AWS inventory | decided |
| 2 | 2026-11-21 | Six Claude sessions (`lead`, `voice`, `memory`, `android`, `web`, `bench`), each in its own git worktree, owning disjoint folders (see `AGENTS.md`) | Solo build; parallel sessions with no file conflicts; the brief says one owner for architecture | decided |
| 3 | 2026-11-21 | Sessions push straight to `main` (rebase, no PRs) | Sid's call: continuous integration, zero PR overhead; folder ownership prevents conflicts | decided |
| 4 | 2026-11-21 | Coordination through the agent board: pinned issue #2 and `tools/board`, adapted from `azizu06/hackathon-agent-board` for one GitHub account (handles from branch names, `#handle` tags) | Handoffs between sessions without Sid relaying; a durable log he can read from his phone | decided |
| 5 | 2026-11-21 | Cloud: AWS `us-west-2` (fallback `us-east-1`); Bedrock models through `us.*` inference profiles | The event account only allows those two regions; Bedrock invokes are exempt, so cross-region profiles work | decided |
| 6 | 2026-11-21 | Secrets in a gitignored `.env`, symlinked into each worktree; AWS credentials in `~/.aws` | The brief says never commit secrets | decided |
| 7 | 2026-11-21 | Credits available: AWS (event account), OpenAI, Sarvam (100 credits). Spend Sarvam on measurement, not exploration | 100 credits is a small budget | decided |
| 8 | 2026-11-21 | Develop local first; pick the deploy target later (candidates: AWS Lambda or Fargate, see `context/README.md`) | The brief says local first; live voice streaming may need Fargate rather than Lambda | revisit after Phase 1 |
| 9 | 2026-11-21 | Demo language (Hindi or Kannada) | Decided from Phase 0 measurements | **pending Sid** |
| 10 | 2026-11-21 | Voice provider(s) and the voice-cloning gate (§6d) | Needs `voice`'s measured matrix | **pending Sid** |
| 11 | 2026-11-21 | Memory store (Kuzu, Postgres + pgvector, or Neo4j) | Needs `memory`'s comparison | **pending Sid** |
| 12 | 2026-11-21 | Backend language and framework | `lead` proposes this in Phase 0 alongside the provider interfaces | pending (lead) |
| 13 | 2026-11-21 | Control dashboard `tools/control` (Next 16 + shadcn), kept minimal: one feed (Sid, `lead`, and anything tagging `#sid`), one input, and a dot per session showing whether it is running. Served tailnet-only over HTTPS at `https://shawarma.chipmunk-balance.ts.net/` (`.ts.net` is HSTS-preloaded, so plain HTTP never loads), and only Sid's Tailscale login gets in | Sid manages six sessions from his Pixel without opening each terminal; reuses the board, so there's no new backend | decided |
