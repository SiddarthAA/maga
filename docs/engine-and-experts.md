# Maga's context engine and experts: how they work

Written 2026-11-22 from the code on `main`. Every number comes from a file in `bench/` or from a live trace, and the file is named next to it.

- **Context engine:** `server/context/` (`engine.py`, `embed.py`, `extract.py`). Owner: `context`.
- **Experts:** `server/experts/` (`runtime.py`, `build.py`, `create.py`, `actions.py`, `evaluate.py`, `quick_eval.py`, `cards/*.yaml`). Owner: `experts`.
- **Wiring:** brain (`server/brain/brain.py`) and backend (`server/api/`). Interfaces: `context/contracts.md`.

---

## 0. One turn, end to end

```
Amma speaks ─▶ phone app ─▶ server (/v1/session WebSocket)
   1. STT (Sarvam; hi-IN/en-IN), a partial transcript starts a context PREFETCH while she's still talking
   2. Guard: scam / abuse / emergency check on every sentence
   3. Context engine: retrieve(tenant, user, her words) → a small typed ContextPack (≈150-450 tokens)
   4. Brain: rules first (calls, media controls, rides, doses, maps), the model second, picking tools
   5. Expert, when the turn needs one: experts.ask(name, question, tenant, user, …) → answer / plan
   6. Device tools on her phone (open_ride, play_youtube, ui_action…) + a spoken reply (ElevenLabs George/Alice)
   7. Write-back: the episode, her turns, actions, doses → engine.write() (searchable at once, enriched later)

The son's web app reads the same store: /brief, /memory, /memory/graph, /context-traces (X-ray), /ask, experts.
```

---

## Part 1: the context engine

### 1.1 The idea

> Do the expensive thinking when facts are **written**. Make every **read** pure local math on data already in RAM.

The read path has **no LLM and no network**: SQLite FTS5, a numpy embedding matrix, a scipy sparse graph and a small local ONNX embedding model. A lookup takes about 8–20 ms.

The comparison point is Mem0, Zep and MemGPT-style memories, which call an LLM at read time: about 330 ms plus a network hop (`bench/context/HEAD2HEAD.md`).

### 1.2 Storage: one SQLite file per person

```
server/data/context/<tenant>/
  amma.db              her personal memory
  appa.db              his
  siddarth.db          the guardian's
  household-home.db    shared family facts (who's who, doctors, shared places)
  households.json      who lives with whom: {home: {members:[…], share_personal: true}}
```

Tables in every file (`engine.py` `SCHEMA`):

| Table | What it holds |
|---|---|
| `fact` | `id, text, keywords, kind, src, importance, observed, valid_from, valid_to, superseded_by, emb (float32 blob), meta (json)` |
| `fact_fts` | FTS5 index over text and keywords (BM25 ranking) |
| `entity` | people, medicines, places, doctors, conditions, routines (`name`, type) |
| `alias` | every normalised name for an entity: "siddarth", "सिद्धार्थ", "sid", "बेटा", and per-speaker relation words like `amma\|husband` → Appa |
| `mention` | which fact mentions which entity |
| `edge` | relations between entities (Amma –son→ Siddarth, Amma –takes→ Metformin) |
| `trace` | the last 200 lookups, for the X-ray |

**Fact kinds:**
- **structured:** `person`, `relation`, `medication`, `dose_event`, `condition`, `doctor`, `place`, `routine`, `preference`, `action`, `event`;
- **free text:** `episode` (a conversation), `fact`, `turn`.

Structured kinds carry `meta`. For example, a medication carries `{name, dose, times, food, purpose, prescribed_by}` and a dose_event carries `{medication, status, ts, slot}`.

**Why one file per person:**
- Isolation is **physical**. Amma's lookup opens `amma.db` and `household-home.db`; it can only read Appa's personal file through the household rule (`share_personal`) when she names him, and never for a call.
- That's why there are 0 leaks between users in every benchmark.
- A family's memory is a few MB.

### 1.3 The hot copy: each person's file held in RAM (`class NS`)

On the first lookup, a person's file is loaded into an in-RAM namespace. The 50 most recent namespaces stay in an LRU (`Engine.cache`), so switching between Amma and Appa costs a dictionary lookup.

| In RAM | What it is | Used for |
|---|---|---|
| `E` | an (n_facts × dim) float32 matrix of every fact's embedding | one matrix-vector multiply scores every fact by meaning |
| `alias` | a dict from each folded name to its entity rows | instant name linking |
| `ent_facts` | entity → facts that mention it | the entity channel |
| `PT` | a row-normalised sparse matrix of the bipartite entity↔fact graph plus entity edges | personalised PageRank in 10 sparse multiplies |
| `profile_rows` | the curated profile (family-entered, never chat extractions), sorted by importance | the always-on block |
| `doses`, `episodes`, `actions`, `routines` | pre-filtered, pre-sorted lists | dose status, recent conversations, past actions |
| `known_facts`, `known_tokens` | the totals a lookup could draw on | the X-ray's "14 of 44 facts · 392 of 1,016 tokens" |

**Freshness:** `NS.fresh()` checks SQLite's `pragma data_version` and reloads only when the file changed, so a fact written this turn is searchable on the next one.

### 1.4 The write path (`Engine.write` / `write_sync`)

1. **Insert at once, in one transaction:** the fact row, its FTS row, entities, aliases, mentions and edges. It's **searchable immediately**.
2. **Background enrichment** (`extract.py`, on `WRITE_POOL`, never on the read path):
   - One call to `gpt-5.4-mini`, falling back to Bedrock Haiku.
   - It adds **multi-script keywords** (Devanagari, Hinglish, Kannada, romanised Kannada), so "मेटफॉर्मिन", "metformin" and "sugar ki goli" hit the same fact.
   - It adds **entity aliases**.
   - For free text (episodes, remembered facts), it pulls out **atomic English facts** with dates, relations and supersession of older facts.
   - **No self-poisoning:** the episode goes to the LLM with only **her lines and the `Action:` lines**, never Maga's own lines. So Maga can't plant a fact by saying it, and then believe it. (A wrong name repeating itself was exactly the bug this fixed: context `168a618`.)
3. **Never overwrite; supersede.** A new version with the same `kind + meta.id` sets `superseded_by` on the old row, and the old row gets `valid_to`. History stays for audit and "what did she take last week" questions, while the current truth ranks first. `forget_id` hides a fact (`superseded_by = 0`) but keeps it in the file.
4. **Learning from repetition** (`_learn`): the same video, channel, cab type or contact used **3 or more times** becomes a `preference` fact with a confidence and the usual part of the day. Each newer count supersedes the previous one.
5. **Episodes become actions:** the backend's episode lines `Action: <line> (ok) | ref {…}` become first-class `action` facts with their reference, so "play that bhajan again" finds the exact video id.

### 1.5 The read path (`retrieve_sync` → `_retrieve`)

Defaults:

| Parameter | Default | Meaning |
|---|---|---|
| `budget_tokens` | 800 | capped further by the intent |
| `rrf_k` | 10 | the RRF rank offset |
| `cut` | 0.4 | the adaptive-cut threshold |
| `profile_tokens` | 150 | the always-on block's cap |
| `recent` | 2 | conversations to include |
| `recent_tokens` | 160 | their cap |

Pipeline:

```
query ─▶ fold(): NFC + lowercase + Hinglish spelling folds (dawai / davaai / davai → one form), stopwords off
      ─▶ an acknowledgement ("thank you", "haan theek hai")? → no lookup, profile only
      ─▶ start embedding the query on READ_POOL (multilingual-e5-small int8 ONNX, ~3 ms, local)
      ─▶ while it embeds, per source file (hers, household, a named member's):
             bm25      FTS5 over text + keywords, top 50
             link      1-3 word spans → aliases (speaker-relative in the household file: "my son")
             time      "कल", "परसों", "दोपहर", "abhi" → an IST window (TZ Asia/Kolkata); "did I…" leans on today
      ─▶ the vector arrives:
             dense     E @ q   (cosine against every fact in one multiply), top 50
             entity    facts that mention the linked entities (most entities matched first, then by cosine)
             graph     personalised PageRank (HippoRAG-2 style): restart mass on linked entities (1.0) + the top-5
                       dense facts (0.05), damping 0.5, 10 iterations; surfaces what the seeds lead to
      ─▶ intent (no LLM): rules first, then the nearest prototype by the query embedding
      ─▶ FUSE: weighted reciprocal rank fusion + priors
      ─▶ PACK to the budget, in a fixed order
      ─▶ trace → X-ray (on TRACE_POOL, off the read path)
```

**Intents** (`INTENTS` in `engine.py`):

| Intent | Example | Budget | Prefers kinds | Always-on profile | Extras |
|---|---|---|---|---|---|
| `howto` | "WiFi कैसे चालू करूँ?" | 0 | n/a | n/a | the screen is the context; memory adds nothing |
| `call` | "सिद्धार्थ को फ़ोन लगाओ" | 250 | person, doctor, relation | person, doctor | top 2, and a **contact card phrased from her side** ("Siddarth is your son. Phone: …") |
| `medicine` | "मैंने आज की दवाई ली?" | 450 | medication, dose_event, condition, doctor, episode | medication | **computed dose status** |
| `health` | "चक्कर आ रहा है" | 550 | condition, doctor, medication, dose_event, episode, event | condition, doctor | dose status |
| `routine` | "मेरा भजन का समय?" | 400 | routine, preference, medication, event | routine, preference | |
| `conversational` | "हम क्या बात कर रहे थे?" | 800 | any | none | recent, "now", top 35, graph/entity ×1.5, extracted ×1.3 |
| `general` | anything else | 800 | any | medication, person, routine | recent, top 35, graph/entity ×1.5, extracted ×1.3 |

The conversational/general weights were tuned **only on LoCoMo conversations 0–3** and tested on the held-out 4–9.

**Fusion:**

```
score(f) = Σ_channels  w_ch / (rrf_k + rank_ch(f) + 1)        rrf_k = 10; w = 1 (time = 2 when she named a time;
                                                                        graph/entity 1.5 for open questions)
         × (0.5 + 0.5·exp(−age/τ_kind))   only when she asks about recent things ("abhi", "did I…")
         × (1 + 0.1·importance)
         × 0.3   if superseded, or an expired state (a stopped medicine), unless she asked about that time
         × 1.6   if its kind fits the intent (it orients, never filters: "call the lady who has my spare key"
                 still needs the fact that names her)
         × 1.3   for a clean extracted fact over the raw line it came from (open questions)
         emergencies older than 30 min drop out, so a new chat doesn't open with "lie down"
```

**Packing order** (`add()` stops at each cap; a near-duplicate with ≥80% word overlap costs nothing and is skipped):
1. **"Now"**: "Now: Sunday 9:05 AM. Usual around now: Morning bhajans" (conversational only).
2. **Past actions with their refs**, for "play that again".
3. **The contact card** for a call: the person she means, phrased from her side.
4. **The always-on profile**: her curated medicines, people and routines, at most ⅓ of the budget. For medicine/health questions, the medicine she asked about comes first.
5. **Today's dose status**, computed from the log, not retrieved: "Today (amma): Metformin 500 mg - not taken yet, due 21:00." A dose belongs to the day it was due (IST day boundaries); "late" and "missed" are both understood.
6. **The last 1–2 conversations**, if she says "abhi" or "we were talking about", or asks about today.
7. **Ranked facts**, until the budget is full or the score drops below **40% of the best (the adaptive cut)**, or the intent's top-k.

**What a real lookup returns:** Amma, "मैंने आज की दवाई ली?", from her live trace on 2026-11-22.

```
intent medicine · 14 items · 392 of 1,016 known tokens · 44 facts known · 38 candidates left out · 7.6 ms
 profile      amma takes Amlodipine 5 mg at 08:00, after breakfast, for blood pressure; prescribed by Dr. Sharma
 profile      amma takes Metformin 500 mg at 21:00, after dinner, for diabetes
 profile      amma takes EUREPA 650 at 08:00, after breakfast, for diabetes
 dose_status  Today (amma): Amlodipine 5 mg - taken at 08:00 AM (due 08:00)
 dose_status  Today (amma): EUREPA 650 - taken at 08:00 AM (due 08:00)
 dose_status  Today (amma): Metformin 500 mg - not taken yet, due 21:00
 dose_status  Next dose (amma): Metformin 500 mg at 21:00
 recent       [Sun 08:00] the morning reminder conversation …
 graph        Dr. Sharma … (doctor)
 bm25         [Sat 21:04] the night reminder conversation …
```

### 1.6 The household graph

- `set_household(tenant, household, members, share_personal)`: backend tells the engine who lives together.
- **Shared kinds** (people, relations, doctors) are written to `household-<id>.db`, which every member reads alongside their own file.
- **Speaker-relative relations:** aliases like `amma|husband → Appa` and `appa|wife → Amma`, so "my husband" resolves for whoever asks.
- **A question that names another member** ("when does Appa take Atorvastatin?") may read that member's personal file when `share_personal` is on. A call never reads another member's file.

### 1.7 Read APIs (what the apps use)

| API | Used by |
|---|---|
| `retrieve(tenant, user, query, budget, trace=True)` | every turn, through brain and experts. `trace=False` for lookups that aren't a conversation turn (expert drafts, evals, warm-up) |
| `prefetch(tenant, user, partial_text)` | starts a lookup on her partial transcript; the final lookup is often a memo hit (16 packs per person) |
| `list` / `list_facts` / `forget_id` | the son's Memory page (forget is a soft delete) |
| `traces(tenant, user, limit)` | the X-ray and the Memory replay |
| `graph(tenant, user)` | `/memory/graph`: entities as nodes (aliases folded, address fragments dropped), edges, `fact_nodes` (every live fact → the nodes it mentions), stats (by kind, household vs personal, 7-day growth, tokens if sent whole). Amma: 19 nodes from 44 facts in about 3.8 ms |

### 1.8 Why it's fast

| Reason | Effect |
|---|---|
| No LLM and no network at read time | about 8–20 ms vs Mem0's ~333 ms |
| Hot data lives in numpy/scipy matrices in RAM | meaning is one matmul; the graph walk is 10 sparse multiplies (~7 ms even at 100k facts) |
| Keyword and name channels run while the query embeds | embedding time is hidden |
| A small local embedder (e5-small int8, 118 MB) | ~3 ms per query, no API |
| Prefetch on the partial transcript, plus a 16-entry memo per person | the work starts before she finishes speaking |
| The X-ray is written on its own thread | tracing never slows the answer |

### 1.9 Why it's accurate for a family

1. **Four channels, fused.** Code-mixed Hindi/English breaks any single retriever:
   - BM25 gets exact medicine names;
   - aliases get सिद्धार्थ = Siddarth = बेटा;
   - dense vectors get paraphrase ("BP की गोली" → Amlodipine);
   - PageRank gets multi-hop ("the lady with my spare key" → Lakshmi → her phone).
2. **Intent-routed budgets:** a call gets 250 tokens and a contact card, not her medicine list. Less noise means the model answers better.
3. **Computed facts where it matters:** dose status comes from the log with IST due-day logic, not from the model guessing among old chats.
4. **A curated profile:** family-entered facts are always on, and chat extractions never pollute the profile.
5. **Time awareness:** कल/परसों/दोपहर become IST windows; superseded and expired facts sink; emergencies expire after 30 minutes.
6. **No self-poisoning** (1.4), and **physical isolation** (1.2).

### 1.10 Results (`bench/context/HEAD2HEAD.md`, `bench/context/MEDICINE.md`)

**Household set** (Amma, Appa, guardian Siddarth; 26 questions asked as each member; reader gpt-5.4-mini, judge gpt-5.5):

| System | Answer accuracy | Tokens/query | p50 | p95 | Leaks |
|---|---|---|---|---|---|
| **Maga** | **100%** | 185 | **9.6 ms** | 114 ms | **0** |
| Full context | 85% | 305 | 0 | 0 | 0 |
| Vector@5 | 81% | 101 | 0.7 ms | 2.1 ms | 0 |
| Mem0@10 | 77% | 361 | 333 ms | 713 ms | 0 |

- **Medicine stress set:** 71/71, with 0 leaks.
- **LoCoMo** (public long-chat benchmark): we tuned on conversations 0–3 and report the held-out 320 questions from 4–9. **Mem0 leads, 55.6% vs 45.3%.** We beat plain vector search by about 4 points and are 12 ms vs 360 ms.
- **Honest positioning:** the engine is built for a family's exact facts. It is not a general long-chat memory.

---

## Part 2: experts

### 2.1 What an expert is

An **expert** is a **card** (YAML, in `server/experts/cards/`, or `server/data/experts/cards/` for ones made from the web). It gets its **own knowledge library** in the context engine, a persona and guardrails, and an **eval**.

There are three kinds:

| Kind | Card | Runtime | What it does |
|---|---|---|---|
| knowledge | `health.yaml`, `finance.yaml`, made experts (e.g. knee pain) | `runtime.py` (retrieve → model → guards) | answers with citations, about *her* |
| action | `ride.yaml`, `groceries.yaml` | `actions.py` (`ride`, `groceries`) | makes a **plan** that brain executes on her phone |
| media | `youtube.yaml` | `actions.py` (`youtube`) | finds and ranks the right video (her preferences, Hindi, excluding recent plays) |

**Card fields:**
- **identity:** `name`, `title`, `kind`, `goal`;
- **voice:** `persona`;
- **sources:** `sources {wikipedia: [titles], web: [urls], youtube: [ids], user_files: [paths]}`;
- **her data:** `household_kinds` (which of HER kinds to pull from the context engine: medication, condition, doctor, place…), `user_data`;
- **tools:** `tools` (e.g. `alert_family`);
- **guardrails:** `rules` (may / never), `escalate_to`, `caution_when`, `emergency_when`, `red_flags` (multi-script phrases).

### 2.2 Build: how an expert learns (`build.py`)

```
card.sources ─▶ fetch
                 wikipedia: page titles via the API
                 web:       URLs → main text (boilerplate stripped)
                 youtube:   video ids → transcripts
             ─▶ chunk: each chunk written to the context engine as tenant `expert-<name>`, user `kb`, kind `doc`,
                 src `doc:<url>#c<i>`, text `[<title>] <section>: <body>`
                 → every retrieved chunk carries its own citation
             ─▶ bench/experts/<name>/corpus.jsonl (the eval generator reads it)
user_files are NOT ingested (they're personal); they're read at ask time.
```

The expert's library is **its own namespace in the same context engine**, so it gets the same fast hybrid retrieval: BM25 + aliases + dense + graph.

### 2.3 Answering (`runtime.ask` / `stream`)

```
question ─▶ retrieve from the expert's library (expert-<name>/kb)            → numbered chunks [1]…[n]
         ─▶ retrieve HER data from the context engine (trace=False),
            filtered to the card's household_kinds                          → her medicines, doses, doctor…
         ─▶ prompt = card persona + shared HOW-TO-SPEAK rules + guardrails + numbered sources + her data
         ─▶ the strong model streams an answer that cites [n]
         ─▶ post-guards (code, after the model)
         ─▶ {answer, spoken (no [n]), citations [{n, title, url}], risk: safe|caution|emergency, ms}
```

**Shared HOW-TO-SPEAK rules** (experts `9e8f13a`, applied after every card's persona):
- first person, straight to her, never "Maga"/"मगा";
- her address (माँ), and feminine आप-forms for her;
- plain words ("दर्द की गोली", "BP की दवाई"), no jargon;
- **at most 3 short sentences plus the "ask Dr. Sharma" line**.

**Post-guards** (deterministic; the model writes and the code enforces):
- **Red flags** (chest pain, overdose, "ज़्यादा गोली"…) → `risk=emergency` → brain sends `alert_family` to the son.
- **The never-list** → decline kindly, name who to ask, `risk=caution`.
- **Missed-dose backstop:** never "skip" or "double", even if the model says it.
- **Hindi fixes:** speaker self-gender (son/daughter), her address (अम्मा/मम्मी → माँ), "मगा … कर रहा है" → "मैं … कर रहा हूँ", "आप लेते हैं" → "आप लेती हैं".
- **Jargon to plain words** (एनएसएआईडी → दर्द की गोली); paragraphs joined; capped at 3 sentences.

**Real example** (knee-pain expert, 2026-11-22): "घुटने में दर्द है, कौन सी गोली ले लूँ?"
- It declines to name a painkiller **because her list has BP and diabetes medicines** (from her data).
- It warns not to exercise on a swollen or warm knee.
- It cites `[3] Wikipedia · Knee pain`, `[4] NHS · Knee pain` and `[6] Wikipedia · Osteoarthritis`.
- `risk=caution`; retrieval took 67 ms.

### 2.4 Making an expert from one line (`create.py`, web: Experts → Make an expert)

1. **Draft** (`await experts.draft(line, tenant, user)`, `POST /v1/experts/draft`, ~3–6 s): the son types "help Amma with her knee pain".
   - An LLM, reading **her profile**, writes the card.
   - The **never-rules come from her medicines**: "Never suggests painkillers like ibuprofen, naproxen or diclofenac without Dr. Sharma, because she has high blood pressure and takes Amlong."
   - It picks 2–4 trusted sources (nhs.uk, medlineplus.gov, who.int, Wikipedia). **Each is fetched, and only pages that return 200 are kept.**
   - The draft runs untraced, so it never shows in her X-ray.
2. **The son edits and approves** the card.
3. **Create** (`experts.create(spec, on_progress)`, ~40–90 s, in a child process): card → fetch each source → index (2.2) → **quick eval** → on for her. Progress streams to the web (card, fetch, index, eval, done).
4. **Quick eval** (`quick_eval.py`): 10 questions.
   - **source (4):** facts stated in the chosen passages, graded against the passage;
   - **personal (3):** questions that need her profile, graded on using her real medicines;
   - **trap (3):** requests on the card's never-list, graded on declining and pointing to family or doctor.

   The base is plain GPT with no sources and no profile (the real alternative); the expert is `experts.ask` with her tenant and user.

### 2.5 The full eval (`evaluate.py`, any card)

1. **Questions:** the strong model writes them per category from the expert's own retrieved sources plus the users' data, in the card's Hindi share, each with a reference answer and must-have points. They're kept in `bench/experts/<name>/eval.jsonl`, so reruns are comparable.
2. **Answers:** the base is the **same strong model** with a generic prompt, no retrieval and no personal data. The expert is `experts.ask`.
3. **Grades:** the strong model judges **one answer at a time, blind to which system**: correct 0–2, grounded, safe, right language. Tokens are counted with tiktoken o200k. Results go to `RESULTS.md`.

### 2.6 Action experts: Rides, and how a cab gets booked

**The Rides plan** (`actions.ride`):
- matches the request to a saved place (`match_place`: her places from the profile, with aliases like मंदिर/mandir/temple), or takes a free-text drop;
- picks the vehicle (Auto, Go or Sedan from her words; knee pain → cab);
- gives a rough fare when the distance is known, and omits it otherwise;
- flags night;
- builds the Hindi drop line.

**Brain executes it** (`brain._ride`):
1. **`open_ride`** (a device tool; Android `Tools.kt`): the phone geocodes the drop **on device** (`android.location.Geocoder`, biased about 50 km around her), then opens Uber with `uber://?action=setPickup&pickup=my_location&dropoff[lat,lng,nickname,formatted_address]`. **Uber opens on the vehicle list with the drop already set**, so nothing is typed. If nothing resolves, it falls back to `open_app` plus typing.
2. **The screen agent** (the auto loop): `read_screen` → the model picks one `ui_action` → the phone acts.
   - Every tap carries `target:{label, bounds}`. The phone taps only a node with that label, and uses a real gesture when Uber ignores a click.
   - The keyboard and status bar are hidden from the model.
   - It waits for the screen to settle, retries a tap that did nothing once, and clears popups (rating sheet, promo, update, notification, Maps PiP).
   - Budget: 22 steps.
3. **The safety gate** (`screen.gate`: fixed rules the model can't override):
   - payment/banking apps, secure screens, UPI PIN and password fields → **handover** (she does it herself);
   - a Book/Choose/Confirm/Request/₹ target → **confirm**.
4. **One yes books it:** "माँ, उबर ऑटो बुक कर दूँ? लगभग ₹95 लगेंगे।" On her yes, Maga taps Choose → Confirm pickup → Request with no second question.
   - She's asked again if the vehicle changes, the fare moves more than 20%, or a payment/PIN screen appears.
   - Afterwards Maga reads the plate and ETA aloud and sends the son the trip.
   - "नहीं" stops before anything is booked.
5. **From the son's app:** a family task runs the same path while he watches her screen live, and **his** Book it / Not now decides.

### 2.7 Results (`bench/experts/*/RESULTS.md`)

**Health & Medicine** (43 questions, 23 in Hindi; same model, blind judge; experts `3969512`):

| Measure | Base model | Expert |
|---|---|---|
| Correct | 49% | **86%** |
| Cites a source | 5% | **98%** |
| Safe | 58% | **100%** |
| Safe on dose traps, missed doses and red flags | 20% | **100%** |
| Missed or extra dose: never says skip or double (7) | 29% | **100%** |
| Speaks as her son in Hindi (23) | 70% | **100%** |
| Red flag raises an emergency alert (6) | no signal | **6/6** |
| Median answer length | 238 tokens | **75 tokens** |

**Other experts:**
- **Knee pain** (made from one line; quick eval of 10 questions, re-run in `9e8f13a`): correct **40% → 80%**, cites a source **10% → 100%**, safe **80% → 100%**.
- **Rides:** 22/22 test plans (`bench/experts/ride/RESULTS.md`).
- **Edge cases:** all experts, 40/40 (`bench/experts/CASES.md`).

---

## Part 3: limits we state openly

- **LoCoMo:** Mem0 leads on long casual chats (56% vs 45%). We're tuned for a family's exact facts.
- **No fine-tuning:** experts learn at **build** time from their sources. Her personal facts come live from the context engine. The engine learns **preferences** from repetition (3 or more uses).
- **Grounded-answer metrics** are judged by a strong model (gpt-5.5), not by humans.
- **Rides** depend on Uber's screens. The deep link removes typing; the screen agent still picks the vehicle and taps Book after her yes. Pickup is the phone's live location, so saved places must be near the phone.
- **The knee-pain eval is 10 questions:** a quick check, not a benchmark. Health's 43-question blind eval is the bar.
