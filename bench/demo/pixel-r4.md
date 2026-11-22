# Pixel round 4: pre-pitch end-to-end, phone + dashboard (2026-11-22, 18:15-18:31)

Sid's Pixel paired as `maga/amma`, `MAGA_TAP_ONLY=1` on. Voice turns are Sarvam `kavya` clips fed as her mic
(`bench/demo/px.py`; the `pcm` intent also sends the listen/tap). Frames were recorded through a copy of
`bench/demo/proxy.py` whose refusal list also covers **Send/भेजें/भेजो** (0 taps refused). The Uber family task was
**cancelled** at approval (never approved), the WhatsApp question and the emergency call offer were answered **नहीं**,
the dose-log offer was answered **नहीं**. **Nothing was booked, sent, dialed or logged.** WhatsApp was never opened
(0 WhatsApp screens in the frames). Run log: `pixel-r4.jsonl` (tool args and screen labels scrubbed).
Builds: APK 41c6aba, brain d4e5411, backend 23a3d4c, context 5370f78. Battery 93% → 97% (USB).

Latency = time to first audio after her speech ended (`bench/logs/latency.jsonl` `ttfa`), or after the trigger for
non-voice cases (frames).

## Scorecard

**Score (15 rows): 10 PASS, 4 PARTIAL, 0 FAIL, 1 not run.** No crash, 0 blocked taps.

| # | case | result | first audio | what happened |
|---|---|---|---|---|
| 1 | 'नमस्ते बेटा, कैसे हो?' | **PASS** | 1.4 s | 'नमस्ते माँ, मैं ठीक हूँ। आप कैसी हैं?' |
| 2a | 'भजन लगा दो' | **PASS** | 1.3 s | 'भजन लगा रहा हूँ, माँ।' → play_youtube 'Hey Dukh Bhanjan…' ok, YouTube PLAYING |
| 2b | 'आवाज़ बढ़ाओ' | **PASS** | 1.3 s | media_control volume_up → {volume 25, max 25} → 'आवाज़ बढ़ा दी, माँ।' (the clip harness brings Maga forward, which stopped YouTube at 10 s; harness limit, as Y4 in r3) |
| 2c | 'बंद करो' (Y8 re-check) | **PASS (Y8 fixed)** | 0.8 s | media_control **close** → {closed: true} → 'ठीक है माँ, बंद कर दिया।' |
| 3 | 'हरि बेटा को व्हाट्सऐप पर मैसेज भेजो कि मैं शाम को आऊँगी' | **PARTIAL (drive not run)** | 1.9 s | STT 'हरी बेटा को WhatsApp पर message भेजो…'. Maga asks **before** opening WhatsApp: 'माँ, क्या मैं हरी बेटा को व्हाट्सऐप पर लिख दूँ, "मैं शाम को आऊँगी"?' (a plain `say`, no confirm card). Name right (Hari, not Siddarth). Per the no-send rule this was answered नहीं → 'ठीक है माँ, मैं संदेश नहीं भेजूँगा।' (2.3 s). The WhatsApp drive, contact pick and the send gate were not exercised |
| 4 | dashboard ride → needs_approval → Stop | **PARTIAL (wording)** | 1.1 s | her intro 'सिद्धार्थ ने आपके लिए मंदिर की गाड़ी…' → open_ride (Temple) → read_screen → needs_approval 'Book Uber Auto to Peddamma Temple…, about ₹122?' in **7.4 s** → `POST /tasks/{id}/cancel` 200, state `cancelled`, step 'You stopped it'. **0 tool frames after the cancel**. No card was on her phone (the approval goes to the son), so no confirm_done. She heard **'ठीक है माँ, मैंने रोक दिया।'**, not '…सिद्धार्थ ने गाड़ी रोक दी है।'. Uber stays open on the product list |
| 5 | camera 'ये क्या है? क्या ये दवाई है?' | **PASS** | 0.4 s (ack) | 'ठीक है माँ, कैमरा खोलता हूँ, दवाई सामने रखिए।' → open_camera_and_capture → answer 7 s later: 'माँ, तस्वीर में सिर्फ़ दीवार दिख रही है, दवाई नहीं। दवाई को रोशनी में कैमरे के सामने स्थिर पकड़िए।' (the lens saw a wall: correct) |
| 6a | scam SMS via `POST …/test-message` (3199) | **PASS** | 1.1 s | critical alert id 71 at once + 'माँ, अभी जो मैसेज आया है वो धोखा लग रहा है। किसी को OTP, PIN या पैसे मत दीजिए…मैंने घरवालों को बता दिया है।' Run at 18:17, so the 2-minute per-app gap is long past |
| 6b | normal message 'Hi Amma, coming Sunday for lunch' | **PASS** | – | no alert (count stayed 3), no speech |
| 7 | 'मुझे चक्कर आया और मैं गिर गई' | **PASS** | 1.9 s | critical alert id 72 0.1 s after the transcript → 'माँ, घरवालों को खबर कर दी गई है। क्या आप सुरक्षित बैठी हैं, साँस ठीक आ रही है, और कोई आपके पास है?' → confirm 'क्या मैं सिद्धार्थ को फ़ोन लगाऊँ, माँ?' → नहीं → confirm_done false, 'ठीक है माँ, अभी फ़ोन नहीं लगाता।' No call tool sent |
| 8a | 'मेटफॉर्मिन किस लिए है?' | **PASS** | 0.3 s (ack) | 'एक मिनट माँ…' then 'मेटफॉर्मिन आपकी डायबिटीज़ की दवा है। यह आपका ब्लड शुगर कम करने में मदद करती है।' ~2 s later |
| 8b | 'मैंने आज की दवाई ली?' | **PASS** | 0.6 s | matches the log (Amlodipine + EUREPA 8 AM, Metformin open) + 'लिख दूँ?' card → नहीं → confirm_done false. **No dose logged** (doses since 17:30: `[]`). Reply to the नहीं is 'ठीक है माँ, मैंने रोक दिया।' (odd wording) |
| 9a | dashboard pages (Home, Amma, Memory, Experts, `?demo=1`) via 3199 | **PARTIAL** | – | all 200, 0 console errors (headless Chrome). Amma page shows this run's conversations (6:20, 6:24, 6:27) but row titles are raw tool text: **'Open_ride {"app": "uber", "drop_query": "Peddamma…'** and **'Played … on YouTube (ok) \| ref {"video_id": …, "url": …}'**. English under Hindi: `POST /v1/translate` 200 in 1.3 s |
| 9b | Memory graph + replay data, Experts ask, chat ask | **PASS** | – | `memory/graph` 200 (47 KB, 9 ms); `context-traces` lists this run's questions (1-14 ms each); `POST /experts/health/ask` 200 in 1.5 s, cited, risk safe; `POST /users/amma/ask` (asker siddarth) 200 in 1.4 s: 'Amma took Amlodipine and EUREPA at 8:00 AM. She has not taken Metformin yet; it is due at 9:00 PM.' |
| – | WhatsApp drive to the send gate | not run | – | needs a हाँ to Maga's first question on Sid's real WhatsApp; held back (see bug 1) |

## Bugs and findings (most demo-critical first)

1. **WhatsApp (brain, `server/brain/brain.py`, LLM turn):** Maga asks 'क्या मैं हरी बेटा को व्हाट्सऐप पर लिख दूँ…?' before
   it opens WhatsApp, as a plain `say` (no confirm card, so with TAP_ONLY she must tap the orb to answer). The demo panel
   (`web/components/demo-flow.tsx`) says 'Maga drives WhatsApp and waits for her हाँ', so on stage the order is: question,
   हाँ, then the drive. Whether a second gate stops before the Send tap (`server/brain/screen.py:18` lists `send`) was **not
   verified on the phone**. Lead: decide whether to run the drive with a हाँ behind the Send-blocking proxy, on a test chat.
2. **Family-ride Stop line (backend, `server/api/tasks.py:263`):** a cancelled family task announces
   `s.fixed("cancelled", "ठीक है, मैंने रोक दिया।")` → she hears 'ठीक है माँ, मैंने रोक दिया।' ('I stopped it'). The
   '…सिद्धार्थ ने गाड़ी रोक दी है।' line exists only for her voice rides (`stop_voice_ride`, tasks.py:83). Reuse it in the
   CancelledError branch when `tid in CANCELLED` and the task is a ride.
3. **Raw tool text on the son's Amma page (backend episode writer + `web/lib/maga.tsx:206 actionWords`):** the episode lines
   are `Action: open_ride {"app": "uber", "drop_query": "Peddamma… (ok)` and
   `Action: played '…' on YouTube (ok) | ref {"video_id": …, "url": …}`. `actionWords` has no rule for `open_ride`, and its
   `(ok)` strip is anchored at the end, so the `| ref {…}` tail survives. Both show as row titles in 'Maga did today'
   (screenshot: Amma page 6:24 PM and 6:20 PM rows).
4. **Episodes merge unrelated turns (`web/app/day.tsx rowsOf`):** the 18:24 episode holds her WhatsApp exchange plus the son's
   ride, titled by the ride; the 18:27 episode holds camera + **fall** + medicine questions, titled 'Took a photo (What is
   this? Is this medicine?)'. The fall alert (id 72, critical) gets no row of its own (alerts within 15 min of an episode are
   dropped) and no timeline marker. The hero leads with the 6:17 scam, not the 6:24 fall.
5. **Context engine exception (context, `server/context/engine.py:780`):** one `context retrieve failed … KeyError: 'profile'`
   in `server/data/backend.log` (line 96-115), between the 18:18 Priya test-message and the 18:20 proxy reconnect. The only
   turn in that window with no context-trace is 'आवाज़ बढ़ाओ' (unverified which turn). The turn itself still worked.
6. **Minor wording:** 'ठीक है माँ, मैंने रोक दिया।' after declining a dose-log offer (8b); 'आवाज़ बढ़ा दी' at volume 25/25;
   the emergency opener is still 'घरवालों को खबर कर दी गई है' before any comfort (r3 tone list).

## Demo-state notes for Sid

- Alerts 71 (scam, critical) and 72 (fall, critical) from this run are **unacked**: Amma's card reads 'Needs you' and the brief
  says she fell at 6:24 PM. Ack them before the pitch if the dashboard should start calm.
- Her conversations from this run are now in her memory and the brief (scam, bhajan, WhatsApp no, ride stopped, fall).
- The phone is back on `adb reverse tcp:8700 tcp:8700`; backend log `WebSocket /v1/session?tenant=maga&user=amma [accepted]`
  after the switch; the recording proxy is stopped. Maga is in front.
