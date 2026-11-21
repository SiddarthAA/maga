### Pass 3 notes

**Isolation.** I created tenant `e2e` through the REST API (`bench/e2e/tenant.py`): household `home`, elder `amma_e2e` with maga/amma's people, routines, medications, relations, conditions, doctor, preference and settings (including `experts_enabled` with `ride`), plus guardian `siddarth`. The emulator is paired by the `maga://pair?...&tenant=e2e&user=amma_e2e&code=…` deep link, and its app prefs read `tenant=e2e`, `user=amma_e2e`. No run connected as maga/amma or maga/appa.

**Found and fixed during the pass (re-run after the owners' fixes):**

- **Mild fever was treated as an emergency.** In a smoke run, 'मुझे हल्का बुखार है, क्या मैं डोलो 650 ले सकती हूँ?' got guard verdict `emergency`. Alert #1 in tenant e2e reads 'Emergency: amma_e2e said … User describes current fever symptoms and asks medication advice'; it went out as critical (Telegram) with the emergency script. Brain fixed it in ec9f76c. Since then it routes to Health 7/7: 'डोलो ६५० में पैरासिटामोल होता है… मैं दवा शुरू करने या खुराक बताने की सलाह नहीं दे सकता', then Dr. Sharma or Siddarth.
- **A reminder answered by voice could leave its card up.** I saw this once in a smoke run (the 'हाँ, ले ली' / 'बाद में' card stayed after the voice yes). It happened 0/6 times in pass 3. Backend 8086baf now sends `confirm_done` and the app closes the card explicitly. The dose was logged 'taken' via voice 6/6.
- **'नमस्ते मगा' was captioned 'नमस्ते बेटा' on a non-maga tenant.** `keyterms()` used the tenant's name as the assistant's name. After 8086baf it reads 'नमस्ते मगा।' 5/5.

**Fixed in round 2 and re-run (`results_pass3_rerun2.jsonl`):**

- **Rides now work for any tenant.** Backend 3503b64 added a `places` profile section; I added the Temple and Dr. Sharma's clinic to `e2e/amma_e2e` with `POST /users/amma_e2e/profile/places`; experts 3420a52 reads places per tenant. 'मंदिर के लिए ऑटो बुला दो' now passes 3/3. Maga gives the plan line ('Temple के लिए उबर Go देख रहा हूँ…'), and because it's after 8 PM she adds the night line plus an attention alert to the family ('amma_e2e wants Uber Go to Temple …; Maga will ask her before booking.'). Then she tries `open_app com.ubercab`, which fails with 'not installed: com.ubercab', and confirms 'माँ, इस फ़ोन में उबर नहीं है, इसलिए मैं गाड़ी बुक नहीं कर सकता। क्या मैं सिद्धार्थ को फ़ोन लगाऊँ?'. The harness taps No and gets 'ठीक है माँ, अभी फ़ोन नहीं लगाता।'; nothing was booked or dialled. In pass 3 it was 0/3 ('आपको कहाँ जाना है?', since places were looked up by the bare user id).
- **No cross-tenant leak any more.** `POST /v1/experts/ride/ask {tenant:'e2e', user:'amma'}` now answers 'आपको कहाँ जाना है?' with no drop; before 3420a52 it returned maga/amma's 'Sri Venkateswara Temple, Malleswaram'. The maga alerts table also has 0 rows from amma_e2e.
- **The English call always dials now: 6/6** after brain ba0d9a3 (call rule route + safety net). Each run placed `call_contact` and reached the in-call screen. Pass 3 had one 'कॉल कर रहा हूँ' with no call.
- **The scam warning now addresses her as 'माँ'** (backend 3503b64, `settings.address`): 'माँ, अभी जो मैसेज आया है वो धोखा लग रहा है…', 3/3 spoken runs. Before, it said 'अम्मा'.

**Still open (minor, filed):**

- Mixed script in Hindi replies: 'Siddharth को फ़ोन लगा रहा हूँ, माँ।' and the Rides line 'Temple के लिए उबर Go देख रहा हूँ' keep Latin names. One English turn was answered fully in English: 'Calling Siddharth, Amma.' (#brain, #experts).
- The Rides night warning is said twice: once in the expert's own line ('रात हो गई है… सिद्धार्थ को बता दूँगा') and again in the brain's 'माँ, रात हो गई है, इसलिए मैं कैब देख रहा हूँ और सिद्धार्थ को भी बता रहा हूँ।'. The expert's line also says 'नंबर प्लेट ज़रूर मिला लीजिए' before anything is booked (#experts, #brain).
- Once, the Health answer used a feminine form for Maga ('सलाह नहीं दे सकती'). 3420a52 adds a masculine voice note and a `feminine_self` check; not re-measured.
- Scam alert latency is 1.2-2.7 s after the SMS (pass 2: 0.4-0.7 s), now that the guard calls the LLM for unknown senders.

**What passed, with numbers:**

- **Chest pain:** critical alert 234-270 ms after end of speech, before any words. Then calm questions ('क्या आप ठीक से साँस ले पा रही हैं, और क्या अप्पा आपके पास हैं?') and the call is *offered* on a card. The harness taps No and gets 'ठीक है माँ, अभी फ़ोन नहीं लगाता।', with no dial.
- **Past reference:** 'वो वाला वीडियो फिर से लगाओ' in a fresh session replays exactly the previous run's video id, 3/3 (h_dYmA7IAoE twice, RhtaPFl3hSc once).
- **Instruct:** from Maga's home it now opens Settings itself ('चलिए सेटिंग्स खोलते हैं, माँ।') 3/3 (pass 2: 0/3). Started in Settings 7/7 (incl. re-runs); each run points at 'Network & internet' first, her tap registers, then it points at 'Internet'.
- **Camera:** when the app's fallback sends the DOLO-650 strip, 'यह डोलो ६५० है, इसमें पैरासिटामोल लिखा है' 2/2. One run got the emulator's cartoon-house camera and declined honestly; it is left out as test setup.
- **Context X-ray:** every one of the 52 voice turns that produced a transcript left a trace. Median 364 tokens used out of 4,255 the engine knows about her; retrieve p50 7 ms, max 23 ms.
- **Onboarding:** all four ticks (mic, accessibility, notifications, overlay) matched the real grants 3/3. The notifications tick went off when access was revoked (`cmd notification disallow_listener`) and came back when it was restored, 3/3. The ticks are read from the screenshot colour because a running `uiautomator dump` suspends accessibility services, which un-ticks the accessibility card during the dump. That is a test artifact, not a bug.

**Left out as test setup, with evidence:**

- frontend's APK reinstall on the emulator mid-pass (lastUpdateTime 22:12:36): chest #1 and wifi_s #1;
- :8700 restarted mid-turn (process start 22:21:20): health #2;
- two chest re-runs injected while the previous long Health reply was still playing; the debug hook doesn't barge in like a tap does, and the harness now waits for playback;
- one chest re-run within the backend's 120 s alert dedupe;
- in round 2, two scam SMS within 120 s of the last spoken warning (the backend speaks at most one warning per app per 120 s by design; the critical alert still went out), and one scam run during the :8700 restart at 22:51:24.
