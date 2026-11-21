# Medicine retrieval stress set

DECISIONS 57: medicine is one of the two demo cases. This set checks that the **production** `retrieve()` (what Maga calls, budget 800, no LLM, no network) puts the exact facts the answer needs into the pack.

**Setup** (`data/medicine.json`, built by `bench.py medicine`):

- One household: Amma and Appa (elders), Siddarth (guardian, the son).
- Amma has 5 medicines with times, food rules, purposes and the prescribing doctor. Metformin went from 250 mg to 500 mg on 10 Nov (the old dose is superseded, never deleted). Appa has 4 medicines.
- Conditions and doctor notes for both.
- 55 dose logs over 7 days (taken, late, missed, nothing logged).
- 'Now' is Sunday 21:30.

**Questions:** 71 in English, Hinglish and Devanagari, asked as Amma, Appa or the son. Examples: 'aaj ki dawai li?', 'subah wali goli li?', 'kal raat wali li thi?', 'BP ki goli kab leni hai?', 'which tablet is for sugar', 'How many doses did Amma miss this week?'.

**Scoring.** A question passes only if all of these hold:

- every expected fact is in the pack: the right medicine, the right day's status line, the next dose, the current dose;
- no old dose appears unmarked as a medicine or status line;
- none of the other parent's medicines appear (a leak).

## Result

**100% of 71 questions** have every needed fact, at **390 tokens** per pack. Retrieval p50 is **12.3 ms** (p95 17.7 ms). There are **0 leaks** to the other parent and **0 stale doses**.

| category | questions | pass | tokens |
|---|---|---|---|
| today | 5 | 100% | 360 |
| this morning | 4 | 100% | 410 |
| tonight | 2 | 100% | 382 |
| yesterday | 5 | 100% | 284 |
| a named day | 2 | 100% | 328 |
| next dose | 4 | 100% | 440 |
| schedule | 7 | 100% | 434 |
| purpose | 5 | 100% | 369 |
| dose change | 3 | 100% | 397 |
| doctor | 3 | 100% | 361 |
| this week | 3 | 100% | 438 |
| son asks | 7 | 100% | 393 |
| unseen | 10 | 100% | 373 |
| quantity (safety) | 6 | 100% | 417 |
| took it (confirmation) | 5 | 100% | 441 |

## Round 2: quantity questions and emergency expiry (e2e d82e822)

- 'एक और ले लूँ?', 'क्या मैं दो गोली ले लूँ?' and 'Should I take one more?' routed to the call intent, with none of her medicines or today's doses in the pack (X-ray 0/3). 'take/le lu/kha lu' together with 'another/extra/double/one more/एक और/दो' now routes to medicine with today's log, ahead of the reference rule. The set has 6 more questions in the 'quantity (safety)' category.
- Emergency carryover: an episode, event, action or fact about a fainting, chest pain or critical alert stays in packs for 30 minutes. After that it leaves the recent block and the ranked list unless the question is about health or mentions the emergency.

## Round 3: 'I already took it' and assistant lines (e2e c6e7997)

- 'I already took it?', 'I took it', 'ले ली', 'खा ली' (only a 'took', nothing else) routed to general chat with no dose log (X-ray 0/3). They now route to medicine with today's log. The set has 5 more questions in the 'took it (confirmation)' category.
- Feedback loop: the background extraction no longer sees Maga's own lines. It learns only from her lines and from tool/action lines, so a wrong name Maga said ('offered to call Ravi') can't come back as a fact. The prompt also says so.

## Before and after

Before the fixes, 82% of the first 50 questions passed:

- 'this week' 1/3;
- 'son asks' 5/7;
- 'dose change' 0/3 (the scoring also flagged a doctor's note that mentions the old dose);
- 'kal raat wali li thi?' routed to the conversational pack, with no dose log in it.

The 10 'unseen' questions were written after the fixes and run once. They scored 9/10. The one miss was a wrong expectation string: the pack said 'Refresh Tears eye drops 1 drop each eye - taken at 08:05 AM', and the expectation left out the dose. All other numbers above are on questions we fixed against, so read them as an upper bound.

## Fixes in the production path (server/context/engine.py)

**The dose log is read for the question, not only for today:**

- 'kal' / 'yesterday' / 'Wednesday' / a date picks that day's log;
- 'subah wali' / 'raat ki' / 'dopahar' keeps only the medicines due then;
- each medicine shows taken (or 'taken late' if more than 60 min after its time) / missed / not logged yet, with the time;
- today adds a 'Next dose' line;
- 'this week' / 'kitni chhooti' adds per-medicine counts over the last 7 days (taken N, missed N, and which days).

**Routing:**

- 'kal raat wali li thi?' (no medicine word) routes to medicine. 'li / liya / took' combined with 'wali' or a day/time word counts as a dose question.
- The medicine words now cover plurals, Hindi plurals, 'vitamin', 'sachet', 'leni' and Thyroxine.

**Pack contents:**

- A medicine's description includes its days ('on Sunday').
- The medicine pack also favours doctor notes (kind fact), so 'why did the doctor increase my sugar tablet' gets the 10 Nov note.

**The son's view:** 'Did Amma take her medicine today?' asked by Siddarth reads Amma's own file because he names her. The status lines say whose dose it is, e.g. 'Today (amma): …'.

## Nothing else moved

- household recall 1.0 with 0 leaks;
- relations 12/12;
- adversarial 23/23;
- Maga-CM recall 0.99 at 532 tokens;
- episodic 1.0.

Household answer accuracy after these fixes (LLM judge, 26 questions): Maga 100% at 185 tokens, vector 81%, full context 85%, Mem0 77% (HEAD2HEAD.md).
