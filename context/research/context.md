# Context engine: what we built and what we measured

Built 2026-11-21 on the design in `context-engines.md` §4. The code is in `server/context/`, the benchmark is in `bench/context/`, and the full tables and charts are in `bench/context/results/RESULTS.md`. Every number below was measured on the dev laptop (i9-10980HK, CPU only) while the emulator and five other agents were running.

## How to call it

```python
from context import make_engine           # one engine and one embedder per process
eng = make_engine()
pack = await eng.retrieve("maga", "amma", "When do I take my sugar tablet?", 800)   # ContextPack
await eng.write("maga", "amma", text, kind, meta)   # returns at once; enrichment runs in the background
eng.prefetch("maga", "amma", partial_text)          # fire-and-forget: warm the namespace on a partial transcript
eng.forget("maga", "amma", "person", 3)             # a deleted CRUD row stops being returned
```

`meta` keys: `id` (a stable CRUD id, so an edit supersedes the old fact and never deletes it), `entities`, `relations` `[[src, rel, dst]]`, `keywords`, `aliases`, `name`/`relation`/`phone` (person), `ts`, `valid_from`, `valid_to`, `importance`, `supersedes`, `deleted`. Knobs: `CONTEXT_EMBEDDER=e5|gemma`, `CONTEXT_EXTRACT=0|1`, `CONTEXT_EXTRACT_PROVIDER=openai|bedrock`, `CONTEXT_DIR`.

## Design as built

- **Storage:** one SQLite file per (tenant, user) at `server/data/context/<tenant>/<user>.db`, holding facts, a contentless FTS5 index, entities, aliases, mentions and edges. FTS5 needs `categories 'L* N* Co Mn Mc'`: with the default tokenizer, Devanagari and Kannada words split at every vowel sign (for example "दवा" became "दव"). Hot namespaces stay in RAM (the fact matrix, alias dict and sparse graph) in an LRU of 50. `pragma data_version` and a dirty flag trigger a reload after any write, including one from another process.
- **Read path (no LLM, no network):** fold the query (lowercase, NFC, and romanization folding so dawai/davaai/davai collide). The keyword search, the entity/alias link (1-3 word spans) and time-word parsing run while the query embeds on a worker thread. Then come dense cosine, the entity channel (facts of linked entities, ordered by similarity) and personalized PageRank (reset on the linked entities plus the dense top 5, damping 0.5). These are fused with weighted RRF (k=10) and multiplied by priors: recency decay for episodes, importance, and ×0.3 for superseded or expired facts unless the query is temporal. Packing puts the profile block first (medicines, people and routines, capped at 150 tokens), then the facts by score, with an **adaptive cut** that stops below 0.6× the top score. Pure acknowledgements ("thank you Maga", "haan theek hai") skip the lookup.
- **Write path:** the row is inserted at once (fact, FTS, entities, aliases, relation words such as "son → beta बेटा"), so it's searchable immediately. Then one background LLM call (gpt-5.4-mini; Bedrock Haiku 5.5 with thinking off as the fallback) adds multi-script keywords and entity aliases. For free text it also adds atomic dated facts, relations and supersession. Facts are only ever added; a fact is never overwritten.

## Results (Maga-CM: 75 memories, 51 scored questions + 4 acks; LoCoMo-10: 5,882 turns, 1,536 questions)

| | recall | tokens | p50 / p95 ms |
|---|---|---|---|
| **Ours, budget 800 (Maga-CM)** | **0.951** | **312** | **3.8 / 8.4** |
| Vector top-5 / top-10 | 0.696 / 0.784 | 212 / 405 | 4.8 / 9.3 |
| Keyword top-5 / top-10 | 0.833 / 0.902 | 181 / 290 | 0.3 / 0.4 |
| Full context | 1.0 | 2,797 | n/a |
| **LoCoMo ours, fixed k=10** | **0.629** | 442 | 5.8 / 13.2 |
| LoCoMo vector k=10 / keyword k=10 | 0.578 / 0.558 | 429 / 401 | |

- **Ablation (Maga-CM recall at budget 800):** removing time costs 0.06, aliases 0.04, entity 0.02. Removing dense, BM25, graph or priors costs nothing on this set, though each one shifts tokens. Removing the adaptive cut raises recall to 0.98 but uses 2.5x the tokens (775).
- **Code-mixed:** the write-time aliases lift Devanagari questions from 0.83 to 1.00 and Hinglish from 0.75 to 0.85.
- **Speed tricks:** a prefetched/memoized pack takes 0.04 ms, a cold namespace (first touch after a restart) ~5 ms, and the latency stays far under the 50/80 ms target.
- **Embedder:** embeddinggemma-300m makes plain vector search much better (vector top-5 0.91 vs 0.70), but the full engine scores the same (0.951 for both) at ~6x the latency and ~10x the RAM. **The default stays e5-small int8**; fusion recovers what the smaller model misses.

## Honest caveats

- We wrote Maga-CM ourselves and it's small, and the fusion constants were tuned on it. LoCoMo is the held-out check, and there the gain is modest (+5 points of recall at k=10).
- The recency/importance priors cost ~2 points on LoCoMo; they're tuned for a live assistant.
- Answer accuracy (LLM judge) is in `results/qa_e5.json` once `bench.py qa` has run; see RESULTS.md.
