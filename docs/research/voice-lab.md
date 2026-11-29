# Voice lab: picking Maga's voice

Owner: `voice`. Sid said `shubh_enhi_companion` sounds seductive and breathy. The target is a **warm, comforting son** (and a daughter as the alternative): calm, unhurried, clear and respectful. Every number below was measured on 2026-11-21. **Sid's ear decides**: the ranking only tells him where to start listening.

- **Samples:** `server/data/voice_lab/manifest.json`, with mp3 files beside it, on the `/voices` page. Each entry is `{id, provider, model, voice, settings, persona, sentence_id, text, file, ttfb_ms, total_ms, chars, cost_note, metrics?, pick?}`. `ranking.json`, `compare.json`, `final.json` and `picks.json` hold the scoring.
- **Reproduce:** `cd server && uv run --env-file ../.env python -m voice.lab <batch>` (batches: sarvam-screen, sarvam-rest, sarvam-female, el-screen, el-fast, gemini, sarvam-sweep, el-full, el-sweep, picks), then `python -m voice.lab_score acoustics stt compare rank final`.
- **Lines:** s1 greeting, s2 the hard one (OTP and WhatsApp), s3 YouTube, s4 Metformin 500 mg, s5 the calm emergency line, and s2mix, a raw mixed-script copy of s2. All are Devanagari per DECISIONS #33. The daughter set uses the feminine verbs (बता देती हूँ, लगा देती हूँ).

## What was generated (809 samples, 228 voice/setting combinations including 12 library previews)

| Provider | What | Samples |
|---|---|---|
| Sarvam | **every male voice**: bulbul:v3 (23 speakers) and bulbul:v4-flash (38 male hi/enhi personas; kids, sports, suspense, ads and character styles skipped), plus **14 v3 and 25 v4 warm female voices**; all 6 lines at pace 0.9. Then sweeps on the top 4 per persona: pace 0.8/1.0 and temperature 0.3/0.9 (default 0.6). Then the sweep winners on every line | 676 |
| ElevenLabs | 12 premade voices (8 male, 4 female) x 5 Hindi models (eleven_v4, eleven_v3, eleven_multilingual_v2, eleven_v4_turbo, eleven_flash_v2_5) on s1. The leaders (v4 George, multilingual_v2 Roger, flash_v2_5 Eric, v4 Bella, v3 Alice) on every line. Sweeps on v4 George and v4 Bella: stability 0.4/0.55/0.85 (base 0.7), similarity 0.5/0.95 (base 0.75), style 0.2/0.4 (base 0), speaker boost off, speed 0.9. Plus **12 Hindi library-voice previews** (`sentence_id: "preview"`) | 103 + 12 previews |
| Gemini 3.8 Flash TTS (treg.to) | the worst-case fallback: 4 son voices (Achird, Iapetus, Umbriel, Charon) and 2 daughter voices (Sulafat, Vindemiatrix) on s1, s2 and s5, with the style prompt in `speechMetadata.style` | 18 |

**Provider facts learned the hard way:**
- **Sarvam:** `bulbul:v2`, the only model with pitch and loudness, now returns "deprecated", so the Sarvam knobs are model, voice, pace and temperature.
- **ElevenLabs free tier:** library voices (all the Indian Hindi voices) and voice design both return 402/403 through the API, even after adding the voice to the account. Free means premade US/UK voices only. The library previews are in the lab so Sid can hear what a paid plan unlocks.
- **Gemini through treg:**
  - Put the style instruction in `speechMetadata.style`. When it's in the text, the model reads it aloud (a 15 s clip for a 4 s line).
  - It costs about $0.0034 a line, and the CLI doesn't stream (median 5.1 s per line).
  - The CLI went in with `uv tool install tools-registry` and `treg login --token`. I skipped the install.sh script because it also writes a Claude skill and registers an MCP server.

## How it was scored (`voice/lab_score.py`)

- **Acoustics** (local): median pitch, a breathiness proxy (harmonics-to-noise ratio from autocorrelation), and Devanagari characters per second.
- **Intelligibility:** s2 round-tripped through OpenAI `gpt-transcribe`; similarity to the script. Every Sarvam voice scored 0.96-0.99, so intelligibility separates nothing; delivery does.
- **Listening:** an audio LLM (`gpt-audio-1.5`). Rated one clip at a time, it gave nearly everything ~8/10, so that's useless. But when it heard **six clips side by side** and ranked them for breathiness and fit, it put `shubh_enhi_companion` as the *most breathy of six, twice*, which is exactly Sid's complaint. So the method is a tournament:
  1. Groups of 6 (same persona, same line) on s1 and s5, each judged twice in different orders.
  2. Then a cross-provider **final** per persona: the top 3 Sarvam, top 2 ElevenLabs and 2 Gemini voices on s1, s2 and s5, judged 3 times each.
  3. Then each swept voice against its own variants.
- Scores are relative within a group, and with about 10 judgements per voice the noise is roughly ±0.1.

**Final round (fit = share of rivals beaten, 0-1; breathy, 1 = most breathy):**

| Son | fit | breathy | judge's words |
|---|---|---|---|
| Sarvam v4-flash `rahul_hi_conversational` | **0.69** | 0.44 | natural, warm, comforting |
| ElevenLabs v4 `george` (premade) | 0.54 | 0.39 | polite, respectful, quite warm |
| Gemini `Charon` | 0.50 | 0.76 | husky, a bit distant, airy |
| Sarvam v4-flash `vaibhav_hi_social` | 0.50 | 0.44 | clear, calm, a bit robotic |
| Gemini `Achird` | 0.48 | 0.74 | breathy, slightly theatrical |
| Sarvam v4-flash `shubh_hi_customer` | 0.44 | 0.61 | warm but slightly stiff |
| ElevenLabs multilingual_v2 `roger` | 0.35 | 0.11 | fast, call-centre tone |

| Daughter | fit | breathy | judge's words |
|---|---|---|---|
| ElevenLabs v3 `alice` (premade) | **0.69** | 0.33 | calm, comforting and clear |
| Gemini `Sulafat` | 0.67 | 0.65 | whispery, intimate (the wrong kind of soft) |
| Sarvam v4-flash `ishita_enhi_companion` | 0.57 | 0.33 | steady, respectful, clear |
| Sarvam v4-flash `kavya_hi_conversational` | 0.52 | 0.59 | natural, warm, comforting |
| ElevenLabs v4 `bella` | 0.43 | 0.48 | clear, slightly distant |

**Sweeps (what moved the judge):**
- Pace 0.8 lost to the base in 7 of 8 Sarvam voices: too slow sounds unnatural. 0.9-1.0 is right.
- Temperature 0.3 helped `rahul_hi_conversational` (0.69 vs 0.50 at the default) and `shreya`; pace 1.0 helped `kavya_hi_conversational` and `shubh_hi_customer`.
- ElevenLabs: for v4 George, every change except similarity 0.95 (a tie) lost to the base (stability 0.7, similarity 0.75, style 0, speaker boost on). For v4 Bella the base came last, and stability 0.85 or similarity 0.95 won clearly (0.94 vs 0.28).

**Latency (time to first audio byte, streaming, from this laptop):**

| | p50 | p90 |
|---|---|---|
| Sarvam bulbul:v3 | 304 ms | 397 ms |
| Sarvam bulbul:v4-flash | 365 ms | 465 ms |
| ElevenLabs eleven_v4_turbo | 210 ms | 230 ms |
| ElevenLabs eleven_flash_v2_5 | 217 ms | 250 ms |
| ElevenLabs eleven_multilingual_v2 | 384 ms | 510 ms |
| ElevenLabs eleven_v3 | 810 ms | 996 ms |
| ElevenLabs eleven_v4 | 892 ms | 1,257 ms |
| Gemini via treg (no streaming) | 5.1 s total | |

## Top 3 (marked `pick` in the manifest; `picks.json`)

1. **Son: Sarvam bulbul:v4-flash `rahul_hi_conversational`, pace 0.9, temperature 0.3** (`son-1`).
   - It won the cross-provider son final, and it's native Hindi.
   - 365 ms to first byte, and ₹2 per 1,000 characters.
   - Zero integration work, so it's **now the default** in `server/voice` (`TTS_VOICE` / `TTS_PACE` / `TTS_TEMPERATURE` override it).
   - Alternates: `shubh_hi_customer` at pace 1.0 (`son-3`) and `vaibhav_hi_social`.
2. **Daughter: Sarvam `kavya_hi_conversational` at pace 1.0 (`daughter-1`) or `ishita_enhi_companion` (`daughter-3`).** They're the best Sarvam daughters: native Hindi and Sarvam's latency. ElevenLabs v3 Alice beat them in the final, but at 810 ms to first byte with a US premade voice.
3. **ElevenLabs as the investment option: eleven_v4 `george` (son-2) and eleven_v3 `alice` (daughter-2) on free premade voices.**
   - The judge rates them close to or above Sarvam on warmth. But they're US/UK voices speaking Hindi, and v3/v4 take 0.8-0.9 s to first byte, versus about 0.2 s on flash/turbo.
   - The real ElevenLabs test needs a **paid plan**: the Indian library voices (`Amit Gupta – Warm and Sympathetic`, `Raju – Clear, Natural and Warm`, `Raghav – Calm`, `Devi – Patient`, `Aisha – Affectionate and Warm`; previews in the lab) on eleven_flash_v2_5 or v4_turbo for the latency.
   - If Sid prefers those previews by ear, a $5 Starter month buys a direct comparison on our lines.

**Gemini** stays the worst-case fallback: the judge heard its voices as the breathiest of every final (0.65-0.76), and through treg it doesn't stream.

**Credits used by the lab:**

| Provider | Used | Note |
|---|---|---|
| Sarvam | ~₹120 | 50,720 characters (plus ~₹5 earlier today), so about 370 of 500 credits are left |
| ElevenLabs | 4,375 of 10,000 free characters | the cap I worked to was 8,000 |
| treg/Gemini | $0.035 of $1.00 | |
| OpenAI | under $1 | `gpt-transcribe` round trips and `gpt-audio-1.5` judging |

## Round 6: the ElevenLabs demo shortlist (DECISIONS 50)

**Constraint:** the account is still on the **free tier**. Library voices return 402 through the API, even after adding them to the account, and voice design returns 403. So the shortlist is ElevenLabs' premade voices, and the Indian library voices stay as previews in the lab until Sid tops up. No new accounts were made.

**Shortlist:** the lab's best premade voices on the fast models, tuned side by side on the greeting. For each voice the audio LLM compared the base settings, speed 0.9, the other model at speed 0.9, and stability 0.85 / similarity 0.9 / speed 0.9, 3 rounds each; the full scores are in `el_demo_tune.json`. All four rendered the 5 demo lines (d1 greeting, d2 medicine reminder, d3 scam warning, d4 the Dolo 650 health answer, d5 the emergency call offer). They're marked `shortlist: elevenlabs-round6` with `pick` el-son-1/2 and el-daughter-1/2 in the manifest.

| Pick | Voice | Model | Settings | Tuning fit / breathy | **TTFA p50 (10 runs)** |
|---|---|---|---|---|---|
| el-son-1 | George | eleven_flash_v2_5 | stability 0.85, similarity 0.9, speed 0.9 | 0.83 / 0.50 | **286 ms** (p90 292) |
| el-son-2 | Eric | eleven_flash_v2_5 | stability 0.7, similarity 0.75, speed 0.9 | 0.67 / 0.33 | 319 ms (p90 341) |
| el-daughter-1 | Alice | eleven_flash_v2_5 | stability 0.85, similarity 0.9, speed 0.9 | 0.75 / 0.25 | **281 ms** (p90 293) |
| el-daughter-2 | Sarah | eleven_multilingual_v2 | stability 0.7, similarity 0.75, speed 0.9 | 0.83 / 0.25 | 308 ms (p90 333) |
| (reference) | Sarvam rahul_hi_conversational | bulbul:v4-flash | pace 0.9, temperature 0.3 | n/a | 400 ms (p90 424) |

**TTFA** means: the reminder line handed to `tts.stream()` from our server, until the first PCM byte. Each run then barges in (`aclose`), so the clause is never cached and every run hits the API.

**Tuning notes:**
- The tuning judgements are noisy (3 rounds of 5 clips each); Sid's ear decides.
- On multilingual_v2, George was judged airy and breathy (0.58-0.75); on flash he was warmer.
- For Eric, stability 0.85 / similarity 0.9 made him husky (breathy 0.75), so he keeps the base settings at speed 0.9.
- For Sarah on flash, speed 0.9 made her husky and intimate (0.92). On multilingual_v2 she's calm and warm, and the base and speed 0.9 versions were judged close (0.92 vs 0.83).

**Plumbing, checked live:**
- `TTS_PROVIDER=elevenlabs` (or `sarvam`) plus `ELEVENLABS_VOICE_ID=george|eric|alice|sarah` switches the voice, model and settings with one variable. A raw voice id (e.g. a library voice after the top-up) also works, with flash and speed 0.9 by default.
- `normalize_for_tts` ran on the way to ElevenLabs: "Metformin 500 mg" was sent as "मेटफॉर्मिन पाँच सौ एमजी,".
- Clause streaming: 2 clauses for that line.
- The cache: a repeat played in 0 ms with no API call.
- Barge-in: `aclose` closes the HTTP stream and never starts the next clause; there's an offline test (`test_barge_in`) and the same path ran 50 times live.
- ElevenLabs characters used: 6,300 of 10,000 in total. Flash and turbo cost 0.5 per character, and the TTFA runs were billed for the whole first clause even though each run was cut off.

**Recommendation:** **George (el-son-1) as the demo voice.** He was the best male in the lab final and in tuning, has the lowest male TTFA (286 ms), and isn't breathy on flash. **Alice (el-daughter-1)** is the daughter, at the same latency. Sarah on multilingual_v2 is the warmer-judged alternative if Sid prefers her by ear.

Caveat: all four are US/UK voices speaking Hindi. If Sid tops up, try the Indian library voices first (Amit Gupta – Warm and Sympathetic, Raju – Clear, Natural and Warm; Devi, Aisha for the daughter): `ELEVENLABS_VOICE_ID=<id>` on flash, with no code change.

## Sid's call: Sarvam stays, the persona is the son

- **Default checked:** the production path with Sid's `.env` (no `TTS_PROVIDER`) is Sarvam `bulbul:v4-flash` `rahul_hi_conversational`, pace 0.9, temperature 0.3.
  - All 5 demo lines streamed as brain-like deltas: first audio 383-550 ms after the first token (45 ms when the first clause was cached), at 13.6-15.3 characters per second.
  - Round trip through `gpt-transcribe`: similarity 0.88-1.00. The 0.88 is "पाँच सौ" coming back as "500".
  - The 5 lines are in the manifest as `sarvam/bulbul-v4-flash--rahul_hi_conversational--temp0.3/d1..d5`, and in the TTS cache, so if the brain says them verbatim they play instantly.
- **Ready for the upgrade:**
  - `ELEVENLABS_API_KEYS` takes a comma-separated list; `ELEVENLABS_API_KEY` is added too.
  - 401, 402 or a quota error kills a key for the process; a 429 rests it for 60 s. The clause moves to the next key, and when every key is gone Sarvam speaks.
  - Keys are never logged, only their position. Offline test: `test_eleven_keys` uses an httpx mock, so it spends nothing.
- **`uv run python -m voice.lab el-indian`** (`--dry-run` prints the plan), once a paid key is in `.env`:
  1. Finds the first non-free key and tunes Amit Gupta and Raju on the greeting: flash speed 0.9, multilingual_v2 speed 0.9, flash with stability 0.85 / similarity 0.9, and turbo_v2_5. That's about 1,100 credits including the demo lines.
  2. Judges the variants side by side and renders the 5 demo lines with each winner (`shortlist: elevenlabs-indian`).
  3. Prints the env line to switch. On the free key it stops after the tier check and spends nothing (checked).

## Indian ElevenLabs voices (after Sid's upgrade): `voice.lab el-indian`

**Account:** ElevenLabs tier **starter**, 33,700 credits. This round used **1,039** (budget 2,500), all of it on ElevenLabs.

**Tuning:** on the greeting, judged side by side, 3 rounds; the winner per voice then rendered the 5 demo lines.
- Amit Gupta: multilingual_v2 0.67, flash 0.56, turbo 0.56, flash with stability 0.85 / similarity 0.9 0.22.
- Raju: multilingual_v2 1.00, turbo 0.67, flash 0.33, flash with stability 0.85 / similarity 0.9 0.00.
- So both use **eleven_multilingual_v2 at stability 0.7, similarity 0.75, speed 0.9**. That's now the `amit_gupta` and `raju` presets.
- The first run hit `409 already_running`: the first use of a library voice adds it to the account, and parallel first uses of the same voice conflict. The pipeline now warms each voice with one render before the rest.

**TTFA p50, 10 runs through our TTS stack** (the reminder line handed over at once, until the first PCM byte; no cache):

| Voice | Model | p50 | p90 |
|---|---|---|---|
| Amit Gupta | eleven_multilingual_v2 | 427 ms | 453 ms |
| Raju | eleven_multilingual_v2 | 428 ms | 451 ms |
| Raju | eleven_turbo_v2_5 | 287 ms | 294 ms |
| Sarvam rahul_hi_conversational (the default) | bulbul:v4-flash | 419 ms | 449 ms |

**Pronunciation:** the 5 demo lines plus 3 from tonight's fixes, through the production path (`normalize_for_tts`), transcribed back with `gpt-transcribe`.
- सिद्धार्थ: right for all four.
- ₹140-190: right for all four. The normalizer now reads money and ranges as "एक सौ चालीस से एक सौ नब्बे रुपये" (new `_MONEY` and range rules, with tests).
- Dolo 650: right except Raju on turbo ("टोलो 650 पीपी").
- उबर ऑटो: Raju heard as "ऑनटो" on multilingual_v2 and "ओबरऑन्टो" on turbo.
- Raju on turbo repeated "खाना खाया?" once in the greeting.
- Amit Gupta was clean on all 8 lines (0.92-1.00).

**Side-by-side final** (d1, d3, d5; 3 rounds): Amit Gupta 0.56 (breathy 0.78), Raju turbo 0.56 (0.41), Raju multilingual_v2 0.44 (0.48), Sarvam rahul 0.44 (0.33). The fits are all within noise. The judge heard **Amit Gupta as the most airy of the four**, which is exactly what Sid should listen for.

**On /voices:** `shortlist=elevenlabs-indian`, picks `el-indian-amit_gupta`, `el-indian-raju`, `el-indian-raju-turbo` and `sarvam-rahul` for comparison. Each has d1-d5 plus e1-e3.

**Recommendation:**
- **Raju on eleven_multilingual_v2** for the ElevenLabs son: clean names and numbers, not judged breathy, ~428 ms. Env line: `TTS_PROVIDER=elevenlabs ELEVENLABS_VOICE_ID=raju`.
- **Amit Gupta** (`ELEVENLABS_VOICE_ID=amit_gupta`) if Sid finds him warmer and not airy by ear.
- Not turbo for the demo: 140 ms faster, but it repeated a phrase and blurred consonants.
- Sarvam rahul stays the default until Sid picks. It's as fast (419 ms), the judge heard it as the least breathy, and the fixed lines are pre-cached.
