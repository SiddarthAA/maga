# Project context

Start here. This folder is the shared brain for the hackathon: what we're building, what we've decided, and what the AWS account gives us.

| File | What's in it |
|---|---|
| `README.md` (this) | Goal, decisions so far, default stack, how to swap providers, open questions |
| [`aws-account.md`](aws-account.md) | Full inventory of the hackathon AWS account: access, restrictions, models, quotas, pre-existing resources, setup steps |

Last updated: 2026-11-21.

## What we're building

**Product idea: TBD.** What we know so far:

- It's **voice-centric**: we'll need **speech-to-text** (transcription / audio recognition) and **text-to-speech** (audio generation), possibly **speech-to-speech** (live voice conversation).
- An LLM (Claude) sits in the middle doing the thinking.

```
 mic / audio file ──► speech-to-text ──► Claude ──► text-to-speech ──► speaker
                      (Transcribe /      (Bedrock)   (Polly)
                       Voxtral)

 or, live conversation:  mic ◄──► Nova 2 Sonic (speech-to-speech, one stream)
```

## Decisions so far

1. **AWS is the default provider** for models, transcription and voice, because the event gives us an account with admin access and very high model quotas for free.
2. **Host serverless on AWS.** It's the easy way out: one account, one bill, no multi-service setup on Render or similar. We'll only reach for containers if a feature needs them (see below).
3. **Stay swappable.** Every external capability (LLM, speech-to-text, text-to-speech, hosting) should be called from one place in the code, so that moving a piece to another provider means editing one file.
4. **Region: `us-west-2`.** Only `us-west-2` and `us-east-1` are allowed (see [`aws-account.md`](aws-account.md#2-hard-restrictions)).
5. **Everything as code, nothing click-ops.** The account is temporary and probably gets wiped after the event, so anything we can't redeploy from this repo is lost.

## Default stack (and what to swap to)

| Capability | AWS default | ID / detail | Off-AWS alternatives |
|---|---|---|---|
| LLM | Bedrock: Claude Sonnet 5.5 (fast) / Opus 5.5 (smartest) / Haiku 5.5 (cheapest) | `us.anthropic.claude-sonnet-5-5`, `us.anthropic.claude-opus-5-5`, `us.anthropic.claude-haiku-5-5` | Anthropic API directly (`claude-sonnet-5-5` etc.), or any other LLM provider. Bedrock also hosts OpenAI GPT, Grok, Kimi, Qwen, etc. in the same account |
| Speech-to-text, live | Amazon Transcribe streaming | 25 concurrent streams | Deepgram, AssemblyAI, OpenAI |
| Speech-to-text, files / audio understanding | Amazon Transcribe batch, or Bedrock Voxtral | `mistral.voxtral-small-24b-2507`, `mistral.voxtral-mini-3b-2507` | Whisper API, ElevenLabs Scribe |
| Text-to-speech | Amazon Polly, generative engine | 55 generative voices, 8 req/s, 3,000 chars per request | ElevenLabs, Cartesia, OpenAI TTS |
| Speech-to-speech | Bedrock Nova 2 Sonic | `amazon.nova-2-sonic-v1:0`, `amazon.nova-2-5-sonic`; 20 concurrent sessions | OpenAI Realtime, Gemini Live |
| Backend API | Lambda + API Gateway (HTTP API) | 110 free concurrent Lambda runs, 15 min max per call | Render, Fly.io, Railway |
| Long-lived / streaming backend | ECS on Fargate behind a load balancer | 140 vCPU | Same as above |
| Frontend hosting | S3 + CloudFront, or Amplify Hosting | | Vercel, Netlify |
| Files (audio uploads) | S3 | | Cloudflare R2, Supabase Storage |
| Database | DynamoDB | | Supabase, Neon |
| Auth (if needed) | Cognito | | Clerk, Supabase Auth |
| Infra as code | AWS CDK | | |

### When serverless (Lambda) is enough vs. when to use Fargate

- **Lambda is enough for turn-based voice**: the user records a clip, uploads it, we transcribe it, ask Claude, synthesize the reply, and return audio. Upload audio to S3 with a presigned URL, because Lambda request and response bodies cap at 6 MB.
- **Use Fargate for live streaming voice**: Nova Sonic sessions and Transcribe live streams are long-lived two-way connections. Lambda times out at 15 minutes and API Gateway WebSockets add their own limits. Fargate is still "no servers to manage", it just runs a container that stays up.
- **EKS is possible but overkill**: quotas allow it (100 clusters, 256 vCPU), but it costs an hour of setup we don't need.

## Hard constraints to design around

- **No GPUs** (quota is 0), so we can't self-host Whisper or a TTS model. Use the managed services.
- **Nova Sonic allows 20 concurrent sessions**, Transcribe allows **25 concurrent live streams**, and Polly generative allows **8 requests/sec**. These are our real scaling ceilings, not Claude.
- **Credentials expire** (sessions last 12h at most). Get fresh ones from the event dashboard.
- **Never commit AWS keys.** `.gitignore` already covers `.env`.

## Open questions

- [ ] What's the product? Who's the user, and what's the one demo moment?
- [ ] Turn-based or live voice? This decides between Lambda and Fargate.
- [ ] Frontend: web app (which framework?) or mobile?
- [ ] Do we need user accounts, or is it a single-user demo?
- [ ] Who's on the team, and who owns which piece?
