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
