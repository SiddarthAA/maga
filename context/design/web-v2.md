# Maga for Family v2: clean for the judges (Sid's answers, 2026-11-22 ~08:45 IST)

Owner: `lead` (direction), built by `web`. Same identity as `web-design-plan.md` (cotton, indigo ink, marigold, tulsi, sindoor, stone; Newsreader + Instrument Sans + Mukta). **Much cleaner, not a redesign.** Desktop 1440 px is what gets recorded, so perfect that first; 390 px must still work.

## What a judge must get

1. In 3 seconds: **is she okay?** (one sentence, plain words, from real data).
2. In 10 seconds: what Maga did for her today, and that the son can ask Maga to do things on her phone.
3. On the Memory and Experts pages: the context engine picks the right few facts, and experts are grounded, safe and measured.

## Navigation (4 items)

Sidebar: **Today · Memory · Experts · Settings**. The parent switcher is a small **pill toggle at the top of the content** ("Amma · Appa", a status dot each), not sidebar cards.
Conversations, Medicines, History/letters, Remembers and Setup leave the nav. Keep their routes working: /conversations is "See earlier conversations" at the end of Today's feed, and Setup is "Set up another parent" in Settings.

## Today: 3 blocks, stacked, one reading column (max ~880 px, left-aligned)

```
[Amma ● · Appa ●]                                   Sunday, 22 November
Amma is doing well today.                      <- Newsreader ~44 px, the one bold thing at rest
Calm morning: bhajans at 6:30, her BP and sugar tablets at 8,
and a fake KYC SMS that Maga stopped.          <- the daily brief (LLM over real logs), 18 px
6 AM ──♪──⛨──✓──● now ─────────────○ 9 PM ── 11 PM   <- thin day strip, labelled dots, no legend
● 2 of 3 medicines   Next: Metformin at 9 PM   (tap: the medicine list expands inline)
Maga noticed                                     <- 0-2 nudges, only when the brief returns them
  ● She asked what Metformin is for twice this week. Worth explaining on your next call.

Maga did today
  8:00 AM  Gave her the morning medicines          ✓
  7:15 AM  Stopped a fake KYC SMS                  ⛨
  6:30 AM  Played Hanuman Chalisa                  ♪
  (each row expands INLINE: the conversation, Hindi with English under each line, what Maga did,
   and "What Maga looked at" which opens that question's replay in Memory)
  See earlier conversations

Ask Maga to do something for Amma
  [ Book Amma an auto to the temple            ] [Ask Maga]
  (Book a ride) (Remind her medicine)            <- only these two chips
  Recent: Book Amma an auto to the temple   Done
```

- **No boxed card per block.** Blocks are separated by whitespace and one hairline; only the hero sits on a raised surface (or none at all). Avoid the "identical rounded cards" look.
- **Alert state:** the status sentence turns sindoor, e.g. "Amma needs you: she missed her night medicine (Metformin 500 mg)", with **one** button: "Ask Maga to remind her" (remind-now) or "Call Amma" (tel:). Nothing else on the page changes.
- **"One thing to check"** (marigold) works the same way, with a quieter tone.
- **Phone setup** moves to Settings. Show it on Today only if setup is incomplete *and* nothing has happened yet today.

## The live task view (the demo's money shot)

When the son asks, the Ask block expands into two parts. On the left is a **phone frame** (a 9:19.5 rounded rectangle) showing her real screen from `/v1/tasks/{id}/screen`, refreshed about every 1 s, with a calm placeholder until the first frame. On the right, the **steps** tick off as they arrive: done ✓, current ● with a soft pulse, upcoming ○. At `needs_approval`, a full-width **approval bar** appears under both: "Book Uber Auto to Sri Venkateswara Temple, about ₹142?" with [Not now] [Book it]. Stop sits under the steps. The end states (done, declined, failed, offline, cancelled) each get one plain sentence and collapse back to a "Recent" row. Motion here is the one exception to the quiet rule: it answers what's happening.

## Memory: profile + question replay

1. **What Maga knows about Amma:** a clean profile in sections: Family, Health (conditions, medicines, doctor), Places, Routines and likes, Recent memories. Definition-list rows; edit and forget in a row menu; no raw ids or kinds.
2. **How Maga answered:** opens on her latest real question (context-traces), with a picker of her recent questions. It's a vertical funnel built from the trace:
   - `known_facts` "facts Maga knows about her";
   - `latency_ms` "searched in 19 ms";
   - `items.length` "picked", grouped by kind with a tiny 'why' chip (graph / words / meaning / recent);
   - `skipped` "left out";
   - `used_tokens` of `budget` "tokens sent";
   - the reply (paired from the episode), in Hindi with English below.

   This is the context-engine showcase: make the funnel beautiful and legible.

## Experts: her team of specialists

- **Cards:** Health, Rides and Media (Groceries/Finance hidden). Each card shows the promise in one line, what it does, what it never does, an on/off per parent, and **one proof number** on the card: Health shows "86% correct, up from 60% without the expert" from bench/experts/health/RESULTS.md. Rides and Media get a number only if one is measured in bench/; otherwise there's no number. No "make an expert" on this page.
- **Tap a card:** a sheet with the full proof table and "Ask Health about Amma", which gives an answer with numbered source chips and the risk state.

## Settings: one calm page in sections

- Her phone: paired, the setup ticks.
- Maga's voice: son (George) or daughter (Alice).
- What Maga may open: apps.
- Spending limit.
- Family: who gets alerts.
- Set up another parent.

## Language

Every Hindi line (hers and Maga's) shows the Hindi, then a muted English translation underneath (13 px, `--text-muted`, not italic) from `POST /v1/translate`. The son's own UI copy stays English.

## Insights (honest)

`GET /v1/tenants/{t}/users/{u}/brief` (backend, contracts.md): an LLM over her real logs (today's doses, alerts, episodes and tasks, plus 7 days for nudges), cached, with a rules fallback. The headline and status colour stay **computed in web** from doses and alerts (deterministic); the brief supplies the sentence under it and the nudges. Each nudge carries its evidence (`why`), shown on hover or tap.

## Principles (unchanged and sharpened)

- **Reassurance first.**
- **One bold thing at a time:** the status sentence at rest, the phone frame during a task.
- **Lists over cards.**
- **Plain active copy:** "Book it", "Ask Maga to remind her", "Forget this".
- **Every time is IST and 12-hour.**
- **The quality floor holds:**
  - no raw JSON, ids, package names, severities or "undefined";
  - no console errors and no layout shift;
  - a visible focus ring;
  - reduced motion respected.
- **Remove one accessory:** before shipping each screen, delete the least useful element on it.

## Review against generic defaults

- **Risk 1, "three identical rounded cards stacked":** answered by using whitespace and hairlines, with only the hero raised.
- **Risk 2, "big number + small label stats row" (the old 2/3 · 1 · 3 row):** replaced by one sentence and the day strip.
- **Risk 3, "dashboard chrome":** answered by cutting the nav to 4 items and the chips to 2.
