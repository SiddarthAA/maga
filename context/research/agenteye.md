# AgentEye

## Live telemetry (`server/core/agenteye.py`)

Every live turn, family task, model call, device tool, guard check, context read, expert and screen-agent run goes to
Sid's local AgentEye stack as NDJSON (`POST $AGENTEYE_URL/events`). The code is `server/core/agenteye.py`: stdlib only,
a no-op unless `AGENTEYE_URL` and `AGENTEYE_KEY` are set (`.env`; `AGENTEYE_ENV=dev`).

### How to view it

- Live: http://localhost:42000/builders-26/live (environment filter **dev**). Sessions page for the rolled-up runs.
- A turn is a session named `turn-<tenant>-<user>-<ws session>-<n>`, e.g. `turn-maga-amma-s-1a2b3c4d-3`.
- A family task is `task-<task id>`. Model calls outside both (extraction briefs, day summaries, notification guard
  checks) land in `bg-<YYYY-MM-DD>`, agent `background` (it has no `agent_end`, so it stays open).
- The key is write-only: reads with it return 403. Look in the dashboard.

### What is emitted where

| Hook | File | Session / agent | Events |
|---|---|---|---|
| `@traced_turn` on `Session.turn` | `server/api/session.py` | `turn-...` / `maga` | `agent_start{goal: her words (+ English pivot), user, lang, mode}` ... `agent_end{outcome: success / failure / cancelled, summary: Maga's spoken reply}` |
| `agenteye.error()` in the brain-failed handler | `server/api/session.py` | current run | `error{error_type, message, traceback}`; the turn ends as `failure` |
| `@traced_tool` on `Session.tool` | `server/api/session.py` | current run | `tool_use{tool_name, tool_call_id, input}` / `tool_result{output, ok, error, duration_ms}` for every tool (device and server). A `confirm` becomes `human_wait{input_id, prompt}` / `human_input{response: yes / no / her words, via}` |
| `@traced_guard` on `Session.check` | `server/api/session.py` | current run (`bg` for notifications) | `hook_triggered` / `hook_completed{hook_name: guard, outcome: allow / modify / deny, verdict{risk, reason, confidence}}` |
| `@traced_retrieve` on `Session.retrieve` | `server/api/session.py` | current run | tool `context.retrieve`: input = query, output = `{intent, items, used_tokens, budget, latency_ms, memo, entities, top}` from the pack's trace dict |
| `model_stream` in `llm.stream` | `server/brain/llm.py` | current run | `model_request{model, system, messages (last 12), tools}` / `model_response{model, input_tokens, output_tokens, stop_reason, content, tool_calls, duration_ms}`. Tokens come from OpenAI `stream_options.include_usage` and Bedrock's `metadata` event |
| `@traced_auto` on `Brain._auto` | `server/brain/brain.py` | same session / `screen-agent`, `parent_id` = the agent it ran under | `agent_start{goal}`; its `read_screen` / `ui_action` / `open_app` steps (via `Session.tool`) and its screen LLM calls are attributed to it; `agent_end{outcome, summary: booked / the reason it stopped}` |
| `@traced_expert` on `experts.ask` | `server/experts/runtime.py` | same session / `expert:<name>`, `parent_id` = caller | `agent_start{goal: question, origin}` ... `agent_end{outcome, summary: answer or plan, risk}`. Covers the runtime cards (ride, youtube, groceries) |
| `enter()` in `tasks.run`, `task_state()` in `tasks.update` | `server/api/tasks.py` | `task-<id>` / `family-task` | `agent_start{goal: the son's request, expert, asker}`; `needs_approval` = `human_wait{prompt}`, the next state = `human_input{response: approved / declined}`; done / failed / declined / cancelled = `agent_end` |

The run a piece of code belongs to rides in a `ContextVar` (`agenteye.RUN`), so `llm.py` and `Session.tool` never need
a session argument. The screen agent sets it while the consumer iterates the auto loop, which is why its device steps
land under `screen-agent`.

### Safety and cost

- Never blocks a turn: `emit()` only enqueues (bounded at 5,000, dropped when full). A daemon thread posts batches every
  ~1 s or 50 events, 3 s timeout, one retry on a 500. Errors go to a debug log line, never into the caller; the debug
  line also reports `accepted` / `skipped`.
- Trimmed: strings to 4 KB, lists to 50 items, events over 100 KB replaced by a stub (a 422 would drop the batch).
  Screens (`{nodes: [...]}`) become `{screen: app, nodes: count, labels: first 12}`; base64 blobs become `[blob N chars]`.
- Redacted: the values of every env var named like KEY / TOKEN / SECRET / PASSWORD, `sk-...`, `AKIA...`, JWTs, `Bearer ...`,
  hex runs of 32+ characters; dict keys like `api_key`, `token`, `authorization`, `headers`, `env` are dropped.

### Measured

- Smoke test 2026-11-22, one synthetic turn (start, guard pair, context pair, model pair, open_ride pair, end) through
  the emitter against `127.0.0.1:42080`: `{"accepted": 10, "skipped": 0}`.
- `api/tests/test_session.py` + `test_tasks.py` with the emitter on and a local stub: 197 events, 0 missing a required
  field; turns, tools, confirms, guard, context and family tasks all paired.
- Test suites `api brain experts core`: 198 passed with the emitter off, and 198 passed with it on (pointed at a dead port).

### Not covered yet

- `context/extract.py` calls OpenAI/Bedrock directly (not `llm.stream`), so the write-path extraction has no model events.
- `known_facts` in `context.retrieve` is null: the engine computes it only for its X-ray record, not on the pack.
- A family task whose session drops mid-run (CancelledError) never gets an `agent_end`.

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
