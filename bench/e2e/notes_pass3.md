### Pass 3 notes

**Isolation.** I created tenant `e2e` through the REST API (`bench/e2e/tenant.py`): household `home`, elder `amma_e2e` with maga/amma's people, routines, medications, relations, conditions, doctor, preference and settings (including `experts_enabled` with `ride`), plus guardian `siddarth`. The emulator is paired by the `maga://pair?...&tenant=e2e&user=amma_e2e&code=…` deep link, and its app prefs read `tenant=e2e`, `user=amma_e2e`. No run connected as maga/amma or maga/appa.

**Found and fixed during the pass (re-run after the owners' fixes):**

- **Mild fever was treated as an emergency.** In a smoke run, 'मुझे हल्का बुखार है, क्या मैं डोलो 650 ले सकती हूँ?' got guard verdict `emergency`. Alert #1 in tenant e2e reads 'Emergency: amma_e2e said … User describes current fever symptoms and asks medication advice'; it went out as critical (Telegram) with the emergency script. Brain fixed it in ec9f76c. Since then it routes to Health 7/7: 'डोलो ६५० में पैरासिटामोल होता है… मैं दवा शुरू करने या खुराक बताने की सलाह नहीं दे सकता', then Dr. Sharma or Siddarth.
- **A reminder answered by voice could leave its card up.** I saw this once in a smoke run (the 'हाँ, ले ली' / 'बाद में' card stayed after the voice yes). It happened 0/6 times in pass 3. Backend 8086baf now sends `confirm_done` and the app closes the card explicitly. The dose was logged 'taken' via voice 6/6.
- **'नमस्ते मगा' was captioned 'नमस्ते बेटा' on a non-maga tenant.** `keyterms()` used the tenant's name as the assistant's name. After 8086baf it reads 'नमस्ते मगा।' 5/5.

**Open (filed on the board):**

- **Rides 0/3 for any elder not called 'amma' or 'appa'.** `experts/actions.py` `places()` falls back to `bench/experts/ride/data/places.json` keyed by the bare user id, ignoring the tenant. REST also has no profile section for kind `place`, so `amma_e2e` has no saved places, and 'मंदिर के लिए ऑटो बुला दो' gets 'आपको कहाँ जाना है? जगह का नाम या पता बता दीजिए' (expert=ride, no `open_app`). The same lookup leaks across tenants: `POST /v1/experts/ride/ask {tenant:'e2e', user:'amma'}` returns maga/amma's temple, 'Sri Venkateswara Temple, Malleswaram'. Owners: #experts, #backend. Because of this, the 'Uber isn't on this phone' path plus the call offer wasn't reached on the emulator.
- **The English call once said it was calling but didn't dial** (1 of 6). 'Please call Siddarth.' (STT 'Please call Siddharth.') got 'मैं सिद्धार्थ को कॉल कर रहा हूँ, Amma.' with no `call_contact` (session s-fd6358e0). The other 5 English runs and 3/3 Hindi runs dialled +91 99999 00001 and reached the in-call screen. Owner: #brain.
- **Minor wording:**
  - The canned scam warning still says 'अम्मा' while `settings.address` is 'माँ' (#backend).
  - English turns answer with a Latin-script 'Amma' inside Hindi (#brain).
  - Once, the Health answer used a feminine form for Maga ('सलाह नहीं दे सकती'), although Maga speaks as the son (#experts/#brain).
- **Scam alert latency went up:** critical alert frame 1.5-2.7 s after `adb emu sms send` (pass 2: 0.4-0.7 s), now that the recalibrated guard calls the LLM for unknown senders.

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
- one chest re-run within the backend's 120 s alert dedupe.
