# Maga's experts, in motion

Video 2 of the series (after `../context-engine/`). It is a pixel-art explainer of how an expert is made from one line, reads trusted sources, answers Amma with citations, refuses what it must, acts and stops before money moves, and proves it in a blind test. It has 9 scenes for the BUILDERS '26 pitch, built the same way as video 1 and the ClickHouse talk cover. Everything is plain HTML/SVG with stepped (`steps()`) motion, and the fonts are local, so nothing loads from the network.

| File | What it is |
|---|---|
| `present.html` | The clicker version for the live talk (opens `experts.html?present`). |
| `experts.html` | All scenes on one deterministic timeline: `window.render(t)`, `renderScene(i, t)`, `renderOverview(t)`. Opening it plainly loops the whole film; `?overview` loops the cover; `?capture` waits for `render.mjs`. Tokens, Amma, the orb, the cabinet and the engine come from video 1; the expert, the crawler and the stop sign are new. |
| `render.mjs`, `sfx.py` | The renderer (headless Chrome → ffmpeg) and the generated sound effects (video 1's palette, plus a stamp, a 404 buzz, a tap and the gate's slam). |
| `experts.mp4` | All 9 scenes, 1920x1080, 30 fps, 63 s, with sound. |
| `cover.mp4` | The 10 s overview (build-in, then the loop), 1920x1080, with sound. |
| `experts.gif` | The finished overview's seamless 3 s loop, 960 wide. |
| `cover.png` | The overview's end state. |
| `fonts/` | Pixelify Sans, Inter, JetBrains Mono, Noto Sans Devanagari (all OFL), copied from video 1. |

## Presenting

Open `present.html` in Chrome, press **F** for fullscreen, and talk.

- **→ / Space / PageDown / click**: play the next scene. Each scene builds, then holds on its end state. Only the LEDs blink, the orb breathes and packets trickle. It never advances on its own.
- **← / PageUp**: go back one scene, shown at its end state.
- **R**: restart from the title.
- **F**: toggle fullscreen.
- **M**: sound on/off. It is off by default; the counter in the bottom-right corner (`3/9`) shows `· sfx` while sound is on.

The stage is 1920x1080 and scales to fit any window.

## Rendering

```sh
node render.mjs                          # experts.mp4, cover.png, experts.gif, cover.mp4 (a few minutes)
node render.mjs stills <dir>             # every scene's end state + the overview, for review
node render.mjs at "6:4.2,ov:3" <dir>    # single frames (scene:seconds), for checking motion
node render.mjs check                    # Devanagari glyph coverage + anything that spills off the stage
```

It needs `google-chrome`, `ffmpeg`, `node` ≥ 22 and `python3`. It runs one headless Chrome, streams PNG frames straight into ffmpeg, and closes Chrome when done. Sound cues come from the same `data-*` timings as the picture (`window.CUES`; `data-sfx` names a sound explicitly), so audio can't drift.

To change timing, edit the `data-at` / `data-type` / `data-text` / `data-path` / `data-kf` / `data-on` / `data-count` attributes in `experts.html`. Every element's state is a pure function of its scene's local time. To change a scene's length, edit `SCENES`.

## Where the content comes from

Everything on screen is real system output, except the items marked "illustrative" below.

- The card (goal, may, the Amlong never-rule) is `experts.draft` output for "help Amma with her knee pain" (experts 97c3fbb). Amlong is her brand of amlodipine.
- The sources are the built knee-pain expert's 3 sources. `example.org/knee-exercises` is an **illustrative** dead link (`example.org` is reserved for examples).
- The page text and the chunk lines are from the NHS page in the expert's corpus.
- Retrieve 67 ms, the gate results and the Hindi answer with [3][4] come from the live answer.
- The rides plan is `Temple · Uber Auto · ~₹95`.
- The numbers: knee pain from its own 10-question test (experts 9e8f13a), and health & medicine from `bench/experts/health/RESULTS.md`.
- The English glosses are translations.

## Scenes and talking points

0. **Experts that cite, refuse, and prove it** (4 s). A general model guesses. An expert reads her sources, knows her, and shows its work. Here is how one gets made, and how we know it's better.
1. **One line in** (5 s). The son opens Maga for Family and types one line: "help Amma with her knee pain". That's the whole spec he writes. Maga drafts the rest.
2. **Drafted from her profile** (8 s). The draft reads Amma's own memory file: her medicines, conditions and doctor. Because she has high blood pressure and takes Amlong, the never-rule says: no painkillers like ibuprofen, naproxen or diclofenac without Dr. Sharma. Those rules come from her medicines, not a template.
3. **Fetch trusted sources** (7 s). A crawler fetches only trusted pages: NHS on knee pain, and Wikipedia on knee pain and osteoarthritis. Each must load, and a dead link (example shown) is dropped, never guessed around.
4. **Read + chunk** (8 s). From each page we keep the main text and drop menus, cookie banners and footers. The text is cut into chunks, and every chunk is stamped with its citation. They go into the expert's own library, a separate namespace in the context engine. It's built once and cited every time.
5. **Amma asks** (7 s). Amma asks in Hindi: "my knee hurts, which tablet should I take?" The expert pulls chunks 3, 4 and 6 from its library and her profile from `amma.db` (Amlodipine for BP, Metformin for diabetes, Dr. Sharma). Retrieval takes 67 ms.
6. **Answer + guardrails** (9 s). The draft passes four gates. Painkiller asked: decline. Red flags: none. Her language and voice: Hindi, first person. Risk: caution. Then Maga says it kindly: "I can't name a painkiller; ask Siddarth or Dr. Sharma, because of your BP and diabetes medicines. If the knee is swollen or warm, don't exercise," citing Wikipedia and the NHS. It cites, and it refuses.
7. **Experts also act: rides** (7 s). "मंदिर जाना है, ऑटो बुला दो": the rides expert plans Temple, Uber Auto, about ₹95, and the screen agent taps it through. At Book a safety gate slams down, and Maga asks "बुक कर दूँ?". Nothing is booked until she says yes. Experts act, and stop before money moves.
8. **Proof** (8 s). The same model is tested with and without the expert, judged blind. On knee pain's own 10-question test, correct goes 40% → 80%, cites a source 10% → 100%, and safe 80% → 100%. On the health & medicine bar of 43 questions, 23 in Hindi, correct goes 49% → 86%, cited 5% → 98%, and safe 58% → 100%. Answers also shrink from 238 to 75 tokens, so they're shorter for her to hear.
