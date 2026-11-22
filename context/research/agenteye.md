# AgentEye

## Importing past activity (`tools/agenteye_import.py`)

One stdlib script loads all of Maga's history into the local AgentEye stack (`AGENTEYE_URL`, write-only
`AGENTEYE_KEY`, `AGENTEYE_ENV=dev`, all from `.env`). Run it with `python3 -I tools/agenteye_import.py [--dry-run]
[--only screen,context,tests,backend,transcripts] [--out DIR]`. Converted JSONL is written to `--out` (default
`$TMPDIR/agenteye-import`, keep it out of the repo). Each converted file is dry-run through
`/events/import?format=agenteye`, then sent to `/events` in batches of 500.

| source | agent_id | sessions | events (2026-11-22 11:30 IST run) |
|---|---|---|---|
| Claude Code transcripts (`~/.claude/projects/<repo-slug>*`: lead + 25 subagents + the context worktree) via `POST /events/import` | `claude-builders-26-sidd` (lead), `claude-context`, `claude-<subagent description slug>`, e.g. `claude-brain-vertical`, `claude-pixel-tester`, `claude-web` | 28 | 12,938 accepted, 0 skipped |
| `server/data/auto_runs/*.jsonl` (one session per file: `ui_action` tool_use/tool_result per step, stuck/blocker as `error`) | `screen-agent` | 10 | 303 |
| context-engine `trace` table, tenants maga + e2e (one session per user per day, `context.retrieve` pairs) | `context-engine` | 5 | 630 |
| `bench/demo/pixel-r*.jsonl`, `medicine*.jsonl` (one session per test row) | `pixel-tester`, `e2e-tester` | 261 | 1,672 |
| `server/data/maga.db` activity + critical alerts, tenant maga (one session per user per day) | `maga` | 1 | 196 |

What to know:
- **The import endpoint has no agent-name parameter.** A subagent's agent_id comes from the `agent-*.meta.json`
  sidecar, which an upload doesn't carry, so it falls back to the transcript's `attributionAgent` (always
  `general-purpose`). The script rewrites `attributionAgent` in the uploaded copy to the slug of the meta
  description, so the dashboard shows `claude-brain-vertical` and not 25 x `claude-general-purpose`.
- **The 32 MiB uncompressed limit:** the lead transcript (67 MB), web (65 MB) and frontend (44 MB) are over it, so
  the uploaded copies drop image blocks and trim long strings until they're under 24 MiB. Every other transcript
  goes up unchanged apart from the rename and the secret scrub.
- **Secrets:** every `.env` value whose name has KEY/SECRET/TOKEN/PASSWORD is replaced with `[redacted:env]`
  before upload. The server redacts its own pattern set on top of that (37 hits in the lead transcript).
- **Re-runs are idempotent.** The server skips a transcript session whole once it exists, so a transcript
  imported while its agent was still running (lead, pixel tester, e2e, frontend, the AgentEye agents) stays a
  snapshot from 11:30 IST. Capture new sessions with the live hooks. Converted events are deterministic and
  de-duplicated by content. Ceiling: a context/backend day that grows between runs gets its new events plus a
  second `agent_end`. Auto-run files modified in the last 5 minutes are skipped until a later run.
- Test outcomes: medicine rows use their `ok` field. pixel-r1 uses the PASS/FAIL verdicts in `bench/demo/pixel-r1.md`.
  pixel-r2/r3 rows have no recorded verdict, so they are `failure` when Maga said she got stuck (`अटक`) and
  `unknown` otherwise.
