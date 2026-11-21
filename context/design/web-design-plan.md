# Maga for Family: design plan (web)

Owner: `lead` (design direction), built by `web`. Applies DECISIONS #49 plus the `frontend-design` and `ui-ux-pro-max:design-system` skills.

## Subject, audience, job

- **Subject:** a care console for adult children abroad watching over ageing parents in India. Maga is the voice on the parents' phones; this is the son's window into their day.
- **Audience:** Siddarth (25-45, tech-comfortable, far away, quietly anxious).
- **Primary job:** reassure him within two seconds ("Amma is doing well today"), then let him act: set up a parent, tune experts, see and correct what Maga knows.

## Tokens (three layers: primitive → semantic → component)

**Colour (primitive):**

| Name | Hex | Role |
|---|---|---|
| Cotton | `#FAF7F1` | page background (light handloom cotton; less yellow than the generic cream) |
| Paper | `#FFFFFF` | raised surfaces |
| Indigo ink | `#1F2547` | text and the brand's anchor colour (indigo dye, not brown/black) |
| Marigold | `#E39B2D` | the one warm accent: primary actions, today's "now" marker, focus rings |
| Tulsi | `#4E7B5B` | "all good" (medicine taken, doing well) |
| Sindoor | `#B9402F` | alerts only (missed dose, scam, emergency) |
| Stone | `#E6DFD3` | hairlines, dividers, inactive tracks |
| Muted ink | `#5D6280` | secondary text |

**Semantic:** `--bg` cotton, `--surface` paper, `--text` indigo ink, `--text-muted` muted ink, `--accent` marigold, `--ok` tulsi, `--alert` sindoor, `--line` stone, `--focus` marigold at 60%. Components use only semantic tokens. Check WCAG AA: marigold is never used for body text on white; use indigo-on-marigold for buttons.

**Type:**
- Display/headings: **Newsreader** (variable, optical sizes; warm, literary, readable), weights 500-600, opsz high for the hero.
- UI/body: **Instrument Sans** (humanist, quiet), 15-16 px body, 13 px secondary, tabular numbers for times and stats.
- Devanagari (अम्मा, अप्पा, Hindi lines): **Mukta** as the fallback in both stacks.
- Scale (1.25): 13 / 15 / 16 / 20 / 25 / 31 / 39 / 49. The hero sentence is 39-49 px Newsreader; section titles 20-25 px Newsreader; everything else Instrument Sans.
- Sentence case everywhere. No all-caps labels, no eyebrows above headings, no "→" on buttons, no middle-dot meta strings, no monospace labels (except the 6-digit pairing code, where mono genuinely helps reading).

**Shape and depth:** radius by hierarchy, not one radius everywhere: hero 28 px, panels 18 px, rows/inputs 12 px, chips full. One soft shadow tone only for floating things (sheets, popovers); panels sit flat on cotton with a stone hairline.

## The one memorable element: the day arc

The Today hero is a **sun-path arc** of the parent's day (sunrise to night) drawn as a thin stone line. The day's events sit on it as small markers at their real times: medicines (tulsi when taken, a marigold ring when due, sindoor if missed), bhajans played, a call with Siddarth, a scam blocked. A marigold "now" dot sits at the current time. Under the arc is the status sentence in Newsreader: **"Amma is doing well today."** (or "Amma needs you: she missed her morning tablet."). That's the only orchestrated motion on load: the arc draws in and the markers settle along it once (≤900 ms; respects prefers-reduced-motion).

Everything else is quiet and disciplined: lists with hairline separators, not a wall of identical cards.

## Layout

App shell (shadcn Sidebar), left-aligned content, max width 1120 px.

```
┌──────────────┬──────────────────────────────────────────────────────┐
│ Maga         │  [Amma ▾]                          Sat, 21 November  │
│              │                                                      │
│ ● Amma       │      ╭──────────── day arc ─────────────╮            │
│   Appa       │    6am ·  ◉ bhajans   ✓ 8:00   ○ now   ◌ 9pm  night  │
│              │                                                      │
│ Today        │  Amma is doing well today.                           │
│ Conversations│  Last spoke with Maga at 7:43 PM.                    │
│ Medicines    │                                                      │
│ Experts      │  Medicines today          │ What happened today      │
│ What Maga    │  ✓ Amlodipine 5 mg  8:00  │ 7:43 PM took Metformin   │
│   knows      │  ◌ Metformin 500   21:00  │ 4:10 PM scam SMS blocked │
│ Set up       │                            │ 7:02 AM played bhajans   │
│ Settings     │  Needs your attention (only when non-empty)          │
└──────────────┴──────────────────────────────────────────────────────┘
```

- **Today:** the day arc + status sentence (hero), then two columns: *Medicines today* (rows: name, dose, time, purpose; a status chip) and *What happened today* (a quiet timeline). An attention panel appears only when something needs him.
- **Experts:** a list/grid of experts where each row has an icon tile, a name, a one-line promise, a live state and a per-parent switch. Selecting one opens a right-side sheet: what it knows, what it may do, what it never does, its proof (base vs expert as a small horizontal bar comparison), and "Ask Health about Amma" with an answer, risk state and numbered source chips (YouTube shows a thumbnail).
- **Set up a parent:** a real sequence, so numbered steps are honest here: 1 Who, 2 Language & mode, 3 Medicines, 4 Family, 5 Pair phone. It ends on the pairing panel: the QR on paper, the 6-digit code large (mono), a countdown, "Open Maga on Amma's phone and scan this."
- **What Maga knows:** grouped sections (People, Medicines, Health, Routines & likes, Recent memories) as definition lists, with edit/forget in a row menu.
- **Conversations:** recent episodes as calm chat transcripts (her words left, Maga right), with action chips inline ("played Hanuman Chalisa", "marked Metformin taken").
- **Phones (390 px):** the sidebar becomes a sheet; the arc scales to full width; the columns stack.

## Principles

1. **Reassurance first.** The first sentence answers "is she okay?" in plain words from real data.
2. **One bold thing.** The day arc is the signature; everything else is quiet.
3. **Lists over card soup.** Rows and hairlines, varied radius by hierarchy, flat panels.
4. **Warm, not kitsch.** Indian warmth through colour (marigold, tulsi, indigo) and Hindi names, not motifs, stamps or textures.
5. **Plain, active copy.** "Pair Amma's phone", "Turn on for Appa", "Forget this"; errors say what happened and what to do; empty states invite action.
6. **Motion answers actions.** Apart from the arc's single load moment, motion only confirms what changed (switch toggled, item forgotten, parent switched).
7. **Quality floor:** responsive to 390 px, visible keyboard focus (marigold ring), reduced motion respected, AA contrast.

## Review against the brief (what changed and why)

- My first instinct was warm cream + serif + terracotta. That is the generic default (the frontend-design skill's cliché #1), so I kept Sid's "warm sand + saffron + serif headings" but shifted to cotton `#FAF7F1`, **marigold** (saffron-marigold rather than terracotta) and **indigo ink** instead of warm black.
- The "big number + small label + gradient" stat hero is the default; it's replaced by the day arc, which is specific to an elder's day.
- The card grid with identical radius and shadows is replaced by flat panels, lists and hierarchy-based radii.
