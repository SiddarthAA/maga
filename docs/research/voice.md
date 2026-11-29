# Voice: research and measurements

Owner: `voice`. Code: `server/voice/`. Every number below was measured from this laptop on 2026-11-21 unless marked as a vendor fact. Reproduce: `cd server && uv run --env-file ../.env python -m voice.bench stt --keyterms` and `... voice.bench tts --fresh`; offline checks: `uv run python -m voice.test_voice`.

## 1. Chain (DECISIONS #10)

```
mic 16 kHz s16le ──► Sarvam realtime STT, two sockets on the same audio
                       ├─ mode=translate  → final = English pivot (Transcript.english → Turn.text)
                       └─ mode=transcribe → partials = live captions, final = her words (Transcript.text → Turn.native)
brain replies in Hindi (Devanagari) ──► clause splitter ──► Bulbul v4-flash HTTP stream, linear16 16 kHz ──► app
                                                     └──► disk cache (sha1 of provider|model|voice|lang|pace|text)
```

## 2. Sarvam facts (docs + `sarvamai` 0.1.48 SDK source)

**STT**
- Realtime endpoint `wss://api.sarvam.ai/speech-to-text-realtime/ws` (`client.speech_to_text_realtime_streaming`). Model `saaras:v4` (the only one valid there; `saaras:v3-realtime` is legacy). The older `/speech-to-text/ws` still exists (legacy). The docs no longer mention Saarika; Saaras v4 covers both jobs through `mode`.
- `mode` applies to the **final only**: `transcribe` (native script), `translate` (to English), `verbatim`, `translit`, `codemix`. **Partials are always plain transcription in native script**, whatever the mode. The final carries only `text`: there's no native text in a translate final, which is why we run two sockets.
- `stream_type`: `fast` (low-latency partials; we use this), `balanced` (default), `simulated` (no partials).
- Server VAD (`endpointing=vad`, the default) with `silence_duration_ms` (default 1000), `threshold` 0.3, `prefix_padding_ms` 300, `min_speech_duration_ms` 250; or `endpointing=manual` with `speech_start`/`speech_end`/`flush`.
- `keyterms`: a JSON array of up to 50 terms of 64 chars or less (v4 only). This is how names and medicines get biased (backend passes people, aliases and routine titles).
- Audio: JSON `{"event":"audio_input","audio":"<base64>"}`, mono `linear16` at 16 or 8 kHz, ~100 ms frames recommended (3,200 bytes), 500 ms cap per frame on `fast`.
- Events: `session.begin`, `vad.speech_start`, `transcript.partial`, `vad.speech_end`, `transcript.final` (with `utterance_idx`), `session.end` (with `audio_duration_s`, the billed quantity), `error`. **The server does not close the socket after `session.end`**: the client has to stop reading itself, or it hangs.
- Inactivity: 60 s without audio closes the socket (1008). A `ping` keeps it open (we ping after 20 s idle).
- Partials repeat themselves on rewrites (e.g. `फोन लगाओ फोन लगाओ`). Treat them as live captions only, never as the turn text.

**TTS**
- Models: `bulbul:v4-flash` (latest, 200+ persona voices `name_lang_style`, ₹2 per 1,000 chars) and `bulbul:v3` (37 speakers, ₹3 per 1,000 chars); v2 is legacy. v3/v4 have no pitch or loudness controls; `pace` is 0.5-2.0, and preprocessing is always on (numbers, English words).
- Transports: REST (2,500 chars), **HTTP stream `POST /text-to-speech/stream`** (3,500 chars, raw audio as it's generated; we use this), and a WebSocket `/text-to-speech/ws` (one connection, many utterances, base64 chunks).
- `output_audio_codec=linear16` gives **raw headerless s16le PCM** at `speech_sample_rate` 8000/16000/22050/24000 (verified: no RIFF header, starts with zeros).
- Measured transport probe (one short line): HTTP stream first byte 417 ms cold and 234 ms warm. The WebSocket took 276 ms to connect plus 226 ms to first byte, so it's no faster than a warm HTTP stream and needs a socket kept per session. HTTP wins on simplicity.
- httpx's default keepalive (5 s) drops the TLS connection between turns; we pass our own client with `keepalive_expiry=600` and `warm()` opens it at startup.

**Pricing and limits** (vendor): STT ₹0.49/min (realtime, streaming and batch alike, billed per second; two sockets means ₹0.98 per minute of her speech); TTS as above. Pay-as-you-go limits: 20 concurrent STT sockets, 60 concurrent TTS sockets, 60 TTS REST/HTTP requests per minute.

## 3. Endpointing for elderly speech

- Server VAD with `STT_SILENCE_MS=1000` (tunable). In the clip set, a **900 ms mid-sentence pause** (c08) stays one turn.
- **Trailing filler hold:** if the final's native text ends on a connective or filler (`और, तो, फिर, मतलब, कि, वो, लेकिन`, `aur/toh/matlab`, `um/hmm`...), the turn is held another `STT_FILLER_HOLD_MS=1500` ms; if she resumes, the two finals merge (native and English concatenated). c10 has a **1.4 s pause right after 'कि और'** and stays one turn (it was split before the danda fix; there's a test for it now). Cost: the merged English is two translations glued together ("Tell Priya to do more. I also brought milk."), which is worse than one translation of the whole sentence.
- Latency marks (`bench/logs/latency.jsonl`): `stt_first_partial` (first loud frame to first non-empty partial), `endpoint` (last loud frame to `vad.speech_end`), `stt_final` (last loud frame to the final we yield; `finalize_ms` is `speech_end` to final; `held` flags a filler merge). "Loud" means a frame peak of 800 or more, used for the marks only.
- Lever: lowering `STT_SILENCE_MS` buys back latency almost 1:1 but splits slow speakers. The app's `end_of_speech` hint (button release) ends the audio iterator, which sends `end` to both sockets and finalizes at once. **Measured: final 381-431 ms after her last voiced frame** (4 clips, 150 ms of audio after the last voiced frame, then end; 768 ms on the first, cold stream), against 1.42 s when waiting for the VAD. That's the biggest single ttfa lever, and the backend already wires it.

## 4. Measurements

**Clip set:** 10 short Hindi/Hinglish utterances synthesized with Polly Kajal (neural, hi-IN, 16 kHz), with names (Ravi, Priya, Dr. Sharma), a medicine (Metformin), OTP and bhajan, plus one 900 ms mid-sentence pause and one 1.4 s pause after a trailing 'और'. The clips are streamed in real time (100 ms frames every 100 ms) with 2.5 s of trailing silence. They are synthetic, so a real elderly voice will do worse; Sid's recordings should replace them.

| STT (Sarvam saaras:v4, fast, 2 sockets) | no keyterms | keyterms |
|---|---|---|
| First partial after voice onset, p50 | 881 ms | 1,029 ms |
| **Final after her last voiced frame, p50 (max)** | **1,419 ms (1,478)** | **1,417 ms (1,477)** |
| ...of which the silence window plus VAD lag (`endpoint`) | ~1,230-1,300 ms | same |
| ...of which finalize (`speech_end` to final) | ~260-280 ms | same |
| Native text similarity to the script (difflib ratio), mean | 0.91 | 0.91 |
| English keywords kept (names, medicine, OTP...) | 18/19 | **19/19** |
| Turns kept whole (pauses not split) | 9/10 (filler bug, since fixed) | **10/10** |

Errors seen: "Dr." is transcribed as `डी आर` in native text both ways (English becomes "Dr. Sharma" only with keyterms); "OTP" dropped without keyterms (`वो मांग रहे थे` → "asking for something") and fixed with them; Metformin comes back in Devanagari (`मेटफॉर्मिन`), which costs similarity but is correct.

| TTS (bulbul:v4-flash, shubh_enhi_companion, HTTP stream, 16 kHz PCM) | value |
|---|---|
| **First byte per clause (API, warm TLS), 5 replies** | **215-325 ms (p50 245)** |
| First audio after the first LLM token (fake LLM: 4 chars per 25 ms), API | p50 408 ms (321-578) |
| Same, all clauses cached | p50 153 ms (bound by the fake LLM's typing speed) |
| Cached clause read | 0.2 ms |
| **Ack cache hit** (`await tts.ack()`) | **0.04 ms** p50 (max 0.08) |
| Outlier | one 5.7 s first byte on the very first request of a run (not reproduced in 3 later cold starts at 324-382 ms) |

**End to end** (backend's measurement on main, warm turn): ttfa 1.92 s from her last voiced frame = stt_final 849 ms + context 2 ms + brain first text 745 ms + TTS first byte 257 ms. With the ack, she hears 'हाँ माँ' about 800 ms after the final if the brain is slow.

**Voice choice (no cloning tonight):** a round trip of one line (TTS then our STT) is equally intelligible for all five candidates (similarity 0.81-0.83, identical English). Default: **`shubh_enhi_companion`**, a Hinglish 'companion' persona with the slowest, calmest delivery (6.6 s for the line vs 4.0 s for v3 `shubh`), which suits elderly listeners. Samples for Sid to pick by ear are in `server/data/voice_samples/*.wav` (gitignored); switch with `TTS_VOICE`.

**Credits used (approx.):** STT ~4 socket-minutes ≈ ₹2; TTS ~1,000 chars ≈ ₹2. **About ₹4 of 500.** Every TTS output is cached, so demo reruns of the same lines are free.

**Failover:** if a Sarvam TTS clause fails before its first byte, Polly Kajal (neural, hi-IN, female: Polly has no male Hindi voice) speaks that clause (`TTS_FALLBACK=aws`, the default; `TTS_PROVIDER=aws` uses Polly outright). Measured: a forced failure (bad voice id) took 1.6 s from text to audio, including the failed request and a cold boto3 client. Our AWS creds are temporary STS keys, so the fallback only works while they last.

**STT fallback (OpenAI):** `voice/openai_stt.py`. It kicks in automatically when a Sarvam socket fails to open or errors mid-turn: the current turn's audio is replayed into it and it handles the rest of the stream (`STT_FALLBACK=openai`, the default; `STT_PROVIDER=openai` forces it). It uses a local energy VAD (frame RMS ≥ `STT_VAD_RMS`=300, hangover `STT_SILENCE_MS` + 200 ms, because soft syllables read as silence), then `gpt-transcribe` (OpenAI's current model, with `keywords` for names) for her words, then gpt-5.4-mini (reasoning off) to translate them into English. It has no partials and no filler hold.
- I tried `whisper-1` translations first, the only OpenAI file model that outputs English directly (deprecated, shuts down 2027-02-26). Run in parallel with transcription it came in about 500 ms faster, but it returned **romanized Hindi instead of English on 2 of 5 clips** ("Mujhe koi accha sa bhajan sunao."), even with an English prompt sentence plus a list of names. Not used.

| OpenAI fallback (5 clips, keyterms) | value |
|---|---|
| Final after her last voiced frame, waiting for the local VAD | p50 **2,668 ms** (2,601-2,876): 1.2 s hangover + ~0.8 s transcribe + ~0.6 s translate |
| Final with the app's `end_of_speech` (4 clips) | **1,501-1,752 ms** |
| Native similarity / English keywords / turns whole | 0.96 / 7/8 / 5/5 ("गोली" was heard as "कोली" and became "bhakri") |
| Forced failover, Sarvam key invalid at connect | turn recovered intact, final at 2,705 ms |
| Forced failover, Sarvam socket drops 1.5 s into the sentence | turn replayed and recovered intact, final at 2,725 ms |

Every failover logs a `stt_failover` stage with the error.

## 5. Later: speech-to-speech and cloning

- Sarvam has `voice_cloning` and `voice_cloning_streaming` clients in the SDK (Instant Voice Cloning, ₹2 per 1,000 chars, beta): a short reference clip gives a voice id. This is the natural next step for 'the son's voice', with consent (DECISIONS #10 says only after the core works).
- Speech-to-speech (OpenAI Realtime, Gemini Live) would collapse STT, brain and TTS into one hop, but it loses the English pivot and the context and guard steps between hops, and Hindi voice quality is weaker than Bulbul's. Not for tonight.

## 6. Per-turn language and ElevenLabs live (DECISIONS 35, 39)

**Language per turn:** the caption socket now runs `mode=codemix` (Hindi in Devanagari, English words in Latin), and each final's `Transcript.lang` comes from the script of its words: `en-IN` if fewer than 20% of the words are Devanagari, else Hindi. `lang='auto'` opens the sockets as hi-IN.
- I measured Sarvam's own `language_code=auto` first. It took the short Hindi "रवि को फ़ोन लगाओ" for English and returned "Ravi ko phone lagao.", so its detection isn't used.
- The fixed hi-IN `transcribe` mode, the old caption socket, writes English speech in Devanagari ("प्लीज कॉल रवि एंड टेल हिम…"). Codemix fixes that.
- Results with lang=auto: two English clips → `en-IN`, Latin captions, English pivot unchanged. Three Hindi/Hinglish clips → `hi-IN`, e.g. "Ravi को phone लगाओ।", "Dr. Sharma के साथ मेरी appointment कब है?".
- The OpenAI fallback does the same, with `languages=["hi","en"]` on auto, and skips translation for English turns.

**ElevenLabs as a live TTS** (`voice/eleven.py`): set `TTS_PROVIDER=elevenlabs`, `ELEVENLABS_VOICE_ID` (default George; Alice = `Xb7hH8MSUJpSbSDYk0k2`) and `ELEVENLABS_MODEL` (default `eleven_flash_v2_5`). It streams `pcm_16000` clause by clause through the same cache and `normalize_for_tts`, sends `language_code` on flash/turbo, and falls back to Sarvam per clause. Measured on this laptop:

| | value |
|---|---|
| First byte per clause, flash_v2_5, George / Alice (API) | **188-208 ms** (Sarvam bulbul: 250-365 ms) |
| First audio after the first LLM token (fake LLM, 4 chars per 25 ms) | 239-241 ms for a short first clause; ~460 ms when the first clause is a 37-char sentence |
| First byte per clause, multilingual_v2, George | 277 ms |
| Cached clause / ack | 0.25-0.33 ms / 0.16 ms |
| Forced failure (bad voice id) → Sarvam speaks it | 1.4 s cold; `warm()` now also warms the Sarvam fallback |
| ElevenLabs characters spent testing | 130 (4,505 of 10,000 used in total) |

## 7. Per-utterance Sarvam sessions (the Pixel window 3 bug)

**What went wrong:**
- `stt.stream()` used to keep ONE Sarvam session open for the whole app connection.
- Sarvam closes a session after 1800 s (`session_time_limit_exceeded`), and a connect sometimes timed out at 3 s.
- After either one, the failover stuck to OpenAI for the rest of the connection, so stt_final was 2.4-3.5 s and ttfa p50 was 3.2 s.

**Now (`voice/sarvam.py`):**
- Each utterance takes a pre-opened spare socket pair the moment her first audio arrives, and closes it after the final.
- The next spare opens in the background. Idle spares are pinged every 20 s, and replaced if one dies or is older than 20 min.
- A failure sends only that utterance to OpenAI, replaying its buffered audio. After 3 failures in a row OpenAI is preferred for 60 s, then Sarvam is tried again.
- Sarvam's session cap, or a dead spare, mid-utterance reconnects and replays instead of failing over.
- New marks: `stt_provider` (per final), `stt_connect` (time spent waiting for a pair), `stt_reconnect`, and `stt_failover` (with a fails count).
- Offline checks in `voice.test_voice` cover each case with fake sockets: one session per utterance, the cap mid-utterance, a one-utterance failover, and the breaker.

## 8. Maga's voice per parent (DECISIONS 54)

- `tts.stream(..., voice)` and `tts.ack(lang, voice=...)` take `'son'` or `'daughter'`.
- **ElevenLabs:** `son` → `ELEVENLABS_VOICE_SON` (default `george`), `daughter` → `ELEVENLABS_VOICE_DAUGHTER` (default `alice`). Both are the tuned flash presets. The round-6 `ELEVENLABS_VOICE_ID` still names the son voice if `_SON` isn't set.
- **Sarvam:** `son` → `TTS_VOICE` (default `rahul_hi_conversational`, pace 0.9, temperature 0.3), `daughter` → `TTS_VOICE_DAUGHTER` (default `kavya_hi_conversational`, pace `TTS_PACE_DAUGHTER`=1.0, the lab's best Sarvam daughter).
- A preset name or a raw voice id still works. An ElevenLabs name reaching Sarvam maps to the son voice.
- The cache key includes the voice and its model and settings.
- **Fallback keeps the persona:** a daughter clause that fails on ElevenLabs (every key dead) is spoken by Sarvam's daughter voice. Polly has one voice for both.
- **Acks:** the daughter's say "देखती हूँ".
- **`warm()`** pre-synthesizes the acks for both voices and the brain's fixed lines (`brain.fixed_lines(lang=, speaker=)`, the 25 of 34 lines per speaker with no `{placeholder}`). `tts.precache(lines, lang, voice)` does it for any list, split into clauses exactly as `tts.stream` will.
- Live check: ElevenLabs warm for both voices took 0.7 s, then first audio 198 ms (George) and 184 ms (Alice). Sarvam rahul/kavya stream fine.
- Offline test: `test_voice_per_parent`.
- **Fixed-line pre-cache, measured:** the first `warm()` on Sarvam (acks plus 25 lines × 2 voices) takes 39 s; backend runs it as a background task at startup. A second `warm()` takes 46 ms, and a cached line plays in 0.4 ms ('…देखकर बताता हूँ।' / '…बताती हूँ।'). On ElevenLabs the same pre-cache costs about 1,000 credits once (≈1,021 characters per speaker at 0.5 per character).

## 9. Listen windows (Pixel round 3)

Two bugs from round 3:
- **'मॉल।' was heard as 'मगा।'.** Backend passes seven forms of the assistant's name as keyterms (Maga, Hey Maga, मगा, नमस्ते मगा…), which pull a short answer toward the name.
- **A previous 'नहीं' merged into her next sentence.** The window closed on 'नहीं' before Sarvam's final arrived. No audio flows while the mic is gated, so Sarvam never heard silence; when the next listen opened, its audio landed in the same pending utterance.

**Fix:** `stt.stream(audio, lang, session=, keyterms=, listen=)`, where `listen` is an optional callable returning `(listen id, expects_reply)`.
- **New listen id → fresh transcript.** Audio still pending from an older listen is dropped, including its Sarvam session, any held filler turn and the OpenAI fallback's buffer. The new utterance starts with the chunk that showed the change, and an `stt_listen_reset` mark is logged.
- **expects_reply windows** (opened by Maga's question) use keyterms without the assistant's name (`STT_NAME_TERMS`, default `maga,मगा,मागा`, substring match). Tap-to-talk windows keep it.
- Both keyterm sets get a warm spare at stream start. Live: socket wait 0 ms on a tap window and then on a reply window.
- Saved places (names and aliases) belong in the keyterms; backend builds that list.
- Offline test: `test_listen_windows`.

## 10. ElevenLabs v3 with situational tone (Sid's pick)

- **Model:** `george` and `alice` now speak on `eleven_v3` with stability 0.5 ('Natural') and similarity 0.9, and no `speed` is sent. Each clause is prefixed with an audio tag for the line's tone; v3 interprets it and never speaks it (checked by an STT round trip). `ELEVENLABS_MODEL=eleven_flash_v2_5` forces flash.
- **Fallback, per clause:** if v3 errors or its first byte takes longer than `ELEVENLABS_V3_FIRST_BYTE_S` (2.0 s), flash v2.5 speaks that clause with the round-6 settings. That audio isn't cached as v3, and each one logs a `tts_v3_fallback` mark. If every key is gone, Sarvam speaks, as before.
- **Tone:** a rule table, `voice/common.py TONES`, first match wins, Hindi and English:

  | Moment | Tag |
  |---|---|
  | emergency or distress | `[calm, reassuring, slow]` |
  | medicine reminder | `[gently]` |
  | scam warning | `[serious, firm but kind]` |
  | apology or failure | `[softly, apologetic]` |
  | ride or booking update | `[cheerfully]` |
  | praise or confirmation | `[warmly, happy]` |
  | a question to her | `[warmly, curious]` |
  | anything else | `[warmly]` |

  The first clause decides, and the tone carries through the line.
- **Cache:** the key includes the model, the settings and the tone. `warm()` pre-warms acks and fixed lines for both voices in the background, capped at `WARM_CAP`=150 lines. `tts_first_byte` marks now carry the model and tone.
- **Measured live** (George, one line per tone, from our server):

  | | first audio |
  |---|---|
  | uncached | **879-1,227 ms**, median ~1.0 s |
  | cached | **0.2-1.2 ms** |

  The WAVs were kept in a temporary folder (`v3-tones/`) and are not in the repo.
- Offline test: `test_v3_tone` covers the classifier (one Hindi and one English line per tone), the tag prefix and its carry-over, no `speed` on v3, the v3 → flash fallback on an error and on a slow first byte (not cached), and cache separation by tone.
