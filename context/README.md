# Project context

Start here. This folder is the shared brain for the hackathon.

| File | What's in it |
|---|---|
| [`brief.md`](brief.md) | **The Maga build brief**: mission, constraints, the five demo beats, architecture, phases, metrics. Read all of it. |
| [`../DECISIONS.md`](../DECISIONS.md) | What we've chosen and why, and what's still pending Sid |
| [`../AGENTS.md`](../AGENTS.md) | How the six sessions work together: owner table, the board, the git workflow |
| [`aws-account.md`](aws-account.md) | The hackathon AWS account: access, restrictions, every model and quota, pre-existing resources |
| `research/<handle>.md` | Phase 0 findings per session (measured, not vendor claims) |

Last updated: 2026-11-21.

## What we're building

**Maga** is a voice-first companion for an elderly parent living alone in India, speaking (with consent) in her son's cloned voice. It opens photos, plays bhajans on YouTube, explains whatever she points the camera at, and alerts the family in an emergency. It's for BUILDERS '26 (Equal AI), track **Voice AI for India**, and the code freeze is **Sunday 2 PM**. Everything we claim needs a number from `bench/`.

```
wake word ─► streaming STT ─┬─► context retrieval (graph + vector) ─┐
                            └─► intent / tool selection ────────────┴─► LLM (streaming, tools) ─► streaming TTS (cloned voice)
                                                                         └─► device actions (Android intents) as tools return
instant pre-synthesized ack ("haan amma") plays while the model thinks
```

## What AWS can cover (Phase 0 still has to measure it)

These are candidates from the event account, **not decisions**. Phase 0 compares them against Sarvam, ElevenLabs and open models on our own Hindi and Kannada clips.

| Layer | AWS candidate | Notes |
|---|---|---|
| LLM (Bedrock side of `LLMProvider`) | Claude Haiku 5.5 (fast router), Sonnet 5.5 / Opus 5.5 (conversation, vision, triage) | `us.anthropic.claude-*`; quotas are effectively unlimited for us |
| Streaming STT | Amazon Transcribe | 25 concurrent live streams. Hindi/Kannada support **not yet verified** |
| STT / audio understanding | Bedrock Voxtral Small/Mini | speech in, text out; language coverage not yet verified |
| TTS | Amazon Polly (generative) | 8 req/s. **No voice cloning** in what we've seen. Hindi/Kannada voices not yet verified |
| Speech-to-speech | Bedrock Nova 2 / 2.5 Sonic | 20 concurrent sessions; language coverage not yet verified |
| Vision (camera beat) | Claude (image input) | |
| Hosting, later | Lambda + API Gateway for request/response; Fargate for long-lived audio streams | Lambda caps at 15 min and 6 MB payloads; no GPUs anywhere |

Other credits: **OpenAI** (the other side of `LLMProvider`), and **Sarvam AI** with 100 credits. The Sarvam key works: a `sarvam-105b-conversations` test call answered in Hindi in 475 ms.

## Hard constraints

- AWS: only `us-west-2` and `us-east-1`, no GPU instances, instances 4xlarge or smaller, temporary credentials, and the account is probably wiped after the event.
- Open models (AI4Bharat, IndicF5, XTTS-v2, Whisper) can't run on GPUs here, so they're local-CPU or a hosted API.
- The real scaling ceilings are the voice services (Sonic 20 sessions, Transcribe 25 streams, Polly 8 req/s), not the LLM.
