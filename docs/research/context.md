# Maga's context engine: architecture and numbers

**What it is:** one local engine that knows a family. On every turn it hands the LLM the right few hundred tokens about the person speaking: who "my son" is and his number, which tablet is due and whether she took it, what she did this morning, the exact video she means by "वो वाला". It does this in single-digit milliseconds, with no LLM or network call on the read path, and keeps every tenant, family and person isolated by construction. Code: `server/context/` (engine.py, embed.py, extract.py); benchmark: `bench/context/` (`results/RESULTS.md` has every table and chart).

## Data model

- **One SQLite file per memory owner.**
  - `<tenant>/<user>.db` holds a person's own memory: medicines, dose log, routines, preferences, episodes, actions.
  - `<tenant>/household-<id>.db` holds the family graph: people, relations, doctors.
  - Isolation is a file boundary: deleting a file revokes everything. A tenant (Maga, a shop assistant, an expert) is a folder. Memberships live in `<tenant>/households.json`.
- **Tables:**
  - `fact`: text, kind, structured `meta` JSON, keywords, importance, observed, valid_from/valid_to, superseded_by, embedding. Kinds: person, relation, doctor, medication, dose_event, condition, routine, preference, event, episode, action, fact.
  - `fact_fts`: FTS5 BM25 that tokenizes Devanagari/Kannada correctly.
  - `entity`, `alias` (names, nicknames, other scripts, phone `tel:`, and per-speaker relation words such as `amma|husband`), `mention` (entity↔fact), `edge` (entity↔entity).
- **Facts are added, never overwritten.** An edit supersedes the old row (valid_to is set and it scores ×0.3). A delete hides it (superseded_by=0) but keeps it for audit.
- **One node per person.** The same phone, or the same name without a conflicting phone, is one entity (Ravi = रवि = ರವಿ). A same-named person with a different phone is someone else.
- **In RAM per hot namespace (LRU of 50):** the fact matrix (n × 384 float32), the alias dict, a sparse entity-fact graph, and the kind/time arrays. A cold open costs ~5-12 ms. A hot user costs tens of KB plus 1.5 KB per memory.

## Write path

1. **Synchronous (a few ms):** embed the fact (e5-small int8, ~3 ms), insert the row plus FTS, resolve entities, link every known name mentioned in the text (no LLM), supersede earlier versions, and add per-speaker relation aliases. The fact is searchable at once.
2. **Background (one gpt-5.4-mini call, ~1.5-4 s, off the response path):**
   - multi-script keywords and aliases (Devanagari / Hinglish / Kannada);
   - for free text: atomic dated facts, relations, supersessions;
   - **events**: 'मैंने दवाई ले ली' becomes a dose_event for the medicine due nearest that time; 'Ravi ka phone aaya tha' becomes a call event linked to Ravi.
3. **Actions** keep their exact `ref` (video id/url/title/channel, link url + sender, contact id, place). Three or more repeats become a **learned preference** with a confidence and a part of the day.

## Read path (per turn, no LLM, no network)

| step | what | typical |
|---|---|---|
| route | pure ack ("haan theek hai") → profile only; keyword rules → intent; otherwise the nearest intent prototype by the query embedding | <0.1 ms (rules) |
| sources | her file + the family file (+ another member's file only if the question names them, never for a call) | <0.1 ms |
| lexical channels (while the query embeds on another thread) | FTS5 BM25 over facts + aliases; entity/alias link on 1-3 word spans, relation words resolved for the asker; time words → window (आज/कल/सुबह/शाम/रात/अभी, last Tuesday, in October) | 0.27 ms (FTS) + <0.1 ms, overlapped with the embedding |
| query embedding | e5-small int8 ONNX, 384-d | 3.01 ms (3.4 ms until ready) |
| semantic channels | dense cosine (exact, numpy), facts of linked entities ordered by similarity, personalized PageRank over the entity-fact graph | 0.34 ms including fusion |
| fuse | weighted RRF (k=10; explicit time words ×2), × recency / importance / validity, × intent's kind boost | (in the line above) |
| pack | per-intent cap (call 250 … general 800 tokens): contact card phrased for the asker / today's dose status / the exact past actions with refs / "Now: Saturday 7:05 AM, usual: bhajans" / profile / recent conversations, then facts above 0.4× the top score | 0.14 ms |
| **total** | | **4.11 ms p50 / 5.56 ms p95 (Maga-CM, warm, CPU)** |

## Why it beats vector RAG (measured, same embedder for every system)

| what vector top-k misses | what the engine does | measured |
|---|---|---|
| code-mixed, Devanagari, Hinglish questions | write-time multi-script aliases + folding + correct Indic tokenization | Maga-CM: vector top-5 recall 0.70 → ours 0.99 |
| "call my wife" (who is that, for whom?) | per-speaker relation aliases + one node per person + a contact card | 12/12 right first, both write orders |
| "what did we do this morning", "kal subah wala bhajan" | time windows + recent conversations | episodic recall 1.00 vs 0.85 (vector) |
| "how much Metformin now?" after a dose change | supersession; the newest wins, the old one is marked | adversarial 'updated facts' 4/4 |
| "वो वाला वीडियो", "do that again", "the link Ravi sent" | actions with refs + a reference intent | adversarial 'past references' 8/8 |
| tokens | intent-specific caps + adaptive cut | household packs 188 tokens (unrouted 255); Maga 432 vs 2,850 full context |
| privacy between people | separate files, member files only when named | 0 leaks: household set, 1,000 households, 2 tenants |

<!-- h2h -->
**Head-to-head** (`bench/context/HEAD2HEAD.md`; same gpt-5.4-mini reader and gpt-5.5 judge for all). On LoCoMo (100 stratified questions), **Mem0 wins on answer accuracy**: 57% with 874 tokens, 361 ms retrieval and 625 LLM calls at write time. Full context gets 52% with 24,041 tokens; our engine with the same write-time call budget and plain hybrid ranking gets 50% with 483 tokens and 11 ms; Maga's intent-routed pack, tuned for an elder's assistant, gets 38% on raw turns and vector top-10 44%. On the Maga household set: Maga 100% (185 tokens, 0 leaks), Mem0 77% (0 leaks), vector 81%, full context 85% (305 tokens). Graphiti/Zep was not run (it needs a graph database plus several LLM calls per episode; it didn't fit the time box on a shared 16 GB machine). **Round 7 (held-out protocol: tuned on conversations 0-3, reported on 320 questions from 4-9):** the production retrieve reaches 45% vs Mem0 56% and vector 41%, so Mem0 still leads by about 10 points on LoCoMo; we keep the household lead (92%, 0 leaks), 12 ms local reads, and the same write-time call budget.
<!-- /h2h -->

## Headline numbers

| measure | result |
|---|---|
| Maga-CM recall at the 800-token budget (51 code-mixed questions) | **0.99** with 432 tokens (vector top-5 0.70, keyword top-5 0.83, full context 1.00 with 2,850 tokens) |
| Episodic ('what did we do this morning', 'kal subah wala bhajan') | recall **1.00** (vector top-5 0.85) |
| Household (Amma, Appa, Ravi): routed recall / tokens / leaks / intent accuracy | **1.00** / 188 / **0** / 96% |
| 'call my wife / husband / son' from each elder (en, hi, Hinglish) | **100%** right first, phrased for the asker |
| Adversarial (look-alike names, code-mix, changed facts, past references) | **100%** right first (23 questions) |
| LoCoMo-10 (1,536 questions, raw turns) | recall 0.635 at budget 800 vs vector k=10 0.578 |
| Answer accuracy (gpt-5.4-mini reader, gpt-5.5 judge; earlier engine) | Maga-CM 82% with 574 tokens vs full context 80% with 3,070 |
| Read latency, Maga-CM, warm | p50 **4.11 ms**, p95 5.56 ms |
| One user with +10k / +50k / +100k memories | recall 0.97 / 0.96 / 0.94; p50 19 / 18 / 29 ms, p95 30 / 38 / 62 ms |
| 1,000 households / 3,000 people | **0 leaks** in 900 queries; random user p50 3.4 ms / p95 5.8 ms; ~194 KB RAM per hot user; 176 MB on disk |
| Two tenants (Maga + a shop assistant), same user id | 0 leaks in 118 queries; switching tenants costs ~0 ms warm |

All measured on the dev laptop's CPU while the rest of the team was building; repro commands are in `bench/context/bench.py`'s docstring. Caveats: Maga-CM, the household set and the adversarial set were written by us, and the fusion constants were tuned on Maga-CM. LoCoMo is the held-out check, and its gains are modest.

---

# Build log: what we built and what we measured

Built 2026-11-21 on the design in `context-engines.md` §4. The code is in `server/context/`, the benchmark is in `bench/context/`, and the full tables and charts are in **`bench/context/results/RESULTS.md`**. Every number below was measured on the dev laptop (i9-10980HK, CPU only) while the emulator and five other agents were running.

## How to call it

```python
from context import make_engine           # one engine and one embedder per process
eng = make_engine()
pack = await eng.retrieve("maga", "amma", "When do I take my sugar tablet?", 800)   # ContextPack; pack.render()
await eng.write("maga", "amma", text, kind, meta)   # searchable at once; LLM enrichment runs in the background
eng.prefetch("maga", "amma", partial_text)          # fire-and-forget: warm the namespace on the first partial
eng.forget("maga", "amma", "person", 3)             # a deleted CRUD row stops being returned
```

`meta` keys: `id` (a stable CRUD id, so an edit supersedes the old fact and never deletes it), `entities`, `relations` `[[src, rel, dst]]`, `keywords`, `aliases`, `name`/`relation`/`phone` (person), `ts`, `valid_from`, `valid_to`, `importance`, `supersedes`, `deleted`. Environment knobs: `CONTEXT_EMBEDDER=e5|gemma`, `CONTEXT_EXTRACT=0|1`, `CONTEXT_EXTRACT_PROVIDER=openai|bedrock`, `CONTEXT_DIR`. Tests: `cd server && uv run pytest context/tests -q`.

## Design as built

- **Storage:** one SQLite file per (tenant, user), `server/data/context/<tenant>/<user>.db`, holding facts, a contentless FTS5 index, entities, aliases, mentions and edges.
  - FTS5 needs `categories 'L* N* Co Mn Mc'`. With the default tokenizer, Devanagari and Kannada words split at every vowel sign ("दवा" became "दव").
  - Hot namespaces stay in RAM (the fact matrix, alias dict and sparse graph) in an LRU of 50. `pragma data_version` plus a dirty flag trigger a reload after any write, even one from another process.
- **Read path (no LLM, no network):**
  1. Fold the query: lowercase, NFC, and romanization folding so dawai, davaai and davai collide.
  2. While the query embeds on a worker thread, three lookups run: FTS5 BM25, the entity/alias link on 1-3 word spans (relation words such as son, beta and बेटा link to the person), and time words (kal, yesterday, last Tuesday, pichli baar, in October).
  3. Then dense cosine, the facts of linked entities ordered by similarity, and personalized PageRank. PageRank resets on the linked entities plus the dense top 5, uses damping 0.5 and 10 iterations, and returns only what the seeds lead to.
  4. Weighted RRF (k=10), multiplied by priors: recency decay for episodes, importance, and ×0.3 for superseded or expired facts unless the query is temporal.
  5. Packing: a profile block first (medicines, people and routines, capped at 150 tokens), then facts by score with an **adaptive cut** that stops below 0.4× the top score. The cut is the recall-versus-tokens knob, swept in the bench.
  6. Pure acknowledgements ("thank you Maga", "haan theek hai") skip the lookup.
- **Write path:** the row is inserted at once, so it's searchable immediately. Then one background LLM call adds multi-script keywords and entity aliases (gpt-5.4-mini by default; Bedrock Haiku 5.5 with thinking off as the fallback, because the STS keys expire). For free text such as episodes and `remember`, the same call extracts atomic dated facts, relations and supersessions. Facts are only ever added; nothing is overwritten.

## Results

| | recall | tokens | p50 / p95 ms | answer accuracy |
|---|---|---|---|---|
| **Maga-CM, ours (budget 800)** | **0.980** | **574** | **3.3 / 4.4** | **82%** |
| Maga-CM, vector top-5 / keyword top-5 | 0.696 / 0.833 | 212 / 181 | 2.9 / 0.3 | 63% / 71% |
| Maga-CM, full context | 1.0 | 2,797 | n/a | 80% (3,070 tokens) |
| **LoCoMo-10, ours (budget 800)** | **0.660** | 579 | 4.2 / 5.1 | 45% |
| LoCoMo-10, ours k=10 / vector k=10 / keyword k=10 | 0.632 / 0.578 / 0.558 | 451 / 429 / 401 | | 42% / 40% / n/a |
| LoCoMo-10, full context | 1.0 | 21,313 | n/a | 52% (24,041 tokens) |

Maga-CM has 75 memories and 51 scored questions plus 4 acknowledgements, in English, Hinglish, Devanagari and code-mixed. LoCoMo-10 has 5,882 raw turns and 1,536 questions; its answer accuracy is on a stratified 100. Reader: gpt-5.4-mini; judge: gpt-5.5.

- **Ablation** (recall in the top 3 / top 5, profile off):
  - Removing BM25 costs 0.23 / 0.18, dense 0.18 / 0.13, time 0.06 / 0.06, aliases 0.06 / 0.06, and entity 0.02 / 0.03.
  - Removing graph *raises* the top-3/top-5 numbers (0.84 / 0.94), but graph lifts multi-hop recall inside the budget from 0.75 to 0.88, so it stays on.
- **Code-mixed:** in the top 5, the write-time aliases lift Devanagari from 0.83 to 1.00 and Hinglish from 0.75 to 0.85.
- **Speed:**
  - A prefetched (memoized) pack: 0.04 ms.
  - A cold namespace: ~5 ms.
  - Switching round-robin over 50 users: 4.4 ms p50 with the LRU, 11.3 ms with no cache.
  - Latency against namespace size: 4.4 ms at 1k memories, 11 ms at 10k, and 36 / 49 ms (p50 / p95) at 100k. The 100k case is still under the 50/80 ms target.
- **Embedder:** embeddinggemma-300m makes plain vector search much better (vector top-5 0.91 vs 0.70), and ours at fixed top-5 rises from 0.92 to 0.96. But the default pack scored the same in that run (0.951 for both, at the older cut of 0.6), at ~6x the latency and ~10x the RAM. **The default stays e5-small int8.**

## Honest caveats

- We wrote Maga-CM ourselves, it's small, and the fusion constants were tuned on it. LoCoMo is the held-out check, and its gains are modest (+5 to +8 points of recall over vector search).
- The recency/importance priors cost ~2 points on LoCoMo; they're tuned for a live assistant.
- The judge is a single LLM run, and n=100 on LoCoMo means about ±5 points of noise. LoCoMo memories here are raw turns with no extraction.
- The answer-accuracy run used 20 PageRank iterations; the shipped engine uses 10. Recall is identical on both sets.

## Round 4: household, structured profile, intent routing, events (DECISIONS 36-37)

- **Household:** `set_household(tenant, household, members, share_personal=True)` (persisted to `<tenant>/households.json`). People, relations and doctors go to the shared `<tenant>/household-<id>.db`; medicines, doses, routines and episodes go to each person's own file. `retrieve(tenant, user)` reads her file and the family file. It reads another member's file only when the question names them ("when does Appa take Atorvastatin?") and never for a call.
- **One node per person:** writes merge on the same phone, or on the same name when the phones don't conflict. A same-named person with a different phone stays separate (the son is 1 entity across both parents' entries and his aliases; two different people with the same name stay 2). Relation words are stored per speaker in the family file (`amma|husband` → Appa, `appa|wife` → Amma). `married-to` is a symmetric spouse link. The answer to a call starts with a contact card phrased for the asker: "Amma is your wife. Phone: …".
- **Intent routing (no LLM):** keyword rules first, then the nearest prototype by the query embedding. Each intent has its own token cap and a boost for the kinds it cares about (call 250, medicine 450, health 550, routine 400, conversational 650). The medicine intent adds today's status per medicine ("Metformin 500 mg - taken at 09:05 PM" / "not taken yet (due 21:00)"). How-to questions get an empty pack.
- **Events:** the background extraction call also returns events. "मैंने दवाई ले ली" becomes a `dose_event` for the medicine due nearest that time, and "Ravi ka phone aaya tha" becomes an event linked to Ravi (live: 2.8 s / 1.4 s).
- **Numbers** (`bench/context/results/RESULTS.md`, household section):
  - Routed recall 1.000 at ~190 tokens, against 0.962 at 255 tokens unrouted.
  - 0 leaks between Amma's and Appa's personal facts.
  - Intent routing is right on 28/28 questions, but the rules and the questions were written together, so treat that as an upper bound.
  - Relation resolution is 12/12 in both write orders, for both top-1 and asker phrasing.
  - p50 ~7-8 ms (under load).
