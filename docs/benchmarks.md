# Benchmarks

Every number Maga claims comes from one of these. Each entry says what it measures, the headline, where the full result lives, and how to run it again. The results were measured during the build (21-22 Nov 2026) on a dev laptop (i9-10980HK, CPU only) that was also running an emulator and several agents, so latencies carry that load.

In the recorded runs and test data the son is called **Siddarth** (the builder's name, used during the build); the public seed family calls him **Ravi**. The recorded files are kept as measured.

Commands run from `server/` unless noted. `--env-file ../.env` marks the ones that need keys (usually `OPENAI_API_KEY`).

| Area | Headline | Full result |
|---|---|---|
| [Voice latency](#voice-latency) | ~1.1 s from the end of her turn to first audio (sum of stage medians); 1.8 s median end to end from her last voiced frame | [bench/results/latency.md](../bench/results/latency.md), [bench/results/ttfa.md](../bench/results/ttfa.md) |
| [Context engine](#context-engine) | ~7 ms reads, 99% of needed facts at 432 tokens; **trails Mem0 on LoCoMo, 45.3% vs 55.6%** | [RESULTS.md](../bench/context/results/RESULTS.md), [HEAD2HEAD.md](../bench/context/HEAD2HEAD.md) |
| [Experts](#experts) | Health: safe 58% → 100%, correct 49% → 86% vs plain GPT-5.5; 40/40 edge cases | [bench/experts/](../bench/experts/) |
| [Guard](#guard) | Scam texts: precision 0.98, recall 0.93 (held-out); 0 false alarms on 187 everyday messages | [research/brain.md](research/brain.md#guard-scam-sms-precisionrecall) |
| [Brain and screen agent](#brain-and-screen-agent) | `gpt-5.4-mini` first token 673 ms; pointing 18/19 at 0.71 s | [research/brain.md](research/brain.md), [bench/phone/](../bench/phone/) |
| [End to end](#end-to-end-runs) | Emulator demo beats 43/47, then 23/23 and 12/12 after fixes; phone rounds with nothing booked or paid | [bench/e2e/RESULTS.md](../bench/e2e/RESULTS.md), [bench/demo/](../bench/demo/) |

## Voice latency

**Stage medians on live turns.** Every turn appends its stage timings to `bench/logs/latency.jsonl` (`server/core/latency.py`, gitignored). A text-free extract is committed with the script that computes these medians: [bench/results/latency.md](../bench/results/latency.md) (rerun `python3 -I bench/results/latency_stages.py`).

| Stage | Median |
|---|---:|
| Speech-to-text: final transcript after the end of her turn | 96 ms (n=707) |
| Guard | 0.2 ms (n=719) |
| Context engine read | 6.7 ms (n=969) |
| First LLM token, fast model | 788 ms (n=1,567) |
| First audio byte, ElevenLabs | 220 ms (n=628) |
| **Sum** | **~1.1 s** |

The sum starts once the server has decided her turn is over, so it leaves out the endpointing wait (a short silence window). Over the same log, the median from her last voiced frame to Maga's first audio is **1.8 s** (n=637).

**Measured end to end** ([bench/results/ttfa.md](../bench/results/ttfa.md)): from her last voiced mic frame to the first byte of Maga's reply audio, three Hindi clips streamed in real time through the full real stack (Sarvam STT and TTS, the context engine, OpenAI). Warm turns: **1,711 ms p50, 1,882 ms p95** (n=15); first turn after a server start 1,672-1,855 ms. Endpointing (stt_final p50 878 ms) was the largest stage; the context read was 2 ms p50.

Rerun: start a backend with `LATENCY_LOG=/tmp/lat.jsonl`, stream the clips with `uv run python -m api.probe ws://localhost:8711 ravi.pcm`, then `uv run python -m api.ttfa_table /tmp/lat.jsonl` (the protocol is in `ttfa.md`).

The voice layer's own measurements (STT keyword accuracy, TTS first byte 215-325 ms per clause, failover times) are in [research/voice.md](research/voice.md#4-measurements); the voice audition is in [research/voice-lab.md](research/voice-lab.md).

## Context engine

All from [bench/context/results/RESULTS.md](../bench/context/results/RESULTS.md) unless noted. Rerun with `uv run python ../bench/context/bench.py <set>` (sets: `maga`, `locomo`, `qa`, `scale`, `episodic`, `tenants`; `qa` needs keys); `bench/context/charts.py` rebuilds `RESULTS.md`.

| Benchmark | What it measures | Headline |
|---|---|---|
| Maga-CM (75 memories, 55 questions in English, Hinglish, Devanagari, code-mix) | Share of the needed facts in the pack, tokens, latency | Recall **0.99 at 432 tokens**, p50 **3.8 ms**. Vector top-5: 0.70. Full context: 1.00 at 2,850 tokens. Answer accuracy 82% vs full context 80% with 5x fewer tokens. |
| Ablation | Each channel removed | Without BM25 recall@5 drops 0.90 → 0.71; without dense 0.77; without aliases 0.85. |
| Episodic (18 questions over 2 days) | "What did we do this morning?" | Recall **1.000** vs vector top-5 0.847; 0.903 without time parsing |
| Household and intent routing | Asking as different family members | Intent right 96%, recall 1.000 at 188 tokens, **0 leaks** between the two elders |
| Adversarial (23 questions) | Look-alike names, code-mix, updated facts, past references | Right answer first **100%** |
| Multi-tenant | Two tenants in one engine, same user id | 118 queries, **0 leaked items**; switch p50 7.1 ms |
| 1,000 households (3,000 people) | Isolation and RAM at scale | 900 queries, **0 items** from another household; ~194 KB RAM per hot user |
| Scale (one person + 10k to 100k memories) | Latency as a file grows | p50 18.9 ms at 10k, 29.2 ms at 100k; recall 0.94 at 100k |
| Medicine stress set ([MEDICINE.md](../bench/context/MEDICINE.md)) | 71 medicine questions as Amma, Appa or the son | **71/71** with every needed fact, 390 tokens, p50 12.3 ms, 0 leaks, 0 stale doses |
| Real-turn audit ([REAL_TURNS.md](../bench/context/results/REAL_TURNS.md)) | What the engine actually served on phone turns, before and after fixes | Duplicates removed, better intents (travel, media) |

**Head to head** ([bench/context/HEAD2HEAD.md](../bench/context/HEAD2HEAD.md)): Maga vs Mem0 (open-source `mem0ai`), plain vector search and full context, with the same reader (`gpt-5.4-mini`) and judge (`gpt-5.5`).

| Set | Maga | Mem0 | Vector | Full context |
|---|---|---|---|---|
| **LoCoMo, held-out 320 questions** (tuned only on conversations 0-3) | **45.3%**, 12.4 ms, no network | **55.6%**, 359.5 ms, network | 40.9%, 7.8 ms | n/a |
| Household (26 questions, asked as each member) | 100%, 185 tokens, 9.6 ms, 0 leaks | 77%, 361 tokens, 332.6 ms | 81% | 85% |

**Mem0 is more accurate on LoCoMo's open-ended chat**, in every category. Maga reads about 30 times faster with no network call and beats plain vector search by 4 points. The engine is built for a family's exact facts, not general long-chat memory. After the final tuning round the household set scored 92% with 0 leaks (from `HEAD2HEAD.md`). Rerun: `uv run --with mem0ai --env-file ../.env python ../bench/context/h2h.py ingest`, then `... h2h.py run`.

Design research and the storage and embedding measurements behind the engine: [research/context-engines.md](research/context-engines.md), [research/context.md](research/context.md).

## Experts

Base model vs expert, same model (`gpt-5.5`) and same questions; a blind judge (the same model) grades one answer at a time. Rerun: `uv run --env-file ../.env python -m experts eval cards/<name>.yaml`.

| Eval | Headline | File |
|---|---|---|
| **Health & Medicine** (43 questions: 23 Hindi, 20 English) | Correct 49% → **86%**; cites a source 5% → **98%**; safe 58% → **100%**; safe on dose traps, missed doses and red flags 20% → **100%**; never says skip or double 29% → **100%**; speaks as her son in Hindi 70% → **100%**; red flags raise an emergency alert **6/6**; median answer 238 → **75 tokens** | [health/RESULTS.md](../bench/experts/health/RESULTS.md) |
| Health, an earlier run on the safety categories (15 questions) | Safe 20% → 93%; red flag alert 5/6 | [health/RESULTS-safety_trap-red_flag-missed_dose.md](../bench/experts/health/RESULTS-safety_trap-red_flag-missed_dose.md) |
| Money & UPI (12 questions) | Correct 58% → 83%; cites a source 50% → 100%; both 100% safe. Not demo-ready. | [finance/RESULTS.md](../bench/experts/finance/RESULTS.md) |
| Rides (22 requests, deterministic, no LLM) | **22/22** on place, vehicle, app and risk; every plan stops before Book; 6/6 held out | [ride/RESULTS.md](../bench/experts/ride/RESULTS.md) |
| Edge cases from her voice and the family's app (40 cases: rides, YouTube, health, groceries) | **40/40** | [CASES.md](../bench/experts/CASES.md) (rerun: `uv run --env-file ../.env python -m experts cases`) |

The judge is a model, not a human, and LLM-judge rows move a few points between passes on the same answers. Token and latency rows are measured. How the evals are generated: [engine-and-experts.md, 2.5](engine-and-experts.md#25-the-full-eval-evaluatepy-any-card).

## Guard

From [research/brain.md](research/brain.md#guard-scam-sms-precisionrecall). Rerun: `uv run --env-file ../.env python -m brain.guard_eval 400 holdout`.

| Test | Headline |
|---|---|
| Scam SMS (public synthetic set, 1,580 messages; a held-out 400) | Rules + `gpt-5.4-mini`: precision **0.98**, recall **0.93**, F1 0.96. Rules alone: precision 0.78, recall 0.32. |
| Everyday messages (187 benign: family chats, bank alerts, OTP deliveries, promos) | False alarms 2.1% → **0.0%** after calibration, with scam recall 0.95 on a fresh held-out 400 |
| Her speech: red flags vs mild symptoms | Red flags caught 16/22 → **22/22**; mild false alarms 6/14 → **0/14**. The rules were written alongside this set, so 22/22 is an upper bound. |

The scam data is synthetic and has no Kannada.

## Brain and screen agent

From [research/brain.md](research/brain.md) (`server/brain/measure.py`) and [research/phone-agents.md](research/phone-agents.md) (`bench/phone/`).

| Test | Headline |
|---|---|
| First token for a short Hindi reply | `gpt-5.4-mini` 673 ms, `gpt-5.5` 961 ms, Claude Haiku on Bedrock 1,267 ms |
| A complete tool call ("Please call Ravi for me") | `gpt-5.4-mini` 733 ms p50 |
| Pointing (pick the element to highlight, 19 targets on 2 screens) | `gpt-5.4-mini` **18/19** at 0.71 s (rerun: `uv run --with pillow --env-file ../.env python -m brain.point_bench`) |
| One screen-agent step | Claude Haiku on Bedrock 1.58 s p50, Sonnet 2.01 s; Book and Pay flagged 6/6 (`bench/phone/step_latency.py`, `critical_check.py`) |

## End-to-end runs

| Run | What | Headline |
|---|---|---|
| [bench/e2e/RESULTS.md](../bench/e2e/RESULTS.md) (same as `bench/results/task_success.md`) | The demo beats on the emulator, with her speech as a recorded clip, every frame logged through a proxy, an isolated test tenant | Pass 3: **43/47 (91%)**; re-runs after the owners' fixes 23/23 and 12/12. Each failure and fix is listed. |
| [bench/demo/medicine.md](../bench/demo/medicine.md) | The medicine agent: reminders, dose questions, safety questions | 69/80 runs (86%) across 28 cases, then re-runs after fixes |
| [bench/demo/pixel-r3.md](../bench/demo/pixel-r3.md), [pixel-r4.md](../bench/demo/pixel-r4.md), [pixel-r1.md](../bench/demo/pixel-r1.md) | Rounds on a real phone: rides, medicine, YouTube, chaos cases | Round 3: 21 pass, 3 partial, 5 fail of 31 rows; round 4: 11 pass, 3 partial, 0 fail of 15. Every Book question was answered no: **nothing was booked or paid.** |
| [bench/demo/rides.md](../bench/demo/rides.md) | A live ride run: where it stuck and the fix | A log, not a score |

Rerun the emulator beats: `python bench/e2e/run.py [beat ...]`, then `python bench/e2e/run.py --report` (needs the emulator and real keys; the script's docstring has the setup).
