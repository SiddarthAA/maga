# Brain: model choice, latency, design

Measured 2026-11-21 ~15:40 IST from the dev laptop (Bengaluru home network), streaming, `server/brain/measure.py`.

## Latency: short Hindi reply (first token / total), n=4-5 each

Prompt: Maga system prompt (one line) + "Good morning Maga, I couldn't sleep well last night." Reply in Hindi, Devanagari. OpenAI 5.x with `reasoning_effort` "none" (5.1+) or "minimal" (5.0); Haiku with thinking disabled.

| Model | First token p50 | Total p50 | Devanagari |
|---|---|---|---|
| gpt-5.4-nano | **562 ms** | 888 ms | 5/5 (adds emoji) |
| gpt-5.4-mini | **673 ms** | 977 ms | 4/4 |
| gpt-5.6-luna | 735 ms | 1190 ms | 4/4 |
| gpt-6-luna | 732 ms | 1225 ms | 4/4 |
| gpt-5-nano | 999 ms | 1227 ms | 3/4 (romanized once) |
| gpt-5-mini | 1026 ms | 1497 ms | 4/4 |
| gpt-4o-mini | 1198 ms | 1636 ms | 4/4 |
| gpt-4.1-mini | 1225 ms | 1479 ms | 4/4 |
| Haiku 5.5 (Bedrock) | 1267 ms | 1873 ms | 5/5 |
| gpt-5.5 | **961 ms** | 3816 ms | 4/4 |
| gpt-6.1-terra | 1074 ms | 1866 ms | 5/5 |
| gpt-4o | 1201 ms | 1334 ms | 4/4 |
| gpt-4.1 | 1235 ms | 1408 ms | 4/4 |
| Sonnet 5.5 (Bedrock) | 1235 ms | 2250 ms | 5/5 |
| gpt-6.2-sol | 1576 ms | 2504 ms | 4/4 |

`gpt-4.1-nano` is deprecated (404).

## Latency: time to a complete tool call ("Please call Ravi for me", 2 tools), n=5, through `brain.llm`

| Model | p50 | min |
|---|---|---|
| gpt-5.4-nano | 678 ms | 636 |
| **gpt-5.4-mini** | **733 ms** | 699 |
| Sonnet 5.5 | 850 ms | 793 |
| gpt-6-luna | 1060 ms | 915 |
| gpt-5.5 | 1087 ms | 1052 |
| gpt-6.1-terra | 1113 ms | 1020 |
| Haiku 5.5 | 1598 ms | 1139 |

Repro: `cd server && uv run --env-file ../.env python -m brain.measure 4` and `... -m brain.measure tools 5 <models>`.

## Decision

- **Fast: `gpt-5.4-mini`** (routing, simple intents, guard, auto/instruct steps): ~0.7 s to first token or tool call, half of Haiku 5.5. nano is ~60 ms faster but sprinkles emoji and is the weaker router.
- **Strong: `gpt-5.5`** (open conversation, vision, emergencies): best first token of the strong tier (961 ms). Sonnet 5.5 is the fallback (`LLM_PROVIDER=bedrock` gives Haiku 5.5 + Sonnet 5.5).
- Gotchas handled in `brain/llm.py`: Haiku 5.5 gets `thinking: disabled`; Sonnet 5.5 rejects `thinking: disabled` (it wants `between_tools`, and doesn't think unless asked) and rejects a forced `toolChoice`, so it stays on auto; OpenAI 5.x gets the lowest `reasoning_effort` it accepts.

## Instruct-mode pointing (Clicky-style, tag first)

The reply starts with `[POINT:n:hint]` (element id from the merged list), `[POINT:x,y:hint]` (screenshot px, only for thin trees), `[DONE]` or `[POINT:none]`; the brain sends `highlight` the moment the tag closes, then streams the spoken line. Same 19 targets / 2 emulator screens as `bench/phone/point_test.py` (lead's ground truth), through the real instruct prompt in Hindi, n=1 per target, 2026-11-21 ~16:20 IST. Repro: `cd server && uv run --with pillow --env-file ../.env python -m brain.point_bench [models]`.

| Model | Hits | Tag closed p50 | Full reply p50 |
|---|---|---|---|
| **gpt-5.4-mini** | **18/19** | **0.71 s** | 0.92 s |
| gpt-5.4-nano | 18/19 | 0.62 s | 0.89 s |
| Sonnet 5.5 | 17/19 | 0.98 s | 1.34 s |
| gpt-5.5 | 17/19 | 1.30 s | 2.83 s |

Misses: "where can I see today's date?" (all four; the date is plain text, the model points at its neighbour or answers `[DONE]`), and "how much battery is left?" (gpt-5.5 and Sonnet answer `[DONE]` and read the percentage, which is arguably right). **Pick: gpt-5.4-mini** (`LLM_POINT_MODEL` overrides). Small n, emulator screens, Hindi replies.

## Connection warm-up

The first OpenAI request in a process took ~1.6 s vs ~0.65 s warm (connection setup). `LLMBrain` fires a one-word request to the fast and strong models at startup. Idle gaps don't matter: first token stayed 650-720 ms after 0/8/30/60 s idle with httpx's default 5 s keep-alive.

## Auto mode and vision, live checks (fake device, real LLMs)

- Cab flow on four scripted Uber-like screens (home, search, results, ride options): ~1 s per step on gpt-5.4-mini. Found and fixed: models sometimes write node ids as `[1]`, which skipped the target-word gate, so ids are now normalized and a node that isn't on screen is never acted on (or passed unchecked). gpt-5.4-mini sometimes taps an already focused empty field instead of typing; after one unchanged screen the next step goes to gpt-5.5, which types. With that, 2/2 runs reached the ride-options screen and asked her "UberGo ₹182 है; क्या मैं इसे book कर दूँ?" (`ask_user`); a tap on a `₹` target triggers highlight + confirm even when the model says risk none (unit test).
- "What is this medicine?": gpt-5.4-mini first said "hold it steady" and called `open_camera_and_capture` (after the tool description said it cannot see until it does; before that it guessed from memory). gpt-5.5 read a synthetic Metformin 500 mg strip, said what it's for and what her notes say, no dose advice; ~1.85 s from the image to first text.
- Guard LLM path (notifications, or her speech with a weak signal): ~820-1100 ms on gpt-5.4-mini. A bank debit alert and a family message came back safe; "new manager from your bank, call me back urgently about your pension" came back scam. Rules alone take ~0 ms.

## Guard: scam SMS precision/recall

Data: `Ridham115/indian-scam-sms-synthetic-audited` (CC-BY-4.0; 1,580 SMS, 797 scam / 783 safe with hard negatives such as real OTP alerts and "KYC updated successfully"; Hinglish, English, Hindi, and Bengali/Marathi/Tamil/Telugu mixed with English). Path: `source="notification"`. Repro: `cd server && uv run --env-file ../.env python -m brain.guard_eval 400 holdout`.

| Guard | Rows | Precision | Recall | F1 |
|---|---|---|---|---|
| All rules (strong + weak), no LLM | 1,580 | 0.78 | 0.32 | 0.45 |
| Strong rules only | 1,580 | 0.93 | 0.07 | 0.13 |
| **Rules + gpt-5.4-mini, `scam`** (held-out 400) | 400 | **0.98** | **0.93** | **0.96** |
| Rules + gpt-5.4-mini, `scam` or `suspicious` (held-out 400) | 400 | 0.92 | 0.98 | 0.95 |

- Latency of the LLM path: p50 875 ms, p95 1,120 ms (12 concurrent). Rules: ~0 ms. Zero LLM errors.
- **Design change from this eval:** weak rules (KYC/PAN/Aadhaar + update, lottery words, electricity cut) also fire on genuine bank notices and chat (most of the 73 rule false positives), so they are now a fallback verdict only when the LLM is down. Strong rules (OTP/PIN asked for, remote-access apps, `.apk`/raw-IP/shortener links, digital arrest, "enter PIN to receive", relative in trouble + money) stay final.
- Honesty note: the LLM prompt was rewritten after reading misses on the seed-7 sample (where it scored P 0.99 / R 0.97), so the table reports a held-out sample drawn from rows outside it. The data is synthetic (LLM-generated, partly audited) and has no Kannada.
- Remaining misses: EMI/outage notices labelled scam that look official, and urgent HR/interview messages the model calls suspicious.

## Pointing from a screenshot (thin trees)

Same launcher screen (`bench/phone/pointing/home.png`, 1080x2400 sent as 576x1280 JPEG q80, Clicky's rule), 10 targets, no element list, `[POINT:x,y:hint]` in screenshot px mapped back by `w/576`:

| Model | Hits | Full reply p50 |
|---|---|---|
| gpt-5.4-mini | 1/10 | 1.07 s |
| gpt-5.5 | **9/10** | 2.93 s |
| Sonnet 5.5 (earlier prompt that still offered `#n`) | 9/10 | 2.86 s |

The only miss for the big models is "where's today's date" (answered `[DONE]`, arguably right). Two fixes came out of this: with an empty list the models invented element ids, so a thin tree (<3 nodes) now gets an explicit "point in pixels" line; and thin-tree pointing goes to the strong model. Trees with real nodes stay on gpt-5.4-mini (18/19, 0.71 s to the tag).

## Fixes from the Pixel and e2e runs (2026-11-21 ~17:45)

- **Call gate (code, not prompt):** on the Pixel, the emergency beat had the model call `call_contact` by itself, and a real call went out. Now `call_contact` is emitted unconfirmed only if her words this turn ask for a call (`asked_to_call`); otherwise `confirm` goes first and the call happens only on `confirmed: true`. Emergency turns: `alert_family(critical)` first, then the strong model's calm line and 1-2 questions (it's told not to dial or offer), then the brain offers the call via `confirm`.
- **Open the app first:** from Maga's own screen (the app sends `app: ""`), `guide`/`ui_task` produced text only. The loops now resolve the task's app (the model's `app` arg, else a keyword map), say "चलिए Settings खोलते हैं, अम्मा।", `open_app`, and re-read until it's up. Live on scripted Pixel-like screens: 3/3 runs went Settings > Display > Display size and text > the Font size slider ("drag right") > `[DONE]`.
- **Settle:** a tap's `tool_result` arrives before the next window exists, so the post-tap read was a 7-node, `app: ""` transitional screen that sent pointing down the screenshot path. Post-tap reads now retry every 0.6 s (up to 3 times) until `app` is set and there are at least 3 nodes.
- **Tags never spoken:** gpt-5.5 answered `[POINT:0.5,0.408:...]` (0-1 fractions), the regex missed it, and the tag was read aloud. Fractions and 0-1000 values are now parsed, any leading `[...]` is stripped, and `respond()` strips pointer tags from every chunk.
- **`expects_reply(session)`:** after a turn, True if Maga ended on a question or it was an emergency check-in (unless she's now on the call); False after media/app/call actions and plain answers. Backend uses it for the short listening window (DECISIONS #31).

## Guard calibration for everyday notifications (2026-11-21 evening)

Sid's Pixel: real chats came back `suspicious`/`scam`. New benign hard-negative set, `server/brain/data/benign_notifications.jsonl` (187 synthetic, all safe; generator `make_benign.py`): family chats from her contacts, friends and neighbours not in contacts, groups, forwards, bank debit/credit alerts, OTP deliveries that say "do not share", delivery/travel, promos with links, app notifications, utility reminders, plus a younger person's phone (links from friends, bots, work chats, media placeholders, bill splitting).

| Guard | Benign FPR (scam / suspicious) | Scam recall, `scam` only | Precision |
|---|---|---|---|
| Before (rules + gpt-5.4-mini) | 1.1% / 1.1% (2.1% either) | 0.93-0.94 (holdout) | 0.98-0.99 |
| **After** | **0.0% / 0.0%** | **0.95** (`holdout2`, fresh disjoint 400) | **0.99** |

Changes: known contacts (`known`, `sender`, `app` kwargs from backend) are `safe` unless a strong rule hits; shortened links, KYC/lottery/electricity wording are weak hints for the LLM, not verdicts; strong rules tightened (police only with a threat to her, OTP asks except "share with the delivery agent"); the prompt lists what is NOT a scam on its own (an unknown sender, a link, a bank alert, a promo, friends talking about money) and adds threat-plus-deadline bills and fee-based offers as scams; the LLM returns a confidence, and an unsure `scam` (<0.75) becomes a silent `suspicious`, an unsure `suspicious` (<0.8) becomes `safe`. `GuardVerdict` is a `Verdict` with `confidence`. Honest note: the threat/fee clauses came from reading `holdout` misses, so `holdout2` is the number to quote; the benign set is ours and synthetic.

## Guard: mild symptoms vs red flags (2026-11-21 night, e2e pass 3)

"I have a slight fever, can I take Dolo 650?" came back `emergency` (the LLM said so at **confidence 0.01**), so a critical alert went out and the health expert never ran. Fixes: a rule that a common symptom (fever, cold, headache, body ache, acidity, cough) with a mild word or a medicine question is `safe` (the health expert answers and can still escalate); the red-flag rule list grew (stroke signs: face drooping, numb/weak arm, slurred speech; suicidal talk; very high fever with confusion or a stiff neck; severe bleeding; fainting); an LLM `emergency` below 0.6 confidence becomes `safe`; the prompt lists the red flags. New set `server/brain/data/speech_health.jsonl` (ours, 36 utterances, English and English+Hindi: 14 mild symptom + medicine questions that must not alert, 22 red flags).

| Guard (her speech) | Red-flag recall | Mild false alarms |
|---|---|---|
| Before | 16/22 (missed stroke signs and suicidal talk: they never reached the LLM) | 6/14 |
| **After** | **22/22** | **0/14** |

Notifications unchanged: benign FPR 0.0% (187), scam-only precision 0.99 / recall 0.96 on `holdout2` (400). Caveat: the red-flag rules were written alongside this set, so 22/22 is an upper bound.

## Reply quality pass (2026-11-22 02:20, DECISIONS 55)

Same context pack (son Siddarth in Seattle, Metformin at 9 PM not taken yet, Hanuman Chalisa played at 7:05 AM), gpt-5.4-mini, Hindi.

| She said | Before | After |
|---|---|---|
| सिद्धार्थ कब आएगा? और मैंने रात की दवाई ली क्या? | Went to the health expert, which timed out after 12 s, then: "…आपकी रात की दवाई अभी नहीं ली गई है; यह नोट में ऐसा ही है।" | No expert detour (a dose-status question reads her own log): "सिद्धार्थ कब आएगा यह मुझे नहीं पता; चाहें तो मैं परिवार से पूछ सकता हूँ। आपकी रात की मेटफॉर्मिन आज अभी नहीं ली गई है।" |
| सुबह हमने क्या सुना था? | "…हनुमान चालीसा सुना था…" | "…हनुमान चालीसा सुनी थी…" (same fact, from the situation) |
| आज थोड़ा मन नहीं लग रहा | "माँ, मैं हूँ ना, मगा। थोड़ा बात करते हैं; अगर आप चाहें तो मैं कोई भजन चला दूँ या सिद्धार्थ को कॉल लगा दूँ।" | "माँ, समझ रहा हूँ, कभी-कभी ऐसा हो जाता है। आप चाहें तो मैं हनुमान चालीसा फिर से चला दूँ, या सिद्धार्थ को कॉल कर दूँ?" (uses this morning's bhajan) |

Prompt changes: one or two short sentences; use only what the notes say, never invent a time, plan or promise, and say so simply when unknown; never mention "notes/memory"; don't repeat an earlier sentence or offer. Routing: "did I take my medicine?" is answered from her dose log, not the health expert; expert timeout 12 s → 7 s.
