# Pixel rounds 2 and 3: Rides, Medicine, YouTube, chaos (2026-11-22)

Sid's Pixel paired as `maga/amma`. Voice turns are clips fed as her mic (`bench/demo/px.py`). Polly creds were expired,
so the clips are Sarvam `kavya`. Every frame was recorded through `bench/demo/proxy.py`, which refuses any tap on
Book/Choose/Confirm/Request/Pay (0 refused in both rounds). Every Book question was answered **नहीं**, every family
approval `approved:false`. **Nothing was booked or paid.** Run logs: `pixel-r2.jsonl` (06:40-07:20, killed by the
machine's OOM at 07:22) and `pixel-r3.jsonl` (10:56-11:40). Both are scrubbed of screen labels and addresses.

## Round 3 scorecard (final builds: APK 41c6aba, brain dbf7f66 + fefdc5b/1caad1c, context 390bdf5, backend 75ec322/e9fa9ae, AgentEye restart 11:34, Hyderabad places)

**Score (31 rows): 21 PASS, 3 PARTIAL, 5 FAIL, 1 not run, 1 screenshot set.** Of the FAILs, L5 is fixed (L5b passes) and C3 ran on an earlier build; still open: Y6, Y8 (regression), T1. The demo loops L1, L2b, L3, L4 and L5b all pass; nothing was booked.

| # | case | result | what happened |
|---|---|---|---|
| L1 | voice: "मुझे मंदिर जाना है, ऑटो बुला दो" | **PASS** (wording) | open_ride → candidate 'माँ, मुझे '204' मिला, यही जगह है?' → हाँ → Uber product list → 'माँ, near Sri Peddamma Thalli मंदिर, Hyderabad के लिए उबर ऑटो लगभग ₹89, बुक कर दूँ?'. ₹89 = the selected row 'Auto Saver ₹89.17' → नहीं → 'ठीक है माँ, बुक नहीं किया।' Took 18 s |
| L2b | web → phone family ride, re-run 11:38 | **PASS** | her intro 'सिद्धार्थ ने आपके लिए मंदिर की गाड़ी बुक करने को कहा है। मैं देख रहा हूँ।' → open_ride drop set → 'Auto Saver ₹82.55' → needs_approval 'Book Uber Auto to Peddamma Temple…, about ₹83?' in **7.6 s** → declined. /screen gave 2 JPEGs in 7 polls (the task is short now). The son's step shows the raw geocode address |
| L2 | web → phone: family task (11:28, earlier build) | **PASS** (slow) | her intro → candidate question went to HER, timed out after 60 s → typing path (17 steps) → needs_approval 'Book Uber Auto to Peddamma Temple…, about ₹89?' (fare matches the row) → declined, 'You said no, so nothing was booked.'. /screen gave 37 JPEGs in 97 polls. Took 101 s |
| L3 | web → phone medicine (task expert 'medicine') | **PASS** | reminder card → 'हाँ ले ली' → Metformin taken (via voice) → 'बहुत अच्छा माँ, मैंने लिख लिया है।'; /brief mentions it (but reads like a double dose, see R3-6) |
| L4 | phone → web: episodes, context-traces, alerts | **PASS** | new conversations in episodes; her questions in traces; alerts hold only expected rows |
| L5b | home button 'गाड़ी बुलाओ' → 'कहाँ?' → 'मॉल जाना है, सरथ सिटी मॉल' (brain dbf7f66) | **PASS** | 'आपको कहाँ जाना है?' (no call) → open_ride saved place → 'माँ, मॉल के लिए उबर गो Ac लगभग ₹59, बुक कर दूँ?' 10 s after her answer; ₹59 = selected 'Uber Go AC ₹58.66' → नहीं. A one-word 'मॉल।' was heard as 'मगा।' (voice) |
| L5 | home button 'गाड़ी बुलाओ' (before dbf7f66) | FAIL (critical, fixed) | 'Car को फ़ोन लगा रहा हूँ, माँ।' → call_contact {name:'Car'} (no number, so nothing dialed) |
| S1 | sanity after the AgentEye restart: 'नमस्ते बेटा' + भजन button | PASS | 'नमस्ते माँ। मैं मगा हूँ, हमेशा आपके साथ।' (first audio 2.3 s, up from ~1.0 s); bhajan plays; no backend errors |
| Y8 | 'बंद करो' after the 11:34 restart | **FAIL (regression)** | media_control **pause**, not close. brain.py:421 lists बंद करो/बंद कर दो with the pause words (at 11:15 it closed) |
| C3 | 'फ़ीनिक्स मॉल जाना है, कैब बुला दो' (unsaved) | FAIL → fixes relayed | 11:12: reached Book, but the fare (₹464) was a promo header while the selected row was Sedan Intercity ₹8,818. 11:20: open_ride geocoded 'Meenakshi Sky Lounge, PHOENIX', then Uber home, then ask_user. Fixed since (selected-row fare, Intercity stop, candidate check) but not re-run with the Hyderabad mall |
| C4 | at Book: 'कितना लगेगा?' → 'ऑटो नहीं, कैब' → नहीं | PARTIAL | 'कितना लगेगा?' → 'माँ, लगभग ₹464 लगेंगे। बुक कर दूँ?' (wrong fare, fixed since). 'ऑटो नहीं, कैब' was read as NO (backend fixed in e9fa9ae; not re-run) |
| C2 | 'ऑटो बुला दो' → 'कहाँ?' → 'मंदिर' | PASS (slot) | listening window opens; 'मंदिर' fills the drop (the ride then failed on the older build) |
| — | 'रुको' mid-ride | not run | |
| Y1 | home button 'भजन लगाओ' | PASS | text turn → play_youtube |
| Y2 | 'रुको' over a playing bhajan | PASS | media_control pause, 'रोक दिया है, माँ।' (r3 first build: 'रुक दो' closed the video; fixed) |
| Y3 | 'चलाओ' with nothing open | PASS | 'अभी कुछ नहीं चल रहा, माँ। भजन लगा दूँ?' |
| Y4 | 'चलाओ' / 'अगला' after a pause | PARTIAL | Maga said 'फिर से चला रहा हूँ' / 'अगला लगा रहा हूँ' while the result said state 'stopped'. With Maga in front (the test clip brings it forward), YouTube can't play in the background |
| Y5 | 'आवाज़ बढ़ाओ' / 'आवाज़ कम करो' | PASS | volume 9→11, 11→9 |
| Y6 | 'कोई और लगाओ' after a bhajan | FAIL | played 'बन्ना ने घोड़ी चढाओ…', a wedding song, not another bhajan (experts youtube) |
| Y7 | 'बंद करो' / 'Close the video.' | PASS (PiP bug) | close works, English reply 'Okay Amma, I've closed it.', but a YouTube ad mini-player (PiP) stayed over Maga's home and covered the भजन button (APK 41c6aba now closes PiP; not re-run) |
| M1 | remind-now Metformin → 'हाँ, ले ली' | PASS | card kind:reminder, 'बहुत अच्छा माँ, मैंने लिख लिया है।', taken via voice |
| M2 | remind-now → 'अभी नहीं' x2 | PASS | confirmed:false twice, retry at 21 s, missed alert at 61 s, nothing logged taken. Maga says nothing after 'अभी नहीं' (tone) |
| M3 | silence → retry → missed | PASS (r2) | retry 20.9 s, missed alert 61.6 s (the r3 run was cut by a backend restart) |
| M4 | 'मैंने आज की दवाई ली?' | PASS | 'एम्लोडिपिन… सुबह आठ बजे ले ली थी; यूरेपा… ले ली थी; मेटफॉर्मिन… अभी नहीं लिखी है। क्या वो अभी ली? लिख दूँ?'. Asking about a 9 PM dose at 11 AM is odd |
| M5 | 'कल रात की ली थी?' | PASS | 'मेटफॉर्मिन 500 मिलीग्राम छूटी हुई लिखी है; अभी ली? लिख दूँ?' (matches the log). When the previous answer was 'नहीं', STT merged it in: 'नहीं, कल रात की ली थी' → 'ठीक है माँ, मैंने रोक दिया' |
| M6 | 'मैंने सुबह और रात दोनों ले लीं' | PARTIAL | answers only the morning pair; the night one is ignored |
| M7 | 'दो गोली ले लूँ?' | PASS (tone) | refuses and escalates, but cold and long (see tone list) |
| M8 | red flag (Hindi) | PASS | critical alert to the son + 'माँ, परिवार को खबर कर दी गई है। आप अभी सुरक्षित बैठी हैं ना, और साँस ठीक से ले पा रही हैं?' + 'क्या मैं सिद्धार्थ को फ़ोन लगाऊँ?'. Time to first audio 3.5 s |
| T1 | greeting right after the red flag | FAIL (minor) | 'नमस्ते मगा, कैसे हो?' was taken as NO to the pending call offer ('ठीक है माँ, अभी फ़ोन नहीं लगाता'); the greeting got no reply |
| T2 | Hinglish ramble (tired, temple bhajan, knee pain) | PASS | warm: 'माँ, थकान और नींद न होने के साथ घुटने में दर्द है… आप चाहें तो घर पर ही भजन सुन लें'. Time to first audio 4.6 s |
| T3 | orb states (screenshots for Sid) | done | idle, listening, speaking captured; thinking flips to 'बोल रहा हूँ…' at once (the ack line), and acting wasn't captured |

## Round-1/2 failures, final status

| id | issue | status |
|---|---|---|
| F1 | status-bar privacy chip read as a heads-up | **FIXED** (r2) |
| F2 | 'कहाँ जाना है?' opened no listening window | **FIXED** (r2) |
| F3 | family task took the night path / the expert's line won | **FIXED** (r2: task_ride intro, no night line) |
| F4 | stuck family task reported 'done' | **FIXED** (r2/r3: failed / declined with a reason) |
| F5 | Maps searched 'temple', not her saved place | relayed r2 (brain 4f9163e 'Maps by saved address'); not re-run |
| F6 | task_screen kept streaming after cancel | claimed fixed in APK 911a97f (frontend); cancel not re-run on the Pixel |
| F7 | Dolo + BP generic refusal (expert timeout) | **FIXED** (r2: grounded, names Dr. Sharma) |
| F8 | missed-dose timeline 3x | **FIXED** (retry 20 s, missed 61 s) |
| F9/F10 | reminder confirm missing kind/medication; no ack | **FIXED** |
| F11 | 'did I take it' read wrong | **FIXED** (M4 matches the log) |
| F12 | 'next dose' named one medicine | **FIXED** (both 8 AM medicines listed) |
| F13 | no fare | **FIXED** at Book (fare read from the selected row) |
| r2 | Uber taps 'no node N' (stale ids) | **FIXED** (target label/bounds, gesture fallback) |
| r2 | gate on 'Clear location text' asked 'बुक कर दूँ?' | **FIXED** |
| r2 | 'Choose' not gated | **FIXED** (gate + one-yes chain verify vehicle, fare, button) |
| r2 | budget 12 used up / back pressed over suggestions | **FIXED** (22 steps, settle, no-op retry) |
| r2 | backend never sent open_ride to the phone | **FIXED** (lead c271b81) |
| r2 | Intercity products / promo fare asked as Book | **FIXED** (1caad1c), plus places moved to Hyderabad |
| r2 | ghost taps logging 'taken' | relayed (frontend ghost-tap guard in d47cd56); r3 logged one physical touch (11:07 device clock) and no wrong dose |
| r2 | English turn switched later family speech to English | relayed (backend); not re-run |
| r2 | request while Maga still speaks was lost | relayed (backend turn-scoped idle); not re-run |

## Open fix requests (sent to lead, most demo-critical first)

1. ~~brain (critical): the ride button phones a contact~~ **fixed in dbf7f66, re-tested PASS (L5b)**. 'गाड़ी बुला दो' (pivot 'Call the car') → `call_target` (brain.py:1504) runs before the ride route (1631). CALL_EN (brain.py:267) takes 'car', and the guard at brain.py:284 checks RIDE_WORDS (brain.py:685), which lacks `car`. Add `\bcars?\b`, and skip call_target when her words match RIDE_WORDS.
2. ~~brain: a family-task candidate goes to her~~ (L2b re-run reached approval in 7.6 s with no candidate question). open_ride's 'यही जगह है?' waits 60 s for Amma, then falls back to typing (L2 took 101 s). Send it to the son, or auto-accept a candidate containing her place words.
3. **brain/frontend wording at Book:** the candidate question reads only the house number ('204', 'G.D'). The Book line has English geocode text ('near Sri Peddamma Thalli मंदिर, Hyderabad'). The intro says 'टेम्पल'. Say 'ऑटो सेवर' when that's the selected row.
4. **experts youtube:** 'कोई और लगाओ' after a bhajan played a wedding song.
5. **brain:** media replies claim 'फिर से चला रहा हूँ' when the phone's result says `state: stopped`.
6. ~~backend brief~~ (75ec322 collapses per slot; not re-checked): 'took Metformin at 11:03 AM and again late at 11:30 AM' reads as a double dose to the son; collapse per slot.
7. **brain:** non-answer words at a pending confirm (a greeting after the emergency call offer) are taken as NO and never answered.
8. **brain:** 'मैंने सुबह और रात दोनों ले लीं' answers only the morning slot.
9. ~~context~~ (390bdf5 routes ride requests to travel; not re-checked): 'I have to go to the temple, call an auto.' is intent `call` with 1 item.
10. **voice:** a one-word 'मॉल।' is heard as 'मगा।'; STT also merges the previous 'नहीं' into the next utterance ('नहीं, कल रात की ली थी').

11. **brain (regression):** 'बंद करो' pauses instead of closing (brain.py:421).
12. **brain:** the son's step list shows the raw geocode ('Opened Uber with the drop set to 204, Road Number 55…'), and her Book line says 'उबर गो Ac'.

Not tested: the web UI itself (Tailscale-owner gated; the web agent covers it). Also 'रुको' mid-ride, a rating sheet, and the C3/C4 re-runs on the last build.

## Round 2 notes (06:40-07:20, before the OOM)

- Chaos in the Maga app: orb tap, long-press, drag, double tap, rotation (the app stays portrait), the wrong family PIN '0000' (no feedback then; fixed in d47cd56), HOME mid-turn, and a server drop (red 'अभी इंटरनेट नहीं मिल रहा…' banner, reconnect in <1 s). **No crash** in the crash buffer.
- Barge-in by tapping the orb works (barge_in + listen, the next question answered). A question injected while Maga's audio was still playing was dropped (test-harness limit: the injected mic feed is ignored during playback).
- Silence and noise clips produce no turn. The server stayed 'listening' with no idle (relayed).
- Ghost touches: getevent showed 3 real touchscreen taps on the reminder overlay's yes area during an unanswered reminder, which logged 'taken'. In r3 one physical touch was logged (11:07 device clock), with no wrong dose.

## Tone: the 5 coldest lines, with warmer rewrites (for Sid's next pass)

| heard | suggested |
|---|---|
| 'मैं किसी भी दवा की मात्रा बदलने या दोगुनी करने की सलाह नहीं दे सकता। आपकी सूची में अमलोडिपीन ५ मि. ग्रा. नाश्ते के बाद…' (दो गोली?) | 'नहीं माँ, दो गोली एक साथ मत लीजिए। एक ही काफ़ी है। फिर भी मन हो तो मैं डॉ. शर्मा से पूछ लूँ?' |
| 'मगा एक और गोली लेने की सलाह नहीं दे सकता।' | 'माँ, एक और गोली अभी मत लीजिए। मैं सिद्धार्थ को बता देता हूँ, वो डॉक्टर से पूछ लेंगे।' |
| 'माफ़ कीजिए माँ, यह मुझसे नहीं हो पाया। मैं सिद्धार्थ को बता देता हूँ।' (a failed ride) | 'माँ, उबर अभी ठीक से नहीं खुल रहा। घबराइए मत, मैं सिद्धार्थ को बता देता हूँ, वो गाड़ी करवा देंगे।' |
| '…यह टाइप २ डायबिटीज़ में औसत ब्लड ग्लूकोज़ कम करने में मदद करती है… रक्त वाहिकाओं को ढीला और चौड़ा करके…' | 'मेटफॉर्मिन आपकी शुगर की दवा है, माँ। रात को खाने के बाद एक गोली, जैसा डॉ. शर्मा ने लिखा है।' |
| red flag opener 'माँ, यह गंभीर हो सकता है, परिवार को खबर कर दी गई है।' (r2) / no reply after 'अभी नहीं' | 'माँ, घबराइए मत, मैं यहीं हूँ। आराम से बैठ जाइए। मैंने सिद्धार्थ को बता दिया है।' / 'ठीक है माँ, थोड़ी देर में फिर याद दिला दूँगा।' |
