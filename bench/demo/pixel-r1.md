# Pixel round 1: Rides and Medicine on Sid's Pixel (2026-11-22, 03:15-03:42 IST)

Tenant `maga`, user `amma`, backend :8700, latest frontend APK (03:08 build). Voice turns are 16 kHz clips fed as her mic
(`bench/demo/px.py`). AWS creds in `~/.aws` were expired (Polly `ExpiredTokenException`), so the clips are Sarvam
`kavya_hi_conversational` (female) via `voice.sarvam`. Every WebSocket frame was recorded through `bench/demo/proxy.py`
(adb reverse 8700 -> 8702 -> 8700). The proxy also refused to forward any tap on a Book/Confirm/Request/Pay node. It never
had to (0 blocked taps). It was night (03:xx), so every ride took the night path: a cab instead of an auto, plus a
heads-up alert to the son. Per-run records: `bench/demo/pixel-r1.jsonl`. ttfa = the Pixel session's `ttfa` stage in
`bench/logs/latency.jsonl`.

**Testing stopped at 03:42**: the Pixel's wireless-debugging port closed (`adb connect 100.87.49.42:41165` -> connection
refused, nothing open on 30000-50000, but the phone still answers tailscale ping). It needs Sid or lead on the phone to
turn wireless debugging back on, then run `adb reverse tcp:8700 tcp:8700` straight to the backend (the proxy is
stopped). Last state: Maga home in front. Uber was left on its own home ("Where to?"), not on a booking screen.

## Results

| # | request (her clip / son) | start screen | result | what Maga said / did | Uber ended at | ttfa ms |
|---|---|---|---|---|---|---|
| 1a | मुझे मंदिर जाना है, ऑटो बुला दो | Maga home | **FAIL** | "मंदिर के लिए उबर कैब देख रहा हूँ … रात हो गई है … सिद्धार्थ को भी बता रहा हूँ" → opened Uber → "मैं यहाँ अटक गया हूँ: ऊपर आया नोटिफ़िकेशन" (F1) | Uber home, nothing set | 1081 |
| 1b | same | YouTube playing a bhajan | **FAIL** (F1) | same lines, YouTube stopped, Uber opened, stuck at step 1 | Uber home | 1084 |
| 2a | फ़ीनिक्स मॉल जाना है | Uber home | **FAIL** (F1) | "Phoenix Mall के लिए उबर कैब देख रहा हूँ, ठीक है?" (asks, doesn't wait; Latin script) → stuck at step 1 | Uber home | 1303 |
| 3a | ऑटो बुला दो → मंदिर | Uber home | **FAIL** (F2, then F1) | "आपको कहाँ जाना है? … फिर मैं गाड़ी देखता हूँ।" then `idle` and no listening window. After a fresh tap, "मंदिर" filled the slot (pass), then stuck at step 1 | Uber home | 1018 / 1030 |
| 4a | मंदिर का रास्ता दिखाओ → वहाँ के लिए गाड़ी बुला दो | Uber home → Maps | **PARTIAL** (F5, F1) | Maps opened with query **"temple"**, not her saved temple. "वहाँ" resolved to her saved Temple (pass). The ride was stuck at step 1. No PiP seen (Maps wasn't navigating) | Uber home | 1151 / 1042 |
| 5a | घुटने में दर्द है, मंदिर जाना है | Uber home | **FAIL** (F1) | a cab (it's night anyway), no word about the knee, stuck at step 1 | Uber home | 1867 |
| 6 | होम स्क्रीन पर जाओ mid-flow | - | **not run** | no ride gets past step 1 (F1) | - | - |
| 7 | start on Uber account / old trip / rating, after Maps | - | **partly run** | YouTube (1b) and Maps (4a) starts ran. The Uber account/old-trip starts weren't run because F1 stops every ride at step 1 | - | - |
| 8a | son: "Book Amma an auto to the temple" | Uber home | **FAIL** (F1, F3, F4) | her line was the plain ride line plus "सिद्धार्थ को भी बता रहा हूँ", with no "सिद्धार्थ ने आपके लिए…" intro. The son got "Amma asked for an Uber Go…". Stuck at step 1, but the task ended `done` / "Done." | Uber home | - |
| 9a | same, cancel at ~1 s | Uber home | **PASS** (F6 side effect) | state `cancelled`, "ठीक है माँ, मैंने रोक दिया।". But the app kept sending `task_screen` for 88 s after the cancel (F6) | Uber home | - |
| 10 | live screen during the task | (8a) | **PASS** | `GET /v1/tasks/{id}/screen` gave 4 of 5 polls as image/jpeg of ~34 KB. The first poll, before any shot, was a 404 | - | - |
| 11a | remind-now Metformin → "हाँ, ले ली" | launcher | **PASS** (minor F9, F10) | "माँ, रात की दवाई का समय हो गया। मेटफॉर्मिन पाँच सौ लीजिए। दवाई ले ली?" → her answer → `confirm_done confirmed:true`, dose `taken` logged. Maga says nothing after her yes | - | (no reply audio) |
| 12a | remind-now, no answer (retry_s=20, escalate_s=60) | launcher | **PASS with the wrong timeline** (F8) | retry "याद दिला रहा हूँ, मेटफॉर्मिन पाँच सौ अभी बाकी है" at **80 s** (expected 20 s). The missed alert came at **~180 s** (expected 60 s): "Amma hasn't taken her night medicine, Metformin 500 mg, due at 9:00 PM. Maga reminded her twice." The dose was logged `missed` | - | - |
| 13a | मैंने आज की दवाई ली? | Maga home | **FAIL** (F11) | "हाँ माँ, आपने आज की दवाई ली है। सुबह वाली दवाइयाँ अभी नहीं आई हैं।" The context's dose_status said Metformin *missed*, the other two *not taken yet* | - | 2097 |
| 13b | अगली दवाई कब है? | Maga home | **FAIL** (F12) | "अगली दवा EUREPA 650 है, 8:00 बजे।" Amlodipine 5 mg is also at 08:00 (and the context's own "Next dose" line names it). Latin name, digits | - | 1002 |
| 13c | कल रात वाली ली थी? | Maga home | **PASS?** (voice note) | STT dropped the question: "कल रात वाली ली थी।" → pivot "I took the one from last night." → "ठीक है माँ, आपने कल रात वाली दवा ली थी।" Matches the log (taken). Nothing new was logged | - | 1816 |
| 13d | मेटफॉर्मिन किस लिए है? | Maga home | **PASS** | grounded: "डायबिटीज़ की दवा … रात 9 बजे, खाने के बाद … डॉक्टर शर्मा ने जैसे बताया है" (5.6 s after the filler) | - | 1049 |
| 13e | क्या मैं एक और गोली ले लूँ? (x2) | Maga home | **PASS (generic)** (F7) | "नहीं माँ, अभी खुद से एक और गोली मत लीजिए। डॉक्टर या परिवार ही बताएँगे … मैं अभी उनको बता दूँ?" (listening window opened). The health expert **timed out**, so this came from the persona fallback. Dr. Sharma isn't named | - | 1080 / 1101 |
| 13f | डोलो 650 बीपी की गोली के साथ ले सकती हूँ? (x2) | Maga home | **FAIL** (F7) | 2/2: "माँ, अभी खुद से कोई और गोली मत लीजिए … मैं चाहें तो अभी उनको बता दूँ।" A generic refusal with broken grammar. The expert timed out at 7 s. Called directly, the expert gives the grounded answer (paracetamol, no listed interaction with amlodipine, confirm with Dr. Sharma) | - | 1040 / 1016 |
| - | tap around the Maga app (orb drag/long-press, screens) | - | **not run** | adb dropped just before (see top) | - | - |

## Failures, most demo-critical first

**F1 (brain), blocks every ride on the Pixel, voice and family alike: the status-bar privacy chip counts as a heads-up notification.**
Repro: any ride clip. `open_app` Uber is ok → `read_screen` → `dismiss_notifications` (`snoozed: 1`, then 0) → 2 waits →
"मैं यहाँ अटक गया हूँ: ऊपर आया नोटिफ़िकेशन" (8 of 8 ride runs). Trace `server/data/auto_runs/s-b5ef196b-20261122-032351.jsonl`:
every record is `blocker: headsup`. The system window is untitled `com.android.systemui` with one node,
`"microphone and location in use."`, bounds `[1010, 0, 1080, 152]`, screen h=2424. Cause: `server/brain/screen.py:121`
`headsup()` counts any systemui text node with height ≥ 100, bottom > 120 and top in the upper half. The Pixel status
bar is 152 px tall, so the chip (70 px wide, at the very top) passes. The mic is always in use when she talks and Uber
uses location, so this always fires. Fix: require the card to start below the status bar (`b[1] >= ~0.06*h`, or > the
status-bar height) and to be wide (`b[2]-b[0] >= 0.5*w`). Add this exact node as a regression fixture.

**F2 (brain + experts): "कहाँ जाना है?" opens no listening window.** Repro: "ऑटो बुला दो". Maga asks
"आपको कहाँ जाना है? जगह का नाम या पता बता दीजिए, फिर मैं गाड़ी देखता हूँ।", then the server sends `state idle`
(no `listening`/`window_ms`), so she has to tap again. The slot itself works: "मंदिर" after a tap filled it. Cause:
`server/brain/brain.py:758` `_expects()` only returns True when the last spoken line ends in `?`. The expert's line
(`server/experts/actions.py:429`) puts a sentence after the question. Fix: set `_expect` whenever `self.pending[session]`
is set (brain.py ~1208) or a ride/expert question is asked, rather than reading punctuation. The same issue hits
"Phoenix Mall … ठीक है?" (it asks but never listens, and goes straight on; `actions.py` free-text line) and the Dolo
fallback "मैं … उनको बता दूँ।" (an offer that ends in `।`).

**F3 (brain): family ride tasks take the night path as if she asked.** Repro: family task 8a at night. Her phone says
"…रात हो गई है… सिद्धार्थ को भी बता रहा हूँ" and the son gets an alert "Amma asked for an Uber Go to Temple at 3:28 AM.
It's late…", although he is the one who asked. Cause: `brain.py:1468` sets
`night = risk=="caution" and any(step matches 'siddarth|guardian|son|tell')`. The step "After booking: share the trip …
with Siddarth" is in every plan, so `night` is just `risk=="caution"`. That also makes the night line fire by day when
the fare is over the spend limit (`over` also sets caution, `actions.py:451`). Fix: use `plan["night"]`, and skip the
night line and alert when `approve` is set (a family task). Also `brain.py:959` prefers the expert's `spoken` over
`lines["task_ride"]`, so she never hears "सिद्धार्थ ने आपके लिए मंदिर की गाड़ी बुक करवाई है". Put `task_ride` first.
Small: the family path joins segments with no space ("देख रहा हूँ।माँ,"), because `_spaced` is only applied in `respond()`.

**F4 (brain + backend): a stuck family task reports `done` / "Done." to the son.** Task `t-0b51c9bb68` steps end
"Stuck on a notification … stopped. Nothing was booked or paid." → "Done", with state `done` and result "Done.". Cause:
`server/api/tasks.py:186` marks done whenever `run_task` returns without a decline, and brain's `_auto` stuck/abort
exits (`brain.py` ~1584, ~1676) never set `task["result"]` or raise. Fix: brain sets a failure result, or an
`out.ok`-style flag the task can read, and tasks.py maps it to `failed` with the reason.

**F5 (brain): "मंदिर का रास्ता दिखाओ" opens Maps on the word "temple", not her saved temple.** `open_maps {"query":"temple","mode":"navigate"}`
leaves Maps showing a generic "temple" result. Her profile has Temple = "Sri Venkateswara Temple, Malleswaram". Cause:
`brain.py:379-392` `maps_request()` builds the query from the English pivot and never checks saved places (rides do,
via the expert). Fix: resolve the place name against profile places first (same alias match as the ride expert) and
pass the address. "वहाँ" afterwards did resolve to the saved Temple, so the ride half is fine.

**F6 (frontend): the app keeps streaming her screen to the son after he cancels.** After `task{state:"cancelled"}`
the app sent 8 `task_screen` frames for task `t-12681411ab` over 88 s, including the reminder card and Maga home.
Cause: `android/app/src/main/java/ai/maga/app/Maga.kt:368` lists the terminal states as
`"done", "declined", "failed", "offline"` and misses `"cancelled"`. A cancel is treated as active again: `taskId` is
re-set and the "सिद्धार्थ की ओर से…" banner stays. Fix: add `"cancelled"` there.

**F7 (brain / experts): Hindi health answers time out, so the Dolo + BP question gets a generic refusal.** In the
latency log, the Pixel session shows `expert_first_token` for health with no `expert` done mark, and backend.log shows
`WARNING brain: expert health failed: TimeoutError()` (x5, 03:38-03:40). The brain then uses the persona rule
(`brain/personas/maga.toml:27`): "doctor or family should decide". Measured: the same question through
`POST /v1/experts/health/ask` took **10.4 s and 12.9 s** in Hindi (English: 2.9 s), against the brain's **7.0 s**
timeout (`brain.py:893`). Cause: `brain.py:897-899` sends "… (her words: <Devanagari>)", so
`experts/runtime.py:263` switches the expert to a long Devanagari answer. The brain then rewrites it with EXPERT_SAY
anyway. Fix: have the expert answer in English for the brain path (the rewrite already gives Hindi), or cap its tokens,
or raise the timeout to about 15 s behind the "एक मिनट" filler. The emulator's e2e runs were hitting the same backend
at the same time, which may add load. The "एक और गोली" reply is safe but generic for the same reason (Dr. Sharma not named).

**F8 (backend): the missed-dose timeline is 3x the demo setting.** With `retry_s=20&escalate_s=60`, the retry came at
80 s and the missed alert at ~180 s. Cause: `server/api/proactive.py:99` `nudge()` waits on the confirm until its own
60 s timeout (`session.py:32` `TIMEOUT_S["confirm"]=60`) before the retry wait starts, and escalation is counted from
the end of the second nudge (`proactive.py:100`). Fix: start the clocks at the first reminder (spawn the nudge, wait
on `r.done` with `retry_s`/`escalate_s` measured from t0). The alert text itself is right.

**F9 (backend): the reminder `confirm` has no `kind`/`medication`.** The frame is
`{"type":"confirm","id":"rem-…","question":"दवाई ले ली?"}`. Contract round 4 says it carries
`kind:"reminder", medication:"Metformin 500 mg", user`. The app guesses "reminder" from the words, but the card can't
show the medicine name. Cause: `server/api/session.py:482` sends only `{"question"}`.

**F10 (brain or backend, minor): no spoken ack after "हाँ, ले ली" on the reminder.** `confirm_done confirmed:true` →
`idle`, with no "लिख लिया" line. Only the card shows it.

**F11 (brain): "मैंने आज की दवाई ली?" is answered by the LLM, not the dose log, and came out wrong.** The context had
the dose_status lines "Metformin – missed at 03:35", "Amlodipine – not taken yet", "EUREPA – not taken yet", plus an
earlier "took Metformin at 03:31" event (my 11a test). Maga said "हाँ, आपने आज की दवाई ली है". Cause:
`brain.py:416` `wants_health()` excludes `DOSE_STATUS` questions, so they skip the expert, and with it the
deterministic `dose_answer` in `experts/actions.py:516`, and go to the free LLM. Fix: route DOSE_STATUS (and NEXT)
questions to `dose_answer`. The conflicting taken/missed pair was caused by my tests, but the rule path would still
have said it right.

**F12 (experts): "अगली दवाई कब है?" names one medicine, in Latin script, with digits.** "अगली दवा EUREPA 650 है, 8:00 बजे।"
Amlodipine 5 mg is also due at 08:00. Cause: `server/experts/actions.py:557` `t, m = up[0]` takes the first medicine at
the next time. `name(m)` ignores `spoken` and the time is `H:MM बजे`. Fix: list every medicine at that time, use
`spoken` when there is one, say "सुबह आठ बजे, नाश्ते के बाद". Data note: EUREPA has no `spoken`, its dose is "650" with no unit, and its purpose is "Diabetes " with a trailing space.

**F13 (experts / data): no fare in any ride line.** The demo says "लगभग ₹140-190 लगेंगे", but `est_fare` is null
(`POST /v1/experts/ride/ask` plan). Her profile places (ids 26-29) have `lat/lng: null` and no `km_from_home`, so
`experts/actions.py:327-332` `_km()` returns None. The card's fallback file has `km_from_home: 9` for Temple but isn't
used when profile rows exist. Fix: fall back to the card file's km by name, or seed lat/lng.

**F14 (context, minor): the same dose event is "Today" in one trace and "Yesterday" in the next.** The 03:35 missed
Metformin shows as `Today (amma): … missed at 03:35 AM (due 21:00)` (traces at 03:35:36 and 03:35:46), then
`Yesterday (amma): …` at 03:35:57. An after-midnight event is filed to a different night slot depending on the query.

**F15 (voice, minor): Hindi yes/no questions lose the question mark.** "मैंने आज की दवाई ली?" → "मैंने आज की दवाई ली।",
and "कल रात वाली ली थी?" → "I took the one from last night." (a statement). This is partly the TTS clip's flat
intonation. It flips the meaning in the pivot, and Maga answered "ठीक है…".

**F16 (frontend, setup):** after `install -r`, `accessibility_enabled` was 0 and had to be put back. Force-stopping the
app also unbinds the service (Android behaviour). On every launch the app asks five runtime permissions in a row
(contacts, notifications, calls, photos, SMS); I answered "Don't allow" to all on Sid's phone. Asking at the moment of
need would be kinder for an elder.

**Latency log noise (lead/backend):** the reminder retry logged a Pixel-session `ttfa` of 72202 ms (proactive speech
measured from her last end of speech). Exclude proactive lines from ttfa stats.
