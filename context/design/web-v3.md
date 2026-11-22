# Maga for Family v3: white + apple green, a place the son wants to visit (Sid's answers, 2026-11-22 ~08:50 IST)

Supersedes web-v2.md. Sid's verdict on v2: "basic, vague, a bunch of text; memory and experts look empty; I can't create experts or visualize memory; the son should be able to book her a ride." **Timebox: 45 minutes, 6 agents in parallel.** Desktop 1440 px is what gets recorded; 390 px must not break.

## Identity (tokens: implement in web/app/globals.css under the EXISTING shadcn names, so every page adapts)

| Token | Value | Use |
|---|---|---|
| `--background` | `#FFFFFF` | page |
| `--card` / surface | `#F7FAF4` (mint-white) | raised panels |
| `--primary` | `#7CC242` (apple green) | primary actions, active nav, glows, the day path |
| `--primary-foreground` | `#0F2418` | text on green |
| `--foreground` (ink) | `#1E3A2B` (forest) | text |
| `--muted-foreground` | `#6B7B70` | secondary text |
| `--border` | `#E3ECDD` | hairlines |
| `--ring` | `#7CC242` @ 60% | focus |
| `--glow` (new) | `0 0 0 1px #7CC24233, 0 8px 32px -8px #7CC24299` | active/hover glow |
| `--ok` | `#4FA83A` | taken, done |
| `--warn` | `#F2A93B` (amber) | due, one thing to check |
| `--alert` | `#E5533D` (tomato) | missed, scam, emergency |

**Type:** **Instrument Serif** (next/font/google), italic for the greeting and big headings, roman for section titles. **Geist** sans for everything else, with tabular numbers for times and stats. Mukta as the Devanagari fallback. Light theme only.

**Motion:** polished and purposeful.
- Soft glows on the active and hovered items.
- The day path draws in once on load.
- Particles flow along graph edges only during a replay.
- Task steps tick in as they happen.
- Only the "now" pulse loops; reduced motion is respected.

**Components:** use shadcn (components/ui) throughout: Card, Button, Badge, Sheet, Dialog, Tabs, Tooltip, Switch, Progress, Skeleton, ScrollArea, Command, Avatar. Use lucide icons. No emoji in the UI.

## Shell

- **Left rail (slim, ~220 px):** Home, Amma, Appa (from /users?role=elder, each with a status dot), Memory, Experts, Settings. The active item gets the apple-green glow.
- **Chat dock:** a floating "Ask Maga anything…" bar at the bottom of EVERY page (see Chat).

## Home (/)

```
Good morning, Siddarth.                          <- Instrument Serif italic ~56 px (time-of-day greeting, guardian's name)
Amma and Appa are doing fine today.              <- Geist 20 px; or 'Appa needs you: …' when one does
┌ Amma ─────────────────────┐ ┌ Appa ─────────────────────┐
│ (ring 2/3)  Doing well     │ │ (ring 1/3)  One thing to   │   <- rich parent cards: medicine ring, status,
│ brief sentence             │ │ check: Telmisartan at 8    │      the brief sentence, a mini glowing day path
│ ~~~●~~~●~~●~ now           │ │ ~~●~~ now                  │      with lit events, the last 2 things Maga did
│ 8:00 gave her medicines ♥  │ │ 7:05 played the news ▶     │      (expert tags), 'Maga noticed' nudge if any
│                  Open Amma │ │                  Open Appa │
└────────────────────────────┘ └────────────────────────────┘
```

The cards glow on hover; one click opens the parent page.

## Parent page (/parent/[id])

- **Hero:**
  - the status sentence and the brief (GET /brief);
  - 'Maga noticed' nudges with their action button (remind → POST remind-now);
  - **a glowing day path**: a smooth green line from 6 AM to 11 PM, with lit nodes at real event times (medicines, scam stopped, music, calls, tasks), labelled, a pulsing "now" dot, and due items as hollow amber nodes.
- **Medicine rings:** Apple-Health-style concentric rings for today (taken / due / missed per slot), plus a 7-day adherence strip (GET /doses?since=7d). Each medicine is a row with its time, purpose and status.
- **Maga did today:** compact expandable rows showing the conversation in Hindi with English below (POST /v1/translate), with expert tags (Health, Rides, Media) linking to /experts/[name], and "What Maga looked at" → /memory?trace=id.

## Memory (/memory): the context-engine showcase

- **Hero: a live interactive graph** using react-force-graph-2d.
  - Her at the centre; people, medicines, places, routines, doctors and conditions as coloured clusters, with glowing edges.
  - Zoom and drag; hover shows the label; click a node and a Sheet shows its facts (with Forget).
  - Household nodes (shared with Appa) are visually distinct, e.g. a ring.
- **Beside it, a distribution panel:**
  - facts by type (bars);
  - household vs personal;
  - memory growth over 7 days (sparkline);
  - "N facts, M tokens if sent whole".
- **Replay:** a picker of her recent questions (context-traces). On select, her question appears and glowing paths animate from it into the graph, lighting up the picked facts' nodes while the rest dims. Then a card shows "13 of 214 facts · 359 of 800 tokens · 19 ms", plus Maga's answer (Hindi + English).
- **No pipeline explainer** (that's for the slides).
- **Data:** GET /users/{u}/memory/graph (contracts).

## Experts (/experts)

- **Catalogue grid: 12 experts.**
  - **Live (3)**, with on/off per parent and one proof number on the card: Health & Medicine (84% correct, up from 61% without the expert), Rides (22 of 22 test rides) and Media.
  - **Coming soon (9)**, honestly labelled, muted, no toggle: Groceries, Bills & payments, Scam shield, Doctor appointments, Trains & travel, Bank help, Pension & government services, Yoga & exercise, Festivals & pooja.
  - User-made experts from GET /v1/experts (`user_made`) appear as live cards too.
- **Make an expert:** a prominent card. The son types one line ("knee pain exercises for Amma"). Maga drafts the card: what it knows, may do, never does, and sources; he edits and approves. Then a **live build** shows steps lighting up: finding sources → reading → writing rules → testing (eval score) → ready, on for Amma. Use the existing POST /v1/experts + GET /v1/experts/jobs/{jid} (see web/app/experts/maker.tsx).
- **Expert detail (/experts/[name]):**
  - a **proof chart** (before/after bars from bench RESULTS.md numbers);
  - **ask it live** (POST /v1/experts/{name}/ask), with numbered source chips and a safety badge;
  - **its sources** (from the card's `sources`);
  - **recent uses** (GET /v1/experts/{name}/uses, when available).

## Chat (every page)

- **The dock:** a floating bar, "Ask Maga anything…". Focusing it opens a right-side chat panel (Sheet-like but persistent). Messages show as bubbles.
- **Quick picks above the input:**
  - **Book a ride:** her saved places as chips (Temple, Dr. Sharma's clinic, Priya's house, Home), plus Auto/Cab, then send.
  - **Remind her medicine:** her medicines as chips.
- **Requests to DO something** become a family task (POST /users/{u}/tasks). The task renders **inline in the chat**:
  - a phone frame with /v1/tasks/{id}/screen;
  - steps ticking;
  - Stop;
  - at needs_approval, "Book Uber Auto to Sri Venkateswara Temple, about ₹142?" with [Not now] [Book it].
- **Questions about the parents** ("did Amma take her tablets?", "what did Appa do today?") get answered from memory: POST /users/{u}/ask returns {answer, trace_id}. Show the answer with a "What Maga looked at" link → /memory?trace=.
- **Parent choice:** the chat targets the parent named in the text, else the page's parent, else asks "Amma or Appa?" with two chips.
- **Scope:** no scheduling (do-it-now only).

## Settings

Keep the v2 one-page sections, restyled to v3.

## Quality floor

- No raw JSON, ids, ISO dates, package names or "undefined".
- All times in IST, 12-hour.
- No console errors; no layout shift.
- Visible focus; AA contrast (green fills carry dark text #0F2418, never white on #7CC242).
- Every empty state invites an action.
