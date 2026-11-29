# Context engine research: what to build, what to steal, how to prove it

Researched and measured 2026-11-21. Every "measured" number below was run today on the dev laptop (i9-10980HK, 16 threads, 15 GB RAM, ONNX Runtime with 4 intra-op threads, calling Bedrock us-west-2 from India). Everything else is a vendor or paper claim and is labelled with its source.

## TL;DR (the decision)

1. **Don't ship any product below as the engine.** Build our own small engine and borrow ideas: Hindsight's 4-channel recall (semantic + BM25 + graph + temporal, RRF, token budget), Mem0's 2026 ADD-only extraction with multi-signal fusion, Graphiti's bi-temporal facts with no LLM on the read path, HippoRAG 2's personalized PageRank, LongMemEval's "key = value + extracted facts".
2. **Storage: stdlib `sqlite3` (FTS5) + `numpy` + `scipy`, with one SQLite file per namespace (tenant/user).** No graph DB and no vector DB. Each storage step measured under 3 ms ([table](#2-storage-building-blocks-embedded-local)). Kuzu was archived on 2025-10-10, so it's off the table for DECISIONS #11.
3. **Zero LLM calls and zero network calls on the read path.** From this machine Bedrock adds 470-900 ms per embed or rerank call, and Haiku 5.5 takes about 1.9 s to its first token. The LLM does its work on the write path, asynchronously.
4. **Embedder: `google/embeddinggemma-300m` (ONNX fp32), run locally**: 29 ms p50 per query and the best result on our code-mixed sanity set. Fast fallback: `intfloat/multilingual-e5-small` int8 at 2.6 ms.
5. **Steal for code-mixed speech: at write time, Haiku generates multilingual aliases** (Devanagari, Hinglish, Kannada script, romanized Kannada) and they're indexed with each fact. On the sanity set this raised BM25 MRR from 0.45 to 0.74 and embeddinggemma's hit@3 from 0.94 to 1.00.
6. **Read path budget: under 50 ms p50 end to end** (our estimate is about 32 ms, mostly the query embedding).

---

## 1. Products and frameworks

Legend: **Lib** = could technically be imported, but we won't ship it (hackathon rule); **Product** = hosted or whole system, so we benchmark against it and learn from it. "LLM@read" = does retrieval need an LLM call (each one costs about 2 s from here).

| System | What it is / core idea | Data model | Write path | Read path | Reported results (benchmark, source) | License, status (2026-11) | Steal |
|---|---|---|---|---|---|---|---|
| **Mem0** ([repo](https://github.com/mem0ai/mem0), [paper](https://arxiv.org/abs/2504.19413), [2026 eval doc](https://github.com/mem0ai/mem0/blob/main/docs/core-concepts/memory-evaluation.mdx)) | Lib + platform. Distils turns into atomic facts | Vector store (facts + timestamps, attributed_to), entity store (entity → memory ids), SQL history log | 2026 algorithm: **single-pass ADD-only** LLM extraction (never overwrite or delete), hash dedup, entity linking, async temporal pass (event/state/plan/preference type + time) | **Multi-signal**: semantic + BM25 (lemmatized) + entity boost + temporal-intent score, rank-fused, top-K. No LLM@read | Paper (2025, gpt-4o-mini): LoCoMo J **66.9** (Mem0), 68.4 (graph), search p50/p95 **148/200 ms**, 1.8k tokens. 2026 platform: LoCoMo **92.5**, LongMemEval **94.4**, BEAM-1M 64.1, at a **top-200 budget, about 7k tokens**; managed platform, "proprietary optimizations not in OSS" | Apache-2.0, very active (mem0ai 2.2.1, 2026-09) | ADD-only plus supersession; time metadata written at write time and scored at read time; fusing channels beats every single channel |
| **Zep / Graphiti** ([graphiti](https://github.com/getzep/graphiti), [paper](https://arxiv.org/html/2501.13956v1)) | Lib (Graphiti) + product (Zep). Temporal knowledge graph | Episodes (raw, non-lossy) → entities + fact-edges → communities. **Bi-temporal** edges (t_valid/t_invalid plus ingest time) | Per message: LLM entity extraction (current + last 4 messages), entity resolution (embedding + full-text candidates, then LLM judge), fact extraction, temporal extraction, **edge invalidation** on contradiction | Cosine + BM25 + BFS (n hops) → RRF / MMR / node-distance / cross-encoder rerank. **No LLM@read**. Output split into `<FACTS>` and `<ENTITIES>` blocks | LongMemEval_s (gpt-4o): **71.2%** vs full-context 60.2%; latency 2.58 s vs 28.9 s; **1.6k vs 115k tokens**. LoCoMo J 75.1 (Zep's own rerun) vs 66.0 (Mem0's run of Zep); search p95 632 ms ([Zep blog](https://www.getzep.com/blog/lies-damn-lies-statistics-is-mem0-really-sota-in-agent-memory/)) | Apache-2.0, active (graphiti-core 0.31.2, 2026-10). Backends Neo4j / FalkorDB / FalkorDBLite / Neptune | Bi-temporal validity; keep raw episodes as provenance; predefined (not LLM-written) Cypher/SQL; facts+entities output format |
| **Supermemory** ([repo](https://github.com/supermemoryai/supermemory), [LongMemEval report](https://supermemory.ai/research/longmembench)) | Product (MIT, self-hostable via `npx supermemory local`) | Atomic memories, each with its **source chunk attached**; document date + event date; relations updates/extends/derives (history kept) | Whole session ingested → semantic blocks → atomic memories, linked into knowledge chains | Hybrid search over memories, then **inject each hit's source chunk**; user **profile** (static + dynamic) via one call, "~50 ms" | LongMemEval-S: 81.6% (gpt-4o) / 84.6% (gpt-5) / 85.2% (gemini-3-pro) as cited by Hindsight; own report claims 97% Recall@20. README: 95% Recall@15 with about 720 tokens | MIT, very active | Two dates per memory (said-at vs happened-at); return the source chunk with the fact; profile block |
| **HydraDB** ([site](https://hydradb.com), [repo](https://github.com/hydra-db/hydradb)) | **Two things share the name.** (1) HydraDB by AGI Context, Inc.: a Rust graph DB on S3 object storage (SlateDB + GraphBLAS, OpenCypher over Bolt/HTTP), with a **hosted** memory API (`POST /query`, `POST /context/ingest`, per the [Hermes plugin](https://hermes-agent.nousresearch.com/docs/plugins/hydradb)). (2) PyPI `hydradb` 3.1.1 is an unrelated 2021 SQLite helper | Namespaced graph; append-only "git for context" temporal graph; vector/BM25 is a plugin on the hosted tier | Hosted "Minion-1" model extracts and consolidates; "Typhon-1" builds the ontology (vendor) | Cypher plus hybrid search on the hosted tier | Vendor-only: LongMemEval-S **90.79%**, BEAM-1M 82%; "sub-200 ms" is unverified | OSS core is **Elastic License 2.0** (not OSI), needs a Rust 1.9x toolchain + S3; no embedded or Python mode | Namespace-per-tenant isolation; versioned temporal graph. **Not usable for us** |
| **Letta (MemGPT)** ([repo](https://github.com/letta-ai/letta), [MemGPT paper](https://arxiv.org/abs/2310.08560), [filesystem blog](https://www.letta.com/blog/benchmarking-ai-agent-memory)) | Agent runtime where the **agent edits its own memory** with tools | Core memory blocks (always in context), archival (vector), recall (conversation search), files | The agent calls memory-edit tools; sleep-time agents consolidate | Agent-driven tool calls (**LLM@read, multi-step**) | LoCoMo **74.0%** with gpt-4o-mini using only file tools (grep/search/open); DMR 93.4% (per the Zep paper) | Apache-2.0, active (letta 0.34.12, 2026-10) | **Always-in-context core block** (the elder's profile and meds) means many turns need no retrieval at all |
| **Cognee** ([repo](https://github.com/topoteretes/cognee)) | Lib: "AI memory platform", remember/recall/improve/forget | Graph + vector + relational. Current default stack is SQLite + **LanceDB + LadybugDB (Kuzu fork)** (from its pyproject) | LLM extraction against a pydantic/ontology schema; GLiNER option | Routed graph/vector/hybrid recall | BEAM 100K 0.79, 10M 0.67 (self-reported, small samples); no latency | Apache-2.0, very active (1.6.10, 2026-11-18) | Shows the embedded triad works; schema-guided extraction per tenant |
| **LightRAG** ([repo](https://github.com/HKUDS/LightRAG), [paper](https://arxiv.org/abs/2410.05779)) | Doc-RAG lib: graph-indexed chunks | Entities + relations (with LLM descriptions) + chunks; KV/vector/graph stores (NanoVectorDB + NetworkX defaults) | LLM extraction per chunk, merge and summarize; incremental insert | LLM extracts **low-level (entity) and high-level (theme) keywords** → local/global/hybrid/mix. **LLM@read**; README says the reranker adds 1-2 s | Win-rates vs NaiveRAG/GraphRAG (LLM-judged); no latency numbers | MIT, active (1.5.7) | Dual-level split: entity-anchored vs theme queries. Skip the query-time LLM |
| **Microsoft GraphRAG** ([repo](https://github.com/microsoft/graphrag), [paper](https://arxiv.org/abs/2404.16130)) | Doc-RAG for global "sense-making" questions | Entities/relations → Leiden communities → hierarchical community reports | Very expensive LLM indexing (HippoRAG 2 measured about 277 min on MuSiQue vs 12 min for dense) | Global map-reduce over reports / local / DRIFT; **LLM@read** | Corpus-level QA win-rates, not memory benchmarks | MIT, active (3.3.0, 2026-10) | Nothing for a real-time chat memory; maybe "weekly summary" communities later |
| **HippoRAG 2** ([repo](https://github.com/OSU-NLP-Group/HippoRAG), [paper](https://arxiv.org/html/2502.14802v2)) | Lib (ICML'25): KG + personalized PageRank (PPR) as associative memory | Phrase nodes (OpenIE subject/object) + passage nodes; "contains" edges; **synonym edges at cosine > 0.8** | OpenIE triples per passage (Llama-3.3-70B), embedding synonym linking | Query → top-5 triples by embedding → LLM "recognition memory" filter → seeds (phrases + all passages weighted ×0.05) → **PPR, damping 0.5** → top passages | Avg F1 59.8 vs 57.0 (NV-Embed-v2); recall@5 78.2 vs 73.4; 1.2 s/query vs 0.3 s | MIT; pip `hipporag` stuck at 2.0.0a4 (2025-06) but the repo was pushed 2026-10 | **PPR from linked entities plus dense seeds** (we skip the LLM filter). Our scipy PPR runs in 0.3 ms |
| **A-Mem** ([repo](https://github.com/WujiangXu/A-mem), [paper](https://arxiv.org/abs/2502.12110)) | Lib (NeurIPS'25): Zettelkasten notes | Notes with content, keywords, tags, context description, embedding, links | LLM builds the note, links it to neighbours, and **evolves** old notes' attributes | Embedding top-k plus linked notes | LoCoMo J **48.4** in Mem0's rerun (p95 search 1.5 s) | MIT, maintained | LLM-written keywords and tags per memory (that's our alias idea) |
| **LangMem** ([repo](https://github.com/langchain-ai/langmem)) | LangGraph memory utilities (semantic/episodic/procedural, prompt optimization) | LangGraph BaseStore items | LLM memory manager extracts and updates | Store search plus agent tools | LoCoMo J **58.1**, search p50 **18 s** / p95 60 s (Mem0 paper) | MIT, 0.0.30 (2025-10), low velocity | Procedural memory (persona rules learned from feedback): later, not now |
| **MemoRAG** ([repo](https://github.com/qhjqhj00/MemoRAG), [paper](https://arxiv.org/abs/2409.05591)) | A long-context "memory model" (7B, KV compression) writes **clues** that guide retrieval | Compressed global KV memory + chunks | Prefill the corpus into the memory model | Memory model generates clues → retriever → generator | Doc-QA gains; needs a **16-24 GB GPU** | Apache-2.0; last changelog 2025-04, repo idle since 2025-09 | Nothing (GPU, stale) |
| **Hindsight** (newer; [repo](https://github.com/vectorize-io/hindsight), [paper](https://arxiv.org/html/2512.12818v1)) | Lib + product: retain / recall / reflect | Memory units (text, embedding, occurrence interval, mention time, type: world / experience / opinion / observation) + entity, temporal, semantic and causal links | LLM extracts 2-5 narrative facts per conversation: coreference, **absolute time ranges**, participant attribution, entity resolution (string + co-occurrence + time) | **TEMPR: semantic (pgvector) + BM25 + graph spreading activation + temporal filter → RRF (k=60) → cross-encoder (ms-marco-MiniLM, English) → greedy token-budget packing** | LongMemEval-S 83.6% (OSS-20B) → 91.4% (Gemini-3 reader); LoCoMo 83.2-89.6% | MIT, very active | **Closest blueprint to our design.** Swap their English cross-encoder for nothing (CPU cost) or for the reader LLM |
| **Mastra Observational Memory** (newer; [report](https://mastra.ai/research/observational-memory)) | No retrieval: background Observer/Reflector agents compress history into a **dated observation log** kept in context | Append-only observation log | Observer summarizes turns; Reflector occasionally condenses | Whole log in the prompt (about 30k tokens, prompt-cache friendly) | LongMemEval_s **94.87%** (gpt-5-mini), 84.23% (gpt-4o); vendor | TypeScript; repo license is mixed (GitHub reports NOASSERTION) | A small observation log is a good **profile/episodic block**; too many tokens per voice turn to be the whole answer |
| Others seen, not deep-dived | MemOS ([repo](https://github.com/MemTensor/MemOS), Apache-2.0), EverOS/EverMemOS ([repo](https://github.com/EverMind-AI/EverOS), LoCoMo 92.3 self-reported, via a [secondary roundup](https://mem0.ai/library/agent-memory/ai-memory-benchmarks-in-2026)), Memobase (LoCoMo 75.8 per Hindsight), memU | | | | All vendor-reported | | |

**Reading the numbers:** none of the published numbers are directly comparable. Readers differ (gpt-4o-mini, gpt-4o, gpt-5-mini, Gemini-3), as do judges and retrieval budgets (Mem0's 92.5 uses about 7k tokens; Zep's 71.2 uses about 1.6k). LoCoMo conversations are only about 22k tokens (we measured 22,091 for conv 0), so **full-context is a strong baseline there** (72.9 J in the Mem0 paper, above Mem0 itself). Our pitch should be accuracy per token and per millisecond, not "SOTA".

---

## 2. Storage building blocks (embedded, local)

| Option | Status (checked 2026-11-21) | Fit for us | Verdict |
|---|---|---|---|
| **SQLite + FTS5** (stdlib `sqlite3`, SQLite 3.45.1 here) | Built in; FTS5 compiled in (verified) | Tables for entities, facts, edges and mentions; BM25 via `bm25()`; recursive CTEs for 1-2 hop expansion; WAL for a concurrent async writer and reader. The `unicode61` tokenizer matches Devanagari and Kannada words (tested) | **Use (source of truth)** |
| **numpy brute-force cosine** | numpy 2.x | 0.04 ms for 2k×768, 1.7 ms for 20k×768 (measured). Exact, so there's no index to maintain | **Use (vector search)** |
| **scipy.sparse PPR** | scipy | 20 power iterations on 2.4k nodes / 10k edges: **0.31 ms**, vs 6.3 ms for `networkx.pagerank` (measured) | **Use (graph scoring)** |
| sqlite-vec ([repo](https://github.com/asg017/sqlite-vec)) | 0.1.9 stable (2026-03); 0.1.10-alpha.4 (2026-05-18), **no commits since May** | Works (`vec0` with a tenant partition key: 2.1 ms KNN on 2k, measured) but is slower than numpy at our scale and adds a native extension | Skip; revisit past about 1M vectors per namespace |
| LanceDB | 0.41.0 (2026-10-29), Apache-2.0, active | Good embedded columnar vector + FTS; Cognee's default | Overkill for under 100k vectors per user |
| Chroma (`PersistentClient`) | chromadb 1.5.9 (PyPI 2026-05), repo active | Heavier dependencies and its own embedding defaults | Skip |
| Qdrant local mode (`QdrantClient(path=...)`) | qdrant-client 1.20.0 (2026-10) | Python-side brute force, meant for dev | Skip |
| FAISS / usearch / hnswlib | faiss-cpu 1.16.0 (2026-11-10); usearch 2.26.6 (2026-10); hnswlib **last PyPI release 0.8.0, 2023-12** | ANN indexes we don't need below about 1M vectors | Upgrade path: faiss `IndexHNSWFlat` |
| tantivy-py / bm25s | tantivy 0.27.0, bm25s 0.3.16, both active | bm25s indexes are static (re-index on every add); tantivy is another store to keep in sync | Skip, FTS5 covers it |
| DuckDB | 2.0.1 (2026-11-20) | `fts` extension indexes don't auto-update on insert, and HNSW persistence (`vss`) is experimental | Skip for an incrementally written memory |
| **Kuzu** ([repo](https://github.com/kuzudb/kuzu)) | **Archived 2025-10-10**, final v0.11.3; [Apple acquired Kùzu](https://cs.uwaterloo.ca/news/waterloo-based-graph-database-start-up-kuzu-acquired-apple) | Dead upstream | **Do not use** |
| LadybugDB (Kuzu fork, [repo](https://github.com/LadybugDB/ladybug), `pip install ladybug`) | 0.22.3 (2026-11-06), MIT, very active; Cognee's default graph store | Real embedded Cypher. But Cognee's pyproject records churn: storage-format migrations, macOS-15-only wheels from 0.18, a `max_db_size` bug fixed in 0.21.2 | Only if we want Cypher for the pitch. Not needed for 1-2 hops |
| FalkorDBLite ([repo](https://github.com/FalkorDB/falkordblite)) | 0.11.0 (2026-10-19); launches an embedded Redis + FalkorDB module subprocess; FalkorDB core is **SSPL v1** | Graphiti supports it; 63 stars | Skip (subprocess, SSPL) |
| Neo4j | Driver 6.4.1; server is a JVM (Community is GPLv3) | Not embedded | Skip |

**Recommendation:** use `sqlite3` + FTS5 + `numpy` + `scipy`. The only installs are numpy and scipy; there are no servers and no native extensions. Each namespace is its own file `data/<tenant>/<subject>.db`, which keeps tenants isolated by construction: deleting the file revokes everything, and a LongMemEval question or LoCoMo conversation each map to one namespace. A hot namespace lives in RAM as a fact matrix, a CSR graph and an alias dict. Cold-loading one took **6 ms for 2k facts and 52 ms for 20k** (measured).

---

## 3. Local embedding and reranking for Hindi/Kannada code-mix

### Measured: tiny code-mixed sanity set
The set is 16 English canonical facts about "Amma" and 16 queries: 7 romanized Hindi, 3 Devanagari, 4 Kannada script, 1 romanized Kannada, 1 mixed. **n = 16, so treat this as a smoke test, not a benchmark.** Latency is a single query on CPU with 4 ORT threads.

| Model (ONNX file) | Size | Query p50 / p95 | hit@1 | hit@3 | MRR | + LLM aliases (dense) |
|---|---|---|---|---|---|---|
| **`google/embeddinggemma-300m`** (`onnx-community/embeddinggemma-300m-ONNX`, `onnx/model.onnx` fp32) | 1.2 GB | **28.8 / 32.7 ms** | 0.81 | 0.94 | 0.87 | hit@1 0.88, **hit@3 1.00**, MRR 0.94 |
| same, `model_quantized.onnx` (int8) | 309 MB | 106.7 / 116.8 ms (int8 is *slower* on this AVX2, no-VNNI CPU) | 0.81 | 0.88 | 0.87 | n/a |
| `BAAI/bge-m3` (`Xenova/bge-m3`, `model_quantized.onnx` int8, CLS pooling) | 570 MB | 19.9 / 24.9 ms | 0.69 | 0.81 | 0.76 | 0.81 / 0.88 / 0.87 |
| `intfloat/multilingual-e5-small` (`Xenova/...`, `model_quantized.onnx` int8) | 118 MB | **2.6 / 2.9 ms** | 0.62 | 0.69 | 0.70 | 0.62 / 0.75 / 0.73; **RRF with alias-BM25: 0.81 / 0.88 / 0.87** |
| same, fp32 | 470 MB | 5.5 / 6.3 ms | 0.62 | 0.69 | 0.69 | n/a |
| `minishlab/potion-multilingual-128M` (model2vec static) | 512 MB | 0.1 ms | 0.44 | 0.62 | 0.57 | n/a |
| BM25 (FTS-style) on facts only | n/a | under 1 ms | 0.31 | 0.44 | 0.45 | **0.62 / 0.81 / 0.74** with aliases |
| Reranker `BAAI/bge-reranker-v2-m3-int8` (fastembed) on fused top-10 | 570 MB | **824-970 ms per query** (10 pairs) | 1.00 | 1.00 | 1.00 | n/a |

Every model failed the romanized-Hindi "milkman" query ("doodh wala kab aata hai?"). Even without aliases, embeddinggemma was the only one to get "ghutne mein dard" (knee pain) at rank 1. **Aliases fix the hard cases cheaply.** One Haiku call per batch of facts asks for 6-12 keywords per fact in Devanagari, Hinglish, Kannada script and romanized Kannada. For 16 facts that took 13 s and 2.9k output tokens, which is acceptable because it runs on the async write path.

### Measured: Bedrock from this machine (us-west-2, boto3 with keep-alive, p50 of 7)
| Call | p50 |
|---|---|
| `amazon.titan-embed-text-v2:0`, 1 query | 902 ms |
| `cohere.embed-multilingual-v3`, 1 query | 626 ms |
| `us.cohere.embed-v4:0` (needs the `us.` profile; plain ID errors with "on-demand throughput isn't supported") | 622 ms |
| `cohere.rerank-v3-5:0`, 20 docs | 471 ms |
| `us.anthropic.claude-haiku-5-5`, time to first token, thinking **disabled** | 1,900 ms |
| TCP connect to bedrock-runtime.us-west-2 | 336 ms |

**Decision:** embed locally with embeddinggemma-300m fp32, using the same model for facts and queries. That means Bedrock embeddings can't be mixed in. Add a `FAST=1` mode on e5-small int8 for the latency chart. Keep cross-encoders off the hot path: the CPU reranker costs about 0.9 s and Cohere rerank about 0.47 s. In "accurate mode", which is a benchmark ablation only, the reader LLM sees about 10 candidates and does the reranking implicitly. embeddinggemma prompts: query `"task: search result | query: {q}"`, document `"title: none | text: {d}"`. Use the `sentence_embedding` output, which is already pooled and needs L2 normalization. License is the Gemma Terms of Use, fine for a hackathon. The ONNX session loads in 0.36 s.

**Gotchas:** Haiku 5.5 on Bedrock **thinks by default**. With `maxTokens=60` it returned only a `reasoningContent` block and no text, so pass `additionalModelRequestFields={"thinking":{"type":"disabled"}}` on every extraction and router call. Bedrock prompt caching works (`cachePoint` block; the 2nd call read 22,091 cached tokens), so the full-context LoCoMo baseline is cheap if the conversation goes first.

---

## 4. Recommended engine (about 4 hours of build)

Python 3.12. Packages: `numpy scipy onnxruntime tokenizers huggingface_hub rapidfuzz boto3 pydantic` (plus `matplotlib` for the charts). Models: `onnx-community/embeddinggemma-300m-ONNX` (`onnx/model.onnx` + `model.onnx_data` + `tokenizer.json`), with `Xenova/multilingual-e5-small` (`onnx/model_quantized.onnx`) as the fast mode. LLM: `us.anthropic.claude-haiku-5-5` with thinking disabled for extraction; Sonnet 5.5 as the judge.

API, matching the brief's tools:
```python
remember(ns: str, turns: list[Turn]) -> None            # returns immediately; extraction runs async
recall(ns: str, query: str, now: datetime, budget: int | None = None) -> Context  # .text, .items, .trace (per-stage ms, per-channel hits)
```
`ns = f"{tenant}/{subject}"`, for example `maga/kamala`. Tenant config is one dict per tenant: entity types, relation vocabulary, an extraction-prompt addendum, token budget (Maga 600), decay τ per fact kind, channel weights, and route prototypes. Every tenant shares one engine process and one embedder.

### Data model (one SQLite file per namespace)
```sql
turn(id INTEGER PK, session TEXT, role TEXT, text TEXT, ts REAL)                 -- raw episodes, non-lossy (Graphiti)
entity(id INTEGER PK, type TEXT, name TEXT, summary TEXT, emb BLOB, salience REAL, updated REAL)
alias(norm TEXT, entity INTEGER)                                                  -- 'priya','प्रिया','ಪ್ರಿಯಾ','pinky', normalized
fact(id INTEGER PK, text TEXT, keywords TEXT, kind TEXT,                          -- kind: person|relation|routine|medication|preference|event|episode|alert
     valid_from REAL, valid_to REAL, observed REAL,                               -- bi-temporal-lite (Graphiti / Supermemory)
     importance INT, superseded_by INTEGER, src_turns TEXT, emb BLOB)             -- src_turns = provenance (bench recall uses it)
fact_fts USING fts5(text, keywords, content='fact', content_rowid='id')           -- BM25 over fact + multilingual aliases
mention(entity INTEGER, fact INTEGER)                                             -- entity-fact bipartite graph
edge(src INTEGER, rel TEXT, dst INTEGER, fact INTEGER, w REAL)                    -- entity-entity (son_of, takes, likes, lives_in)
```
RAM cache per hot namespace: `E` (facts × 768 float32), `ent_E`, the CSR adjacency over entities and facts, a dict `alias → entity`, and the fact metadata arrays. An LRU holds about 50 namespaces, and a version counter invalidates the cache on write.

### Write path (async, off the response path)
1. **Append the raw turn** to `turn` synchronously (under 1 ms). The read path always includes the last 6 turns of the current session, so nothing is lost before extraction finishes.
2. **Extract** once per user turn, or batched per session for benchmarks. Make one Haiku call with forced tool-use JSON (pydantic schema). Input: the new turns, the session date, and the **top-10 existing facts plus linked entities** retrieved by `recall()` itself (Mem0's "context lookup", for dedup and coreference). Output: `entities[{name,type,aliases[]}]`, `facts[{text (English, self-contained, absolute dates), kind, entities[], valid_from, valid_to, importance 1-5, keywords (hi-Deva, hi-Latn, kn-Knda, kn-Latn), supersedes_fact_id?}]`, `relations[{src,rel,dst}]`.
3. **Resolve entities without an LLM:** normalized alias exact match, else `rapidfuzz.fuzz.WRatio ≥ 90` within the same type, else embedding cosine ≥ 0.85 within the same type, else a new entity. Merge the aliases.
4. **Supersede, never delete** (Mem0 ADD-only plus Graphiti invalidation): if `supersedes`, set `old.valid_to = new.valid_from` and `old.superseded_by = new.id`. The old fact stays searchable for "what did I use to take?" but is down-weighted.
5. **Embed** `text + " | " + keywords` (dense with aliases measured best), then insert the fact, FTS row, mentions and edges in one transaction. Append to the RAM matrix.
6. **At session end:** write one `episode` fact (summary, mood, anything for the family) and regenerate the **profile block** deterministically: top-importance `person`, `medication` and `routine` facts packed to 150 tokens. No LLM call (Letta core memory / Supermemory profile).

### Read path (sync; budget under 50 ms p50, under 80 ms p95)
| # | Step | Algorithm | Budget | Measured |
|---|---|---|---|---|
| 0 | Prefetch | On wake word: open the namespace and pre-compute the "today" context (routines due, upcoming events). Re-run recall on each stable STT partial and keep the last result, so the context is ready at end of speech | n/a | cold load 6 ms (2k facts) |
| 1 | Normalize | NFC; lowercase; **romanization folding** applied to both index and query (`w→v`, `aa→a`, `ee→i`, `oo→u`, collapse doubled consonants, `ph→f`) so "dawai/davaai/davai" collide (`# ponytail: heuristic folding, swap for a transliterator if recall suffers`); regex lexicon for time words (`kal, aaj, parso, pichle hafte, subah, raat, ನಿನ್ನೆ, ಇವತ್ತು, ನಾಳೆ, कल, आज`) | 0.5 ms | n/a |
| 2 | Embed query | embeddinggemma-300m fp32 (or e5-small int8 in fast mode) | 35 ms | **28.8 p50 / 32.7 p95** (fast: 2.6 / 2.9) |
| 3 | Route | Rules plus cosine against about 10 prototype utterances per class, reusing the query embedding: `none` (acks, "haan", greetings, pure device commands such as "volume badhao") returns only the profile block; `lookup` runs the full path; `temporal` sets a flag. Log the decision, since skip-precision is a chart | 0.2 ms | n/a |
| 4a | Dense | `E @ q`, `argpartition` top-50, skipping superseded facts unless the query is temporal | 1 ms | 0.04 ms (2k), 1.7 ms (20k) |
| 4b | BM25 | FTS5 `MATCH` over the normalized query terms (OR), `bm25(fact_fts, 1.0, 0.6)` top-50 | 1 ms | 0.18 ms |
| 4c | Entity link | Look up 1-3-gram query spans in the alias dict, then `rapidfuzz.process.extract` for spans of 4 characters or more (score ≥ 88), then top-3 entities by `ent_E @ q` above 0.5 → seed entities | 2 ms | n/a |
| 4d | Graph | **PPR** (HippoRAG 2) on the entity+fact graph: reset vector = linked entities (weight 1) plus dense top-5 facts (weight 0.05), damping 0.5, 20 iterations, then the top-50 facts. Ablation: plain 1-2 hop CTE with 0.5 decay per hop | 2 ms | **0.31 ms** PPR / 0.10 ms 2-hop CTE |
| 4e | Time | If temporal, keep facts whose `[valid_from, valid_to]` overlaps the parsed range (LongMemEval's time-aware expansion: +6.8 to +11.3% recall); always add the last 6 session turns | 0.5 ms | n/a |
| 5 | Fuse | **Weighted RRF** (k=60) across 4a-4d, times priors: `exp(-Δt/τ_kind)` recency (τ: events 14 days, episodes 30 days, routines/people/medication none), `(1+0.1·importance)`, ×0.3 if superseded | 0.5 ms | n/a |
| 6 | Diversify | MMR (λ=0.7) over the top-30 with fact embeddings, so five near-duplicate "takes Metformin" facts don't eat the budget | 0.5 ms | n/a |
| 7 | Pack | Greedy by score per token into the tenant budget, with section caps: profile 150 / entities (name + one-line summary of each linked entity) 100 / facts (dated, time-sorted) / last episode 80. **Adaptive k:** stop when a candidate's score falls below 0.3× the top score, so a confident query sends 3 facts, not 15 ("the right amount"). Token estimate is `len(text)/4` | 0.5 ms | n/a |
| | **Total** | | **under 50 ms** | about 32 ms estimated (about 6 ms in fast mode) |

Output, injected into the system prompt:
```
<memory as_of="2026-11-21 Sat 08:10" ns="maga/kamala">
<profile>Kamala (Amma), 74, Bengaluru. Son Rahul (Seattle, calls Sundays). Meds: Amlodipine 5mg morning, Metformin 500mg night.</profile>
<entities>Priya: granddaughter, class 6, Bangalore. Dr. Ramesh: cardiologist, Jayadeva.</entities>
<facts>
- [2026-11-02] Next cardiology appointment with Dr. Ramesh is on 3 December.
- [2026-11-19] Amma got a fake "SBI account blocked" SMS; did not click.
</facts>
</memory>
```

**Build order (about 4 h):**
1. Hour 1: schema, embedder, `recall` with dense + FTS + RRF + packing, and a latency harness with a per-stage trace.
2. Hour 2: Haiku extraction tool-schema, entity resolution, aliases, supersession; LoCoMo ingest.
3. Hour 3: entity linking + PPR + time + routing + MMR, each behind a flag for ablations.
4. Hour 4: the benchmark runs and charts, and the Maga demo namespace (seeded through `remember()` from about 30 scripted code-mixed conversations).

---

## 5. Benchmark plan (runnable in hours)

### Datasets
| Set | Get it | Use |
|---|---|---|
| **LoCoMo-10** | `curl -LO https://raw.githubusercontent.com/snap-research/locomo/main/data/locomo10.json` (2.8 MB, **CC BY-NC 4.0**). Verified: 10 conversations, 1,986 QAs; categories **1 multi-hop 282, 2 temporal 321, 3 open-domain 96, 4 single-hop 841, 5 adversarial 446** (mapping per [Mem0's benchmark code](https://github.com/mem0ai/memory-benchmarks/blob/main/benchmarks/locomo/prompts.py)); score on 1-4 = **1,540 Qs**, as Mem0 and Zep do. Each QA has `evidence` dia_ids (e.g. `D1:3`) | Retrieval recall on all 1,540 (local and cheap); QA accuracy on a stratified 300-Q subset (all 1,540 if time allows) |
| **LongMemEval_S (cleaned)** | `https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned/resolve/main/longmemeval_s_cleaned.json` (277 MB; `_oracle` is 15 MB). Fields: `question_type`, `question_date`, `haystack_sessions`, `haystack_dates`, `answer_session_ids`, turn-level `has_answer`; abstention ids end in `_abs`. Judge script: `src/evaluation/evaluate_qa.py` ([repo](https://github.com/xiaowu0162/LongMemEval)) | **60-Q stratified subset** (10 per type: single-session-user/assistant/preference, multi-session, temporal, knowledge-update). Index **rounds** with `key = round + extracted facts` (the paper: +9.4% recall); each question is its own namespace. About 30k rounds to embed, roughly 16 min at the measured ~31 docs/s for embeddinggemma (e5-small is much faster) |
| **Maga-CM (ours)** | Write about 60 code-mixed questions (romanized Hindi, Devanagari, Kannada script, romanized Kannada) over the demo elder's namespace, each labelled with its gold fact ids; include 20 "no retrieval needed" utterances | Retrieval recall by script, skip-retrieval precision, and the demo story |

### Systems compared (same embedder and reader for all)
- **B0, naive vector top-k:** dense over raw turns (LoCoMo) or rounds (LongMemEval), k=5 and k=10. This is the brief's required baseline.
- **B1, BM25 top-k** over raw turns.
- **B2, full context:** whole conversation plus the question (LoCoMo only, about 22k tokens; use prompt caching).
- **Ours** at budgets of 300 / 600 / 1,200 / 2,400 tokens. Ablations: −graph (PPR off), −BM25, −aliases, −recency/time, −MMR, PPR vs 2-hop, e5-small vs embeddinggemma, +reranker (accurate mode).

### Metrics
- **Retrieval:** evidence **recall@k** (fraction of gold dia_ids / `answer_session_ids` covered by the union of `src_turns` of the top-k items), **hit@k**, **precision@k** (share of returned items whose source contains evidence), MRR, all by category.
- **Answer accuracy:** LLM-judge **J** (binary CORRECT/WRONG, the same wording as the [Mem0 LoCoMo judge prompts](https://github.com/mem0ai/memory-benchmarks/blob/main/benchmarks/locomo/prompts.py) and LongMemEval's `evaluate_qa.py` prompts, rewritten in our own harness). Reader: Haiku 5.5 with thinking off. Judge: Sonnet 5.5. Average 3 judge runs.
- **Tokens:** context tokens per query (mean and p95).
- **Latency:** `recall()` p50/p95/p99 over at least 1,000 queries, broken down by stage, for a warm namespace, a cold namespace, and with STT-partial prefetch. Add an end-to-end turn latency for B2 vs ours (full context costs reader prefill).
- **Routing:** precision and recall of `none` (how often we skip wrongly).

### Reference numbers to plot beside ours (labelled "published, different reader/judge")
| | LoCoMo J (cats 1-4) | LongMemEval_S |
|---|---|---|
| Full context | 72.9 (gpt-4o-mini, [Mem0 paper](https://arxiv.org/html/2504.19413v1)) | 60.2 gpt-4o / 55.4 gpt-4o-mini ([Zep paper](https://arxiv.org/html/2501.13956v1)); 60.6 gpt-4o ([LongMemEval paper](https://arxiv.org/html/2410.10813v2)); oracle 87.0 |
| Best naive RAG | 61.0 (k=2, 256-token chunks; Mem0 paper) | n/a |
| Mem0 / Mem0g (2025) | 66.9 / 68.4, 1.8k / 3.6k tokens, search p95 0.20 / 0.66 s | n/a |
| Mem0 platform (2026) | 92.5 at about 7k tokens ([doc](https://github.com/mem0ai/mem0/blob/main/docs/core-concepts/memory-evaluation.mdx)) | 94.4 |
| Zep | 66.0 (Mem0's run) / 75.1 (Zep's run) | 71.2 (gpt-4o), 1.6k tokens |
| Others | LangMem 58.1, A-Mem 48.4, OpenAI 52.9, Letta-filesystem 74.0, Hindsight 83.2-89.6 | Supermemory 81.6-85.2, Hindsight 83.6-91.4, Mastra OM 94.87 |

### Charts (in order of punch)
1. **Accuracy vs context tokens (log x):** full context, B0 at k=1..20, ours at 4 budgets. Our claim is the Pareto frontier.
2. **Recall@k curves** (k=1..20) on LoCoMo: ours vs B0 vs B1, plus per-category bars (single-hop, multi-hop, temporal, open-domain).
3. **Latency waterfall:** stacked p50 by stage with p95 whiskers. Beside it, a log-scale bar of local recall (about 32 ms) vs one Bedrock embed (626-902 ms) vs a Bedrock rerank (471 ms) vs Haiku first token (1.9 s).
4. **Latency vs namespace size** (1k / 10k / 100k synthetic facts): flat-ish, because brute force stays under 10 ms.
5. **Ablation bars** (Δ recall@5 and Δ J for −graph, −BM25, −aliases, −time, +reranker).
6. **Maga-CM hit@3 by script** (Latin-Hindi / Devanagari / Kannada / Latin-Kannada), with and without aliases. This is the "India" chart.

---

## 6. Open risks

- **Extraction quality on noisy code-mixed STT text.** Misheard names become wrong entities. Mitigations: raw turns are a retrieval channel, alias folding, and the last 6 turns always included. Watch LoCoMo multi-hop, because our facts are English-canonicalized.
- **Write lag.** Haiku calls take 2-13 s from here, and the alias generation is output-heavy (2.9k tokens for 16 facts). Batch per session and cap at 6 aliases per fact. Deploying the server in us-west-2 cuts the RTT (connect alone is 336 ms from here).
- **Graph may not help on small personal graphs.** HippoRAG 2's gains are on multi-hop corpora. If the −graph ablation shows no gain, ship the 2-hop CTE and say so honestly.
- **Comparability.** Our reader and judge (Haiku/Sonnet 5.5) differ from the published runs (gpt-4o-mini/gpt-4o). LoCoMo has known label problems (wrong-speaker and ambiguous questions, per [Zep's critique](https://www.getzep.com/blog/lies-damn-lies-statistics-is-mem0-really-sota-in-agent-memory/)) and fits in context, so full context may beat us on accuracy. Frame the result as accuracy per token and latency, and always re-run full context ourselves.
- **Licenses.** LoCoMo is CC BY-NC (fine for a non-commercial demo); embeddinggemma is under the Gemma Terms. The hackathon rule means no Mem0/Graphiti/Hindsight code in `server/`, only ideas. The judge prompts are re-typed in our own harness and cited.
- **The 16-query sanity set is tiny.** Build Maga-CM before claiming anything about Hindi/Kannada.
- **Multi-tenant scope.** Per-file namespaces give isolation, but cross-tenant sharing (two personas reading the same elder's graph) isn't designed. Leave it out (YAGNI) unless the demo needs it.
- **Memory size:** about 1.2 GB for the embedder plus about 3 KB per fact in RAM. That's fine on the laptop and on a Fargate task with at least 2 GB, but not on Lambda's default memory.
