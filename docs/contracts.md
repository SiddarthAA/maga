# Contracts

The interfaces every part builds against. During the build they were owned by `lead` and changed only through the board, never by editing around them; the sections below were added round by round. The code versions live in `server/core/contracts.py` and `server/core/latency.py`.

## Runtime layout

- **Backend:** Python 3.12, FastAPI + uvicorn, managed with `uv`. One project at `server/` (one `pyproject.toml`, one `uv.lock`). Run with `cd server && uv run uvicorn api.app:app --port 8700 --env-file ../.env`.
- Python packages inside `server/`: `core` (lead), `api` (backend), `brain` (brain), `context` (context), `voice` (voice). Import them as `from core.contracts import ...`.
- **Dependencies:** `uv add <pkg>` from `server/`. If a rebase conflicts on `uv.lock`, take either side and re-run `uv lock`.
- **Database:** SQLite at `server/data/maga.db` (gitignored), owned by `backend`. The context engine keeps its own stores under `server/data/context/`.
- **The app** talks only to the backend: `ws://<host>:8700/v1/session` and `http://<host>:8700/v1/...`. From the emulator, the host is `10.0.2.2`.

## Identity: tenants and users

- `tenant`: a use case or persona deployment, e.g. `maga`. Every stored row and every context item is scoped by tenant.
- `user`: a person inside a tenant, e.g. `amma`. The family member who sets things up is a user too, with role `guardian`.
- Every API call and WebSocket session carries both.

## WebSocket: `/v1/session?tenant=maga&user=amma`

Audio is **16 kHz mono PCM s16le**, both directions, in binary frames. Everything else is JSON text frames with a `type`.

**App → server**

| `type` | Fields | When |
|---|---|---|
| `start` | `mode: "instruct"\|"auto"`, `lang: "hi-IN"\|"kn-IN"\|"en-IN"` | Once, right after connecting |
| *(binary)* | PCM frames, ~20 ms each | While the mic is open |
| `end_of_speech` | n/a | Optional hint from on-device VAD; the server endpoints on its own too |
| `barge_in` | n/a | She started talking while Maga was speaking, so stop TTS |
| `tool_result` | `id`, `ok: bool`, `data: {}` | After executing a device tool |
| `screen` | `id`, `app`, `w`, `h`, `nodes: [{id, text, desc, cls, bounds:[l,t,r,b], clickable}]`, optional `jpeg_b64` | Answer to `read_screen`, for auto and instruct modes. Nodes are a **merged** list: one entry per clickable, labelled with its children's text, numbered `#n`. Add `jpeg_b64` (via `takeScreenshotOfWindow`, which excludes our overlay; long edge ≤1280 px) only when the tree is thin |
| `notification` | `app`, `title`, `text`, `ts` | Guardian: every incoming message or notification |
| `image` | `id`, `jpeg_b64` | Answer to `open_camera_and_capture` |
| `text` | `text`, `lang?` | A home button ('भजन लगा दो', 'गाड़ी बुला दो', 'रवि को फ़ोन लगाओ'): handled exactly like a final transcript of her turn (guard, context, brain, spoken reply); the server echoes it as a final `transcript`. Lead-approved (backend, after frontend e7a6cec) |
| `foreground` | `app`, `label`, `ts` | Whenever the app in front changes (from the AccessibilityService `TYPE_WINDOW_STATE_CHANGED`, debounced ~500 ms). Lets Maga know where she is |
| `media` | `app`, `state: "playing"\|"paused"\|"stopped"`, `title?` | Whenever an active media session changes (MediaSessionManager via the notification-listener grant), e.g. YouTube paused |

**Server → app**

| `type` | Fields | Meaning |
|---|---|---|
| `transcript` | `text`, `final: bool` | Live captions of what she said |
| `say` | `text` | Caption of what Maga is saying (sent alongside the audio) |
| `audio_start` / `audio_end` | n/a | Bracket the TTS PCM binary frames; the app stops playback on `barge_in` |
| `tool` | `id`, `name`, `args` | Run this device action and reply with `tool_result` (or `screen`/`image`) |
| `confirm` | `id`, `question` | Critical point: ask her out loud and on screen, then reply with `tool_result` `{ok, data:{confirmed}}` |
| `confirm_done` | `id`, `confirmed` | Server → app: a confirm was answered some other way (her voice, a timeout or a newer confirm replacing it). The app closes that card if `id` matches and sends nothing back. A tap on a card whose id is already done is ignored. `confirmed: null` when she said something that isn't yes/no at a brain confirm (e.g. 'कितना लगेगा?'): brain gets `{confirmed:null, heard}` and answers at the card |
| `alert` | `severity: "info"\|"attention"\|"critical"`, `text` | Shown in the family UI. Guardian warnings to her arrive as `say` |
| `state` | `status: "idle"\|"listening"\|"thinking"\|"speaking"\|"acting"`, optional `window_ms` | Drives the big button. **After a turn the server sends `idle`** and the app stops streaming mic audio until her next tap or wake word. It sends `listening` (with `window_ms`, default 6000) only when Maga just asked her something (a confirm, the emergency questions, a clarifying question); the app then listens for that window and returns to idle if she says nothing. **Never auto-listen after media starts** (`play_youtube`, `open_app` to a media app). Mic rules for the app: her tap/hold or the wake word sends `{"type":"listen"}` then PCM (an app-opened episode); **only `idle` closes the mic**; a `listening` WITH `window_ms` opens a window (starting when Maga's audio finishes playing); a bare `listening` (no `window_ms`, e.g. the server's answer to `listen`) only updates the button, and never opens or closes the mic |

## Tools

The brain calls these by name. **Device tools** go to the app as `tool`; **server tools** run in the backend.

| Tool | Where | Args | Notes |
|---|---|---|---|
| `call_contact` | device | `name` or `number` | The brain resolves the name to a number through context first |
| `play_youtube` | device | `query` | |
| `open_photos` | device | `person?`, `album?` | |
| `open_app` | device | `package` | |
| `media_control` | device | `action: "play"\|"pause"\|"next"\|"previous"` | Controls the active media session (resume a paused YouTube instead of re-searching) |
| `open_maps` | device | `query`, `mode: "search"\|"navigate"` | Opens Google Maps via intent (`geo:0,0?q=<query>` for search, `google.navigation:q=<query>&mode=w\|d` for directions), e.g. 'nearest temple', 'Apollo hospital'. Replies `{opened:true}` |
| `open_camera_and_capture` | device | `purpose` | Replies with `image` |
| `read_screen` | device | n/a | Replies with `screen` (accessibility node tree) |
| `ui_action` | device | `action: "tap"\|"type"\|"scroll"\|"back"\|"home"`, `node_id?`, `text?` | Auto mode. Never on a node the brain flagged as a payment or confirmation |
| `highlight` | device | `node_id` **or** `x`,`y` (screen px), `hint` | Instruct mode, Clicky-style: an arrow flies to the target and a ring stays until she taps it. Prefer `node_id`; `x`,`y` from a screenshot are snapped to the nearest clickable node on the device. **The app replies `tool_result` only when she taps the ringed node** (`{ok:true, data:{tapped:true}}`); backend times out after 30 s with `ok:false, error:timeout`, which the brain treats as 'repeat the hint more simply' |
| `confirm` | device | `question` | The critical-point gate (also sent as a `confirm` frame) |
| `alert_family` | server | `severity`, `summary` | |
| `remember` | server | `fact` | Writes to the context engine |
| `recall` | server | `query` | Explicit context lookup (most context is fetched automatically before the LLM runs) |

### Situation (what Maga knows about right now)

Backend keeps a per-session **situation** and prepends it to the `ContextPack` as items with `kind="situation"` (no interface change): the app in front, the media state, the last ~6 turns (her words and Maga's replies), and the last ~5 actions with their results ("played 'Hanuman Chalisa' on YouTube, now paused"). The brain must use it: "play it again" means `media_control(play)` if the same video is paused, not a new search; "what were we doing?" is answered from it. At the end of a conversation, the situation's turns are summarized into an episode for long-term memory.

### Hindi output script

Replies in Hindi are **fully in Devanagari, including English loanwords** (व्हाट्सऐप, यूट्यूब, ओटीपी, वीडियो, मेटफॉर्मिन), so captions and TTS stay consistent. Proper nouns keep their usual Hindi spelling (रवि, प्रिया). Numbers are spoken as words where the TTS mispronounces digits.

### Household and personal profile (DECISIONS 36-37)

- **Household:** `tenant` (e.g. `maga`) → `household` (e.g. `home`) → users with role `elder` (`amma`, `appa`) or `guardian` (`ravi`). Backend owns membership (`/v1/tenants/{t}/households`). The engine keeps a **shared family namespace** (`{tenant}/household-{id}`: people, relations, shared places and events) plus a **personal namespace per user** (`{tenant}/{user}`: her medicines, routines, preferences, episodes). `retrieve(tenant, user, ...)` fuses both; the interface is unchanged (the engine learns membership via `engine.set_household(tenant, household, members)`).
- **Profile kinds** (structured `write(..., kind, meta)`): `person` (name, relation-to-user, phone, aliases), `relation` (src, rel, dst), `medication` (name, dose, times, food, purpose, prescribed_by), `dose_event` (medication, taken/missed, ts), `condition`, `doctor`, `routine`, `preference`, `event`.

### Round-4 shapes (settled by lead)

- `transcript` and `say` frames carry `lang` (`hi-IN`|`en-IN`); the app sends `start{lang:"auto"}`.
- Medicine reminder = `say` + `confirm{id, question, kind:"reminder", medication:"Metformin 500 mg", user}`; the app answers `tool_result{ok:true, data:{confirmed:true|false}}` (voice 'ले ली' also confirms).
- Family REST (backend 52a74fd, base `/v1/tenants/{t}`): `GET /users?role=elder`; `/households` (+ members); **profile:** `GET|POST /users/{u}/profile/{section}` and `GET|PATCH|DELETE /users/{u}/profile/{section}/{id}` for section = `medications` ({name, dose, times:['HH:MM'], food, purpose, prescribed_by, spoken}) \| `relations` ({src, rel, dst}) \| `conditions` \| `doctors` \| `preferences`; rows come back as `{id, tenant, user, kind, data:{...}}`. **Dose log:** `GET /users/{u}/doses?since=<epoch s>` → `[{medication, status:"taken"|"missed", ts}]`. Routines stay under `/users/{u}/routines`.
- Experts: `POST /v1/experts/{name}/ask {question, tenant, user}` → `{answer, citations:[{title, url}], risk}`.

### Round-5 shapes (son's web app, pairing, experts per parent, memory view)

- **Pairing:** `POST /v1/tenants/{t}/users/{u}/pair` → `{code, expires_at, qr_payload}` where `qr_payload` = `maga://pair?host=<backend host>&tenant=<t>&user=<u>&code=<code>`; the app scans it and calls `POST /v1/pair/claim {code}` → `{tenant, user, name, lang, mode}` and stores them.
- **Experts per parent:** `GET /v1/experts` → `[{name, title, goal, built, sources, tools}]`; per-user setting `experts_enabled: [names]` (via `/users/{u}/settings`); brain routes only to enabled experts (default: health on).
- **Memory view:** `GET /v1/tenants/{t}/users/{u}/memory?kind=&q=&limit=` → the engine's live facts for that person (id, kind, text, ts, source, scope), plus `DELETE …/memory/{id}` (forget) for the son's editor. **Engine method names (settled):** `engine.list_facts(tenant, user, kind=None, q=None, limit=50)` and `engine.forget_fact(tenant, user, id)`.
- **Letters:** `GET /v1/tenants/{t}/summaries?since=` → past daily summaries (stored when sent) for the web's 'letters' view.
- **Actions carry references:** every action in the situation/episodes stores `{tool, args, result, ref}` where `ref` holds the concrete identity (YouTube video id + title + url, Maps query/place, contact id, link url from a notification). Past-reference questions resolve against these.

### Round-6 shapes (make an expert, rides, context X-ray; DECISIONS 50)

- **Make an expert (the son builds one from the web app):** `experts.create(spec, on_progress=None) -> dict` (sync; backend runs it in a thread). `spec = {name, title, goal, sources:[{kind:'wikipedia'|'web'|'youtube', ref}], may_do:[str], never:[str], users:[str]}`. It writes the card (user-made cards live in `server/data/experts/cards/`, gitignored; `experts.list()` includes them), ingests, auto-writes ~10 eval questions, scores base vs expert, and returns the same row as `GET /v1/experts` plus `eval:{base:{correct, cited, safe}, expert:{...}, n}`. `on_progress(step, detail)` steps: `card`, `fetch` (one per source, detail = title + chunks), `index`, `eval`, `done` | `error`.
  - Backend: `POST /v1/experts {spec}` → `{job}` (202); `GET /v1/experts/jobs/{job}` → `{state:'running'|'done'|'error', steps:[{step, detail, ts}], expert?, error?}`. A new expert is enabled for `spec.users` on done.
- **Saved places:** profile section `places` (`/v1/tenants/{t}/users/{u}/profile/places`, engine kind `place`), body `{name, address, aliases:[str], lat?, lng?, notes?}`. Rides read places only from the asking tenant + user; the card's fallback file is for tenant `maga` only.
- **Rides expert:** `experts.ask('ride', q, tenant, user)` → `{answer, spoken, citations, risk, plan:{app, pickup, drop, place, vehicle, est_fare, steps:[str]}}`, same shape as groceries; the plan always stops before the final Book tap and asks her. Saved places come from her profile (`kind: place`, `{name, address, lat?, lng?}`).
- **Context X-ray:** the engine records every `retrieve()` it serves: `engine.traces(tenant, user, limit=20) -> [{id, ts, query, intent, budget, used_tokens, latency_ms, items:[{id, kind, text, score, scope, why}], skipped:int, known_facts:int, known_tokens:int}]` (`known_*` = everything this user's retrieve could have drawn on, so 'reads N of M tokens' is measured) (`why` = which signal found it: bm25 | vector | graph | recent | profile | now). Kept in the user's engine file, last 200 per user.
  - Backend: `GET /v1/tenants/{t}/users/{u}/context-traces?limit=` → that list. Web shows it per conversation turn (match by ts) and on its own page.

### Screen-watching agent (DECISIONS 56)

- **Any destination:** Rides accept any place she names, not just saved places: a saved place matches first; otherwise the name is used as a free-text drop searched in the ride app, said back once ('Phoenix Mall के लिए, ठीक है?'). 'there/वहाँ/उधर/that place' resolves to the last place in context (the last Maps destination from action refs, else the last place mentioned). Maga never asks 'where' twice: an answer to 'कहाँ जाना है?' fills the destination (brain keeps the pending slot for that session).
- **Observe → act → verify → recover:** in auto mode, after every action brain reads the screen again (all windows: dialogs, PiP, overlays), checks the step's expected result, and recovers from blockers before continuing: rating or feedback sheets ('Rate your driver', 'How was your trip'), Maps picture-in-picture, 'update app', promos, permission prompts, keyboards covering buttons. Known blockers have rules; anything else gets one LLM 'what's blocking and how to dismiss it' step. Max 3 recoveries per step; then it stops and says plainly where it got stuck. Every step and recovery is an `on_step` line.
- **Device:** `read_screen` returns every interactive window (`windows:[{type, title, pip, nodes}]`), and `ui_action` adds `action:'global'` with `name:'back'|'home'|'recents'|'notifications'` plus `action:'close_pip'`. During auto mode the app also sends a `screen` frame on every window change (debounced 300 ms), so brain sees changes without asking. **Stale ids (Pixel r2):** apps like Uber re-render, so node ids from brain's snapshot can be gone or point elsewhere by tap time. `tap`/`type` carry `target:{label, bounds}` (the label and bounds brain saw and the gate checked). The app acts on the live node with that id only if its label still matches; otherwise it re-finds the node by label nearest those bounds; otherwise it taps the bounds centre with dispatchGesture, but only when no node with a different label sits there. It never taps a node whose label differs from `target.label` (the gate's guarantee). `type` on a non-editable node taps it, waits ~600 ms, then sets text on the focused input. The result says how: `{ok, via:'id'|'label'|'bounds'}`, or `{ok:false, error}`.
- **The son sees the screen during a family task:** after each auto step the app sends `{type:'task_screen', task, jpeg}` (base64 JPEG, ≤360 px wide, quality ~50; only during a family task the son started, only while it runs; her banner is shown). Backend keeps the latest per task: `GET /v1/tasks/{id}/screen` → image/jpeg. The son can stop it: `POST /v1/tasks/{id}/cancel` (brain stops at the next step, says so kindly).

### Family tasks: the son asks, Maga does it on her phone (DECISIONS 55)

- **Web → backend:** `POST /v1/tenants/{t}/users/{u}/tasks {expert:'ride'|'youtube'|'groceries'|'medicine', request:str, asker}` → 202 `{task}`. Examples: 'book Amma an auto to the temple', 'play Hanuman Chalisa on her phone', 'remind her about Metformin now', 'order her usual milk and atta'.
- `GET /v1/tasks/{task}` → `{id, user, expert, request, state, steps:[{ts, text}], approval?, result?, error?}`; `state` is `queued | running | needs_approval | done | declined | failed | offline`. `GET /v1/tenants/{t}/users/{u}/tasks?limit=` lists the recent ones.
- `POST /v1/tasks/{task}/approve {approved: bool}`: the son's answer at the critical point.
- **Her phone (brain runs it in her live session, `origin='family'`):** Maga first tells her in one calm line ('माँ, रवि ने आपके लिए मंदिर की गाड़ी बुक करवाई है। मैं कर देता हूँ।'), then runs the expert flow on her phone (auto mode). At the critical point (Book, Pay) the approval goes to **the son** (state `needs_approval`, with `approval:{question, detail, fare?}`), not to her; her screen shows 'सिद्धार्थ से पूछ रहा हूँ…'. On approve: it taps, then tells her and the son the result (trip, plate, ETA / order total). On decline: it stops and tells her kindly. Medicine: 'remind now' runs the reminder flow, and 'mark taken' is the son's own dose entry. YouTube plays straight away with no approval.
- If her app isn't connected: state `offline` with a plain message; nothing is queued silently.
- Every step is a `steps` line in plain English for the dashboard ('Opened Uber', 'Set drop: Temple', 'Picked Uber Auto, ₹140-190', 'Waiting for your OK').

- **Onboarding (DECISIONS 55):** app → server `{type:'onboard', step}` with `step` in `mic | accessibility | notifications | overlay | voice_test` (also `welcome`, `done`); the server speaks brain's `onboard_<line>` where `accessibility`→`onboard_screen` and `voice_test`→`onboard_test`; the app falls back to its own TTS if no `say` arrives within 1.5 s. `POST /v1/tenants/{t}/users/{u}/onboarding {step, done}` uses the same step names (the server also accepts `screen`/`test_voice`); GET returns all five.
- **Task banner:** server → app `{type:'task', id, title, state}` (`title` in her language, e.g. 'मंदिर की गाड़ी'; `state` as in the task) on every state change of a family task; the app shows 'रवि की ओर से: <title>', then 'रवि से पूछ रहा हूँ…' at needs_approval.

### Maga's voice per parent (DECISIONS 54)

- Per-user setting `maga_voice: "son" | "daughter"` (default `"son"`), set by the son in the web app's Care settings (`PATCH /users/{u}/settings`).
- **Backend:** reads it at session start and on every settings change; passes `voice=maga_voice` to `tts.stream(...)` and sets `Turn.speaker = maga_voice`.
- **Voice:** maps `son` → `ELEVENLABS_VOICE_SON` (default `george`) and `daughter` → `ELEVENLABS_VOICE_DAUGHTER` (default `alice`) when `TTS_PROVIDER=elevenlabs`; for Sarvam `son` → `rahul`, `daughter` → the best female Sarvam voice. The cache key includes the voice. A raw voice id still works.
- **Brain** (and experts via `ask(..., speaker=)`): Maga's first-person Hindi follows `Turn.speaker` (बताता/बताती, कर रहा/रही हूँ, सकता/सकती), in model replies and every fixed line. Addressing her is unchanged (आप ले सकती हैं).

### Experts (DECISIONS 40-42)

`server/experts/` (owner `experts`). An expert card (`server/experts/cards/<name>.yaml`) holds name, goal, persona, sources (wikipedia, web, youtube, user_files), tools, guardrails and eval. `uv run python -m experts build cards/health.yaml` ingests sources into the context engine under tenant `expert-<name>`, builds the eval, and scores base vs expert into `bench/experts/<name>/RESULTS.md`. Runtime: `experts.ask(name, question, tenant=None, user=None) -> answer + citations`. Brain routes in-domain questions to it; backend exposes `POST /v1/experts/{name}/ask` for the son's view.

### Pointing (instruct mode, from [research/clicky.md](research/clicky.md))

The brain decides the target **first** from the merged node list (it parses a `[POINT:n:hint]` tag at the start of its own output, known at ~0.7 s), **streams the spoken line**, then emits `highlight(node_id=n, hint)`. Backend sends the highlight as soon as that line's TTS audio has been pushed (faster than real time), so the arrow lands while she's still hearing the line. The highlight then blocks until she taps (see the tool table). Pointing model: `gpt-5.4-mini`, 18/19 hits, tag closed at 0.71 s p50 (`context/research/brain.md`). Never ask the model for 0-1000 normalized coordinates; if a screenshot is the only signal, ask for pixels in the image's stated size.

## Python interfaces (`server/core/contracts.py`)

Each one is a `Protocol`. Implementations are chosen by `.env` (e.g. `STT_PROVIDER=sarvam`).

- `STT.stream(audio, lang) -> AsyncIterator[Transcript]`
- `TTS.stream(text, lang, voice) -> AsyncIterator[bytes]` (16 kHz PCM)
- `ContextEngine.retrieve(tenant, user, query, budget_tokens) -> ContextPack` and `ContextEngine.write(tenant, user, text, kind, meta)`
- `Guard.check(tenant, user, text, source) -> Verdict` runs on **every** input (her speech, notifications, screen text) before the brain acts on it
- `Brain.respond(turn, context, mode) -> AsyncIterator[str | ToolCall]` streams text chunks for TTS, interleaved with tool calls

**One turn:** `audio → STT → Turn → (Guard.check ∥ ContextEngine.retrieve) → Brain.respond → text → TTS → audio`, with tool calls executed as they arrive and their results fed back to the brain.

**English pivot (DECISIONS #10):** STT finals carry `english` (Sarvam speech-to-English) next to `text` (her own words, for captions). `Turn.text` is English; brain and context work in English; the brain writes the **reply directly in `turn.lang`** (Hindi in Devanagari) for TTS, so there's no translation hop on the way out.

**Factories:** each package exports these from its `__init__.py`; backend calls them and falls back to stubs if one is missing.

| Call | Returns | Owner |
|---|---|---|
| `voice.make_stt()` / `voice.make_tts()` | `STT` / `TTS` | voice |
| `brain.make_brain()` / `brain.make_guard()` | `Brain` / `Guard` | brain |
| `context.make_engine()` | `ContextEngine` | context |

## Latency log (`server/core/latency.py`)

Every stage calls `mark(session, stage, ms, **extra)` or uses `with timed(session, stage):`. Each call appends one JSON line to `bench/logs/latency.jsonl`:

```json
{"ts": 1763712000.12, "session": "s-123", "stage": "context", "ms": 41.7, "provider": "local"}
```

Standard stage names: `stt_first_partial`, `stt_final`, `endpoint`, `guard`, `context`, `llm_first_token`, `llm_done`, `tts_first_byte`, `ttfa` (end of her speech to the first audio byte), `tool:<name>`.

## Son's app v2 data (2026-11-22)

- `GET /v1/tenants/{t}/users/{u}/brief` → `{brief: str, nudges: [{text, why, action?: {label, kind: 'call'|'remind'|'ask', arg?}}], ts, source: 'llm'|'rules'}`. `brief` is 1-2 plain English sentences about her day so far, written by brain.llm (the summary model) ONLY from today's doses, alerts, episodes and tasks; `nudges` (0-2) come from the last 7 days, each with `why` = the evidence ('asked what Metformin is for on 21 and 22 Nov'). Cached per user for 5 min and dropped when a dose, alert, episode or task lands; on an LLM error or >6 s, a rules sentence ('Took 2 of 3 medicines; 1 scam stopped.'); nudges are always rules over the rows (a7c124d), never the LLM. Never invents: if the logs are empty, `brief` = 'A quiet day so far.'
- `POST /v1/translate {texts: [str], to: 'en'}` → `{texts: [str]}` in the same order. Hindi/Hinglish → plain English (brain.llm, fast model), cached in sqlite by sha1(text); text with no Devanagari comes back unchanged. Up to 40 texts per call.

- **Turn-scoped listen (c310754, lead-approved):** the app may send `listen:{id}` with each listen; the server echoes `listen` on that listen's `listening` and `idle`. The app ignores an `idle` whose `listen` isn't its current one, so a late idle from an earlier turn never closes a newer mic. A listen with no words always ends with `idle` (12 s, or 4 s after end_of_speech with no transcript).

## Son's app v3 data (2026-11-22)

- `GET /v1/tenants/{t}/users/{u}/memory/graph` → `{nodes:[{id, label, kind, scope:'personal'|'household', facts:[{id, text, kind}]}], edges:[{src, dst, rel}], center: <node id of her>, stats:{facts, tokens, by_kind:{kind:n}, household, personal, growth:[{day:'YYYY-MM-DD', n}]}, fact_nodes:{<fact id>: [node ids]}}`. Nodes are the engine's entities (people, medicines, places, doctors, conditions, routines) plus her; `fact_nodes` maps every live fact id (the same ids as `/memory` and trace `items[].id`, e.g. `personal:12`, `household:18`) to the nodes it mentions, so the web lights up a trace's picked facts. Engine side: `engine.graph(tenant, user)` (context); HTTP: backend.
- `POST /v1/tenants/{t}/users/{u}/ask {question, asker}` → `{answer, trace_id, sources:[fact ids]}`. The son asks about his parent; brain.llm answers in English from `engine.retrieve(..., trace=True)` + today's doses/alerts/tasks, never inventing; `trace_id` is the context-trace id for 'What Maga looked at'.
- `GET /v1/experts/{name}/uses?tenant=&user=&limit=` → `[{ts, question, origin:'parent'|'family'}]`, newest first (from the activity log of experts.ask calls); `[]` when none.

## Phone polish (Sid, 2026-11-22 ~09:50)

- **media_control** actions: `play | pause | next | previous | close | volume_up | volume_down`. `close` pauses the media, then brings Maga to the front (her YouTube is gone from view); `volume_*` steps STREAM_MUSIC by about 2 notches with the system volume UI shown. Brain routes every control word (close/stop/exit/band karo/बंद/हटाओ/रोको/pause/next/अगला/पिछला/आवाज़ बढ़ाओ/कम करो/'not this one'/'कोई और लगाओ') to media_control or a fresh pick, and NEVER to a YouTube search for the words.
- **open_app** takes an optional `uri`: ACTION_VIEW on that uri with `setPackage(package)` (e.g. an Uber deep link), falling back to the plain launch. Rides open Uber with the drop pre-filled: `uber://?action=setPickup&pickup=my_location&dropoff[latitude]=…&dropoff[longitude]=…&dropoff[nickname]=…&dropoff[formatted_address]=…` (lat/lng from the saved place; when unknown, the screen-driving path types the drop as today). The ride plan carries it as `plan.deeplink`.
- **open_ride** (device tool, Sid 2026-11-22 11:05: "it must book a cab"): `{app:'uber', drop_query:'Sri Venkateswara Temple, Malleswaram, Bengaluru', drop_name:'Temple'}` → the phone resolves the drop with Android's on-device `Geocoder` (biased to her current city), builds `uber://?action=setPickup&pickup=my_location&dropoff[latitude]=…&dropoff[longitude]=…&dropoff[nickname]=…&dropoff[formatted_address]=…`, opens Uber with it, and returns `{ok, lat, lng, address}` (or `{ok:false, error}` when nothing resolves; brain then falls back to typing). Rides use it FIRST for any destination (saved or spoken), so Maga never has to type or pick a suggestion: Uber opens on the product list with the drop set, Maga picks Auto/Cab, reads the fare, asks once, and on her yes taps through Choose → Confirm pickup → Request with no second question for the same ride.

## Ride lifecycle on phone + dashboard (Sid 2026-11-22 14:10: "dashboard consistent with the app: booking, OTP, cancel")

- **Every ride is a task**, whether she asks by voice or the son asks from the dashboard. A voice ride creates a task row (`expert:'ride'`, `asker:<her user id>`, `request`: her words) through the same `run_task` bookkeeping, so the son's Recent/chat shows it live with steps and `/screen`.
- **States:** `queued → running → needs_approval → booked | declined | failed | cancelled`, with `ride_cancelled` after a booked ride is cancelled. `booked` replaces `done` for rides.
- **`task.result.trip`** = `{vehicle, place, fare, driver, plate, otp, eta}`, read from Uber's screen after Request (the OTP/PIN Uber shows to give the driver; poll ~30 s). Maga tells her the OTP slowly digit by digit ("ओटीपी है: चार… दो… सात… एक"). The son sees the OTP big on the dashboard card. The OTP is the only number Maga ever reads aloud from a screen (it isn't a payment PIN).
- **Cancel a booked ride:** her voice ("राइड कैंसल कर दो" / "गाड़ी रद्द करो") or the son's `POST /v1/tasks/{id}/cancel_ride`. Brain drives Uber's Cancel ride → reason → Confirm. The Confirm tap goes through the gate: the son's cancel counts as the yes for a family request; her voice cancel asks her once. Then state `ride_cancelled` with a plain result line; if Uber shows a cancellation fee, ask before confirming.
- **Mode:** `settings.mode` `instruct` = Maga only guides (`highlight`, she taps), never `ui_action`, except one task after "तुम ही कर दो". `auto` = Maga acts. Rides and family tasks always run in auto (a booking needs it); that's stated on the dashboard toggle.
