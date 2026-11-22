# Maga's context engine, in motion

A pixel-art explainer of how Maga hands the model "the right 300 tokens, in 10 ms": 8 scenes for the BUILDERS '26 pitch, built in the same way as the ClickHouse talk cover. Everything is plain HTML/SVG with stepped (`steps()`) motion, and fonts are local, so nothing loads from the network.

| File | What it is |
|---|---|
| `present.html` | The clicker version for the live talk (opens `engine.html?present`). |
| `engine.html` | All scenes on one deterministic timeline: `window.render(t)`, `renderScene(i, t)`, `renderOverview(t)`. Opening it plainly loops the whole film; `?overview` loops the cover; `?capture` waits for `render.mjs`. |
| `pixel.js` | The pixel kit: palette tokens, Amma, the orb and its rings, the file cabinet, the robot, ✓/✕ and bubble tails. Lift it whole. |
| `render.mjs`, `sfx.py` | The renderer (headless Chrome → ffmpeg) and the generated sound effects. |
| `engine.mp4` | All 8 scenes, 1920x1080, 30 fps, 57 s, with sound. |
| `cover.mp4` | The 10 s overview (build-in, then the loop), 1920x1080, with sound. |
| `engine.gif` | The finished overview's seamless 3 s loop, 960 wide. |
| `cover.png` | The overview's end state. |
| `fonts/` | Pixelify Sans, Inter, JetBrains Mono, Noto Sans Devanagari (all OFL). |

## Presenting

Open `present.html` in Chrome, press **F** for fullscreen, and talk.

- **→ / Space / PageDown / click**: play the next scene. Each scene builds, then holds on its end state; only the LEDs blink, the orb breathes and packets trickle. It never advances on its own.
- **← / PageUp**: go back one scene, shown at its end state.
- **R**: restart from the title.
- **F**: toggle fullscreen.
- **M**: sound on/off. It is off by default; the counter in the bottom-right corner shows `· sfx` while sound is on.

The stage is 1920x1080 and scales to fit any window, so a 16:9 projector fills edge to edge.

## Rendering

```sh
node render.mjs                 # engine.mp4, cover.mp4, engine.gif, cover.png (a few minutes)
node render.mjs stills <dir>    # every scene's end state + the overview, for review
node render.mjs at 12.5 30      # single frames of the film at those seconds, into the current folder
```

It needs `google-chrome`, `ffmpeg`, `node` ≥ 22 and `python3`. It runs one headless Chrome, streams PNG frames straight into ffmpeg, and closes Chrome when done. Sound cues come from the same `data-*` timings as the picture (`window.CUES`), so audio can't drift.

To change timing, edit the `data-at` / `data-type` / `data-path` / `data-on` / `data-count` attributes in `engine.html`. Every element's state is a pure function of its scene's local time. To change a scene's length, edit `SCENES`.

## Scenes and talking points

0. **The right 300 tokens, in 10 ms** (4 s). Remembering everything is easy; any database can store a life. The hard part is handing the model the right few facts, every turn, fast enough that Amma never waits.
1. **Amma asks** (5 s). Amma asks in her own words: "मैंने आज की दवाई ली?" (did I take my medicine today?). Before the model says a word, the context engine runs, on every single turn.
2. **One file per person** (7 s). Every person is their own SQLite file, kept hot in RAM in an LRU. Her question opens only `amma.db` and the shared `household.db`. Appa's file is never even opened: zero leaks, by construction rather than by filter.
3. **Write path: think once** (9 s). Her reply "हाँ, ले ली" is searchable the instant it lands: a fact row, the FTS index, the entity link and aliases. Later, off the clock, a background model adds keywords in three scripts and a clean dose fact. The old "due" row is superseded, not overwritten. The thinking happens when facts are written, not when she's waiting.
4. **Read path: 4 channels** (10 s). Hinglish spellings fold to one form, and the intent is medicine. Then four lookups run in parallel: BM25 keywords, aliases (Amlodipine = एम्लोडिपिन = BP की गोली), local e5 embeddings in about 3 ms, and personalised PageRank over her graph. No LLM, no network, all in RAM; the whole lookup takes 7.6 ms.
5. **Fuse + pack** (10 s). Four ranked lists become one, by reciprocal rank fusion times priors (recency, importance; superseded facts sink). Then they are packed into a budget: her profile, today's doses computed from her log, recent conversations, then top facts, up to the cut. 14 of 44 facts, 392 of 1,016 tokens, 7.6 ms; 38 candidates across her file and the household file are left out.
6. **The answer** (6 s). "हाँ माँ, सुबह आठ बजे एम्लोडिपिन और यूरीपा ले ली। मेटफॉर्मिन रात नौ बजे लेनी है।" A precise answer in her language, including what's still due tonight. Retrieval took 7.6 ms.
7. **The numbers** (6 s). Retrieval p50 is 10 ms for Maga against 333 ms for mem0, with no network at read time. Household answers are 100% against mem0's 77% (full context gets 85%, vector search 81%).
