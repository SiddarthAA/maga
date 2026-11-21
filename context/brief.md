# Maga: Agent Build Brief

Context document for the Claude Code main agent and sub agents. Read all of it before writing code.

## 1. Mission

Maga ("son/daughter" in Kannada) is a voice-first companion for elderly people who live alone while their children live far away. It is the first thing the elder reaches for: it opens photos, plays videos, explains whatever she points the camera at, keeps her company, and quietly tells her family when something is wrong.

It speaks in the child's cloned voice, with consent from both the elder and the child, and it never pretends to be human. Maga always says it is Maga, speaking in his voice.

Base use case: an elderly parent in India, a son in the US. Longer term this becomes a generalist persona engine (a child, a milkman, a business operator), so keep persona, memory and tools cleanly separated from the first use case.

## 2. Hackathon context (hard constraints)

- Event: BUILDERS '26, run by Equal AI (call-assistant company in India). Solo entry. AI coding agents are allowed (organizers confirmed).
- Primary track: Build Challenging, Voice AI for India. Its "show us" is the same recordings on a base model and on our system. Its "stands out" is a measurable improvement on a frustration everyone knows. Everything we build needs a number.
- Judges score: a working end-to-end demo, AI-native, presentation and craft.
- Code freeze: Sunday 2 PM. No late entries. Submit: code repo, working demo (deployed link or recording), 4-5 slides (problem, what we built, how it works, what's next).
- All code written during the event; open-source libraries are fine. Do not pull in pre-built project code.
- Goal beyond the rules: a cinematic demo video that makes a stranger believe people would use this.

## 3. Principles

- **Consent and disclosure first.** No voice clone without recorded consent from the child (the voice owner) and the elder. The assistant identifies itself as Maga in the child's voice. Include a consent flow in the product and the demo.
- **Honest claims.** Every number in the slides comes from our own benchmark harness. Do not claim novelty we did not build or measure. A real graph-based retriever with a real benchmark is a legitimate headline; an unmeasured buzzword is not.
- **Reliability over breadth.** One journey that works flawlessly beats five that flake on stage. Prefer Android intents/deep links over fragile screen-tapping automation.
- **Latency is a feature.** Stream everything. Measure everything.
- **Safety.** Medical/emergency statements trigger a calm response and a family alert. Maga never gives medical dosage advice; it escalates.

## 4. Demo journeys (the five beats)

Target language for the demo: Hindi or Kannada (decide in Phase 0 based on which has the best STT/TTS/cloning support; build language as a config, not hardcoded).

1. **Wake:** "Hi Maga" / "Maga, what's up?" (always-listening wake word or tap on widget). Maga greets her in the son's voice.
2. **Photos:** "Show me my granddaughter's photos" opens the right album.
3. **YouTube:** "Put on some bhajans" opens YouTube and plays it.
4. **"What is this?":** camera opens automatically and takes a photo. If the photo is blurry or badly framed, Maga coaches her ("Amma, hold it steady, a bit closer, don't worry"). Then it reads and explains the object (medicine strip, bill, notice) in her language.
5. **Emergency (climax):** "My chest is hurting" makes Maga calm her, ask one or two short questions, and send the son an alert with a summary. Optionally offer to call the son.

Cut from scope for now: ordering groceries/milk through app UI automation. Revisit only if time remains.

## 5. Architecture overview

Five layers. Each sits behind an interface so providers can be swapped by config.

- **Voice layer:** wake word, streaming STT, streaming TTS (cloned voice), optional speech-to-speech.
- **Intelligence layer:** LLM with tool calling, provider-agnostic.
- **Memory/context layer:** graph-backed knowledge store and retriever.
- **Device/action layer (Android, Kotlin):** foreground service, wake word, intents, camera, media, calls.
- **Family/guardian layer:** alerts, severity triage, web dashboard (Next.js), consent records.

Request flow: wake word, then streaming STT, then (context retrieval in parallel with intent classification), then LLM streaming with tool calls, then streaming TTS in cloned voice, with device actions executed as tool calls return.

Latency trick: a small set of pre-synthesized acknowledgements in the cloned voice ("haan amma", "ek minute") plays instantly while the model thinks. Track time-to-first-audio with and without it.

## 6. Phase 0: research tasks (do these first, report back before building)

Produce a short comparison matrix with measured results on our own Hindi and Kannada test clips (record ~20-30 clips: names, numbers, Hinglish, noisy background, slow elderly speech with pauses). Do not rely on vendor claims.

### 6a. Layer 1: AWS (organizers gave AWS credits)

Check what AWS offers for voice and whether it supports Hindi and Kannada:

- Streaming speech-to-text (Amazon Transcribe) and its language/streaming support.
- Text-to-speech (Amazon Polly) voices and languages, and whether any voice cloning/custom voice exists.
- Any speech-to-speech models on Amazon Bedrock (e.g. Nova Sonic) and their language support.
- Which Bedrock models are available for the intelligence layer (see section 7).

Verify everything against current AWS documentation; do not assume.

### 6b. Layer 2: free/open or credit-backed voice providers

Evaluate candidates for STT, TTS, voice cloning and S2S, prioritizing Indian-language quality, streaming latency and cloning support. Candidates to check (verify current availability, licensing, free tiers):

- Sarvam AI (STT/TTS for Indian languages; we may get API credits at the event).
- ElevenLabs (voice cloning; also Equal AI's voice partner, which may be relevant).
- AI4Bharat open models (Indic ASR/TTS), Whisper variants, open TTS/cloning models such as XTTS-v2, F5-TTS/IndicF5, Indic Parler-TTS.
- Any other provider with generous free credits.

For each: languages, streaming support, first-byte latency, cloning quality from a short sample, cost/credits, license, local-runnable or API-only.

### 6c. Layer 3: fallbacks

Pick one fallback per component so a provider outage or rate limit on demo day does not kill the demo.

### 6d. Gate: voice cloning feasibility

First decision gate. Confirm at least one option can clone a voice in the chosen language with acceptable quality and latency from a short consented sample. If none can, fall back to a high-quality non-cloned warm voice and keep the consent/family story via a pre-recorded greeting from the child. Report the decision.

## 7. Intelligence layer

- One `LLMProvider` interface with implementations for AWS Bedrock and OpenAI, switchable by env var (both have credits). Support streaming, tool calling and structured output.
- Model routing: a fast, small model for wake-phrase intent, acknowledgements and tool selection; a stronger model for open conversation, camera/vision understanding and emergency triage.
- Tools (initial): `open_photos(person|album)`, `play_youtube(query)`, `open_camera_and_capture()`, `describe_image(image)`, `coach_photo(quality_feedback)`, `alert_family(severity, summary)`, `call_family()`, `remember(fact)`, `recall(query)`.
- System prompt encodes persona (warm, calm, Hindi/Kannada code-mixed as the elder speaks), safety rules, and the disclosure rule.

## 8. Memory and context layer (a main technical focus)

Goal: retrieve the right amount of the right context quickly, and be able to prove it.

- **Store:** people (family, neighbours), health routines (medicines and schedules as stated by the family), preferences (bhajans, shows), events and conversations, places, objects she has asked about.
- **Representation:** a knowledge graph (entities and typed relations) plus embeddings for semantic lookup. Candidate stores: embedded graph DB (e.g. Kuzu), Postgres with pgvector plus relational edges, or Neo4j. Choose what runs locally with the least setup; start simple.
- **Retrieval pipeline:** extract entities from the utterance, expand through the graph (1-2 hops, weighted by recency and relevance), merge with semantic top-k, rerank, and fit to a context token budget.
- **Benchmark against a naive baseline** (plain vector top-k): build a small labeled set of questions ("what medicine does she take at night?", "who is Priya?"), and report retrieval precision/recall, tokens used, and p50/p95 latency. Target retrieval latency well under 100 ms locally; measure and report the actual number.
- Also write episodic memory after each conversation (summaries, mood, anything the family should know).

## 9. Device/action layer (Android, Kotlin)

- Foreground service with always-listening wake word (evaluate openWakeWord and Porcupine; check licensing and Indic-accent robustness), plus a home-screen widget as tap-to-talk fallback.
- Actions through intents and deep links (Gallery/Photos, YouTube, Camera, Dialer, WhatsApp). Use AccessibilityService only if something cannot be done otherwise.
- Camera flow: capture, quality check (blur/lighting/framing) on-device, spoken coaching loop, then upload to the vision model.
- Audio: low-latency capture, VAD with semantic endpointing (elderly speakers pause mid-sentence; do not cut them off), barge-in support.
- Demo fallback: a web simulator of the phone flow in the Next.js app in case the device misbehaves on stage.

## 10. Family/guardian layer

- Severity levels: info (daily summary), attention (missed medicine, repeated confusion), critical (health emergency, scam-like situation). Critical alerts go out immediately with a transcript summary.
- Delivery: push/SMS/WhatsApp or whichever is fastest to wire up; Next.js dashboard shows live status, recent conversations and consent records.
- Consent record: who consented to voice cloning, when, with the stored sample reference. Revocable.

## 11. Metrics we must be able to show

- Time-to-first-audio (end of user speech to first audio byte): p50/p95, with and without pre-cached acknowledgements.
- STT word error rate and entity error rate (Indian names, medicine names) on our recorded clips, baseline model vs our system.
- Endpointing quality: premature cutoffs per 100 utterances, silence-based VAD vs semantic.
- Retrieval: precision/recall and latency, graph hybrid vs naive vector.
- Task success on the five demo beats over repeated runs.

Build a benchmark harness early (Phase 1) so every later change is measurable. Output a results table the slides can lift directly.

## 12. Stack and working style

- Develop fully local first (local DB, local services); personalize or lock the stack after Phase 0 decisions. Do not over-engineer.
- Mobile: Kotlin Android app. Web: Next.js (dashboard, simulator, consent flow). Backend: your choice, kept simple and typed.
- Config-driven provider selection (`.env`); never commit secrets; log latencies for every stage.
- Repo layout suggestion: `/android`, `/web`, `/server`, `/bench`, `/docs`. Keep a running `DECISIONS.md` with what was chosen and why.

## 13. Phases

Work backwards from the Sunday 2 PM freeze; leave the last 2-3 hours for demo recording and slides.

- **Phase 0 (first ~90 min):** research matrix, voice-cloning gate, choose language, set up repo, secrets, provider abstractions.
- **Phase 1:** end-to-end voice loop (wake, STT, LLM, TTS) with latency logging and the benchmark harness.
- **Phase 2:** device actions for beats 2-4 (photos, YouTube, camera coaching).
- **Phase 3:** memory/graph retrieval and its benchmark.
- **Phase 4:** emergency flow, family alerts, dashboard, consent flow.
- **Phase 5:** polish (UI, voice persona, error handling, offline/fallback behavior), repeated demo runs.
- **Phase 6:** demo video, 4-5 slides, repo cleanup, submission. Code freeze buffer.

## 14. Working agreement for the agents

- Read this brief fully. Start with Phase 0 and report findings and recommendations before committing to providers.
- Ask before making irreversible choices (language, voice provider, DB). Otherwise make reasonable decisions, record them in `DECISIONS.md`, and keep moving.
- Use sub agents for parallel work (e.g. provider benchmarking, Android actions, dashboard) but keep one owner for architecture and interfaces.
- Anything we claim in the demo or slides must be backed by a measured result in `/bench`.

## 15. Open questions for the owner

| Question | Answer (2026-11-21) |
|---|---|
| Demo language: Hindi or Kannada? | **Open**: decided after Phase 0 measurements |
| Which test device(s) are available for Android? | **Both**: a physical Android phone for the demo, plus the emulator for development |
| Do we get Sarvam or ElevenLabs credits at the event? | **Sarvam: yes**, a key with 100 credits (`SARVAM_API_KEY` in `.env`). ElevenLabs: none confirmed. We may buy credits for the best voice model if Phase 0 justifies it. The owner also mentioned "treg.to" (not yet checked what it is) |
| Who is the real "son" for the demo voice sample and consent? | **Open**: presumably the owner (Sid) |
