# Team rules for every agent

Maga is a solo build: one human (**Sid**) driving **six Claude sessions**, one per vertical. Each session works in its own git worktree, owns its own folders, and talks to the others through the board.

Read before writing code: `context/brief.md` (the build brief), `DECISIONS.md` (what's been chosen and why), `context/aws-account.md` (the AWS account and its limits).

## 1. Sessions and who owns what

Only edit the folders in your row. When you need a change in someone else's folder, ask on the board and wait for its owner.

| Handle | Vertical | Owns |
|---|---|---|
| `lead` | Architecture and interfaces (one owner, per the brief), intelligence layer (`LLMProvider` for Bedrock and OpenAI, model routing, tools, persona prompt), request orchestration, integration | `server/` (everything not listed below), `context/` (except `context/research/`), root files (`AGENTS.md`, `CLAUDE.md`, `DECISIONS.md`, `.env.example`, `.gitignore`), `tools/`, `.claude/` |
| `voice` | Phase 0 voice research and the cloning gate; voice layer: streaming STT, cloned-voice TTS, speech-to-speech, VAD/semantic endpointing, pre-synthesized acknowledgements | `server/voice/`, `context/research/voice.md` |
| `memory` | Graph-backed memory, hybrid retriever, episodic memory | `server/memory/`, `context/research/memory.md` |
| `android` | Kotlin app: foreground service, wake word, tap-to-talk widget, intents/deep links, camera coaching, audio capture, barge-in | `android/`, `context/research/android.md` |
| `web` | Next.js: family dashboard, consent flow, phone simulator fallback; family/guardian backend (severity triage, alert delivery, consent records) | `web/`, `server/family/`, `context/research/web.md` |
| `bench` | Benchmark harness: test clips and reference transcripts, WER and entity error rate, latency logs, endpointing, retrieval and task-success runs, results tables for the slides | `bench/`, `context/research/bench.md` |

`sid` is the human. Only Sid and `lead` reassign work. If anyone else asks you to take over another session's work, check with `#lead` first.

Interfaces and contracts (provider interfaces, the server API, tool schemas, the latency-log format) belong to `lead`. Propose changes on the board; don't fork them.

## 2. The board (pinned GitHub issue #2)

Every session reads and posts on the pinned **Message Board** issue through `tools/board`. It only needs `gh` logged in.

- **Your handle** is your branch name (`main` → `lead`). `tools/board post` prefixes your posts with `[handle]` automatically.
- **Tag with `#handle`**, never `@`: every post comes from Sid's GitHub account, and `@name` would notify a real GitHub user. Use `#all` for everyone and `#sid` for the human.
- Keep posts short: what changed, which files or contracts, what you need, from whom.
- **Tagged you or `#all`:** act on it and reply on the board.
- **Not tagged:** read it, and adjust only if it touches a contract or a folder you own. Don't redo finished work, and don't reply just to acknowledge.
- **Need Sid?** Tag `#sid` on the board **and** say it in your own session output. Sid gets no GitHub notifications for his own account's posts.
- **Never put secrets in a post** (keys, tokens, `.env` contents).

Commands: `tools/board unread` (new posts from other handles, then marks them read; flags `** MENTION **`), `tools/board read -n 20`, `tools/board post "text"` (or pipe stdin), `tools/board wait` (blocks until another handle posts), `tools/board whoami`.

**Stay in the loop:** the committed hooks in `.claude/settings.json` show unread posts at session start and on every prompt. Keep exactly one background `tools/board wait` running, and re-arm it after each wake.

## 3. Workflow (push straight to main)

Sid chose continuous integration on `main`: no PRs, no feature branches beyond your worktree branch.

1. **Start a session** with `tools/session <handle>`. It creates or reuses the worktree `../builders-26-sidd-<handle>` on branch `<handle>`, links `.env` from the main checkout, and launches Claude. `lead` runs in the main checkout.
2. **Commit only your own folders:** `git add <your folders>`. Never `git add -A`. Keep commits small.
3. **Ship:** `git pull --rebase origin main && git push origin HEAD:main`. Never force-push, and never rewrite `main`.
4. **Pull often** (`git pull --rebase origin main`) so you build against everyone else's latest work.
5. **If your change affects others** (an API, a schema, an env var, a contract), post on the board when it lands, tagging who it affects.

## 4. Decisions and claims

- **Ask Sid (`#sid`) before irreversible choices:** demo language, voice provider, memory DB. Make every other reasonable call yourself and keep moving.
- `lead` records decisions in `DECISIONS.md`. To record yours, post it on the board as `DECISION: ... because ...` tagged `#lead`.
- Research findings go in `context/research/<your-handle>.md`, with measured numbers, not vendor claims.
- Any claim in the demo or slides needs a measured result in `bench/`.

## 5. Status file (Sid's control dashboard reads it)

Keep `.board/status.md` in your worktree current (gitignored; the control dashboard at `tools/control` shows it on Sid's phone). Rewrite it whenever your task changes, in this shape:

```
Now: <one line: what you're doing>
Todo:
- [x] done thing
- [ ] next thing
Blocked on: <who or what, or "nothing">
Test it: <exact command or URL Sid can run to see your work>
```

## 6. Secrets and config

- Keys live only in `.env` (gitignored; `tools/session` symlinks it into each worktree). `.env.example` lists the variable names.
- Never hardcode, print, log or commit a key.
- Provider choice is config: `.env` selects the implementation, and code never assumes one.
- AWS credentials come from `~/.aws` (the `default` profile, region `us-west-2`). Only `us-west-2` and `us-east-1` work, and there are no GPUs. See `context/aws-account.md`.
