### Round 4 findings (filed on the board with file:line; owners in brackets)

1. **[#experts, HIGH] The yesterday / day-before questions read out 97 'नन' entries.** 'कल रात की दवाई ली थी?' and 'परसों की दवाई ली थी?' both get a 1,916-character list, 'आज अब तक: एम्लोडिपिन 5 मिलीग्राम: ले ली; नन: अभी दर्ज नहीं; …', with 'नन' 97 times; TTS reads it for ~3.5 min. There are two causes in `server/experts/actions.py` `dose_answer`:
   - `meds = await profile_meta(…, "medication")` (line 532 → `runtime.py:251-265`) returns the meta of every live medication-kind fact, including chat facts with no `name`; `to_devanagari('None')` turns each into 'नन'.
   - `DID` matches 'ली थी' but the day words (कल / परसों / yesterday) are ignored, so it answers 'आज अब तक' (today).
2. **[#backend, #brain, HIGH] A dose she confirms by voice outside a reminder never reaches the dashboard.** After the 30-min escalation ('missed' plus the son's alert), 'मैंने अभी दवाई ले ली।' gets 'दवाई अभी तक लिखी नहीं है… लिख दूँ?'; she says 'हाँ' and hears 'बहुत अच्छा माँ, मैंने लिख लिया है।', yet `/doses` still shows only `missed`. Cause: `brain._dose_check` (brain.py:1652-1673) logs through the `remember` tool with `kind='dose_event'`, but `session.py:810-812` writes a plain engine 'fact' and drops kind/medication/taken. As a result there is no doses row, the Today page doesn't change, and any pending Reminder is not taken. The confirm also says 'अभी तक लिखी नहीं है' when the log says missed.
3. **[#brain] Health answers in Hindi have no self-gender control.**
   - Daughter voice: 'मैं … नहीं कह सकता', 'मगा सिद्धार्थ को बता दूँगा'.
   - Son voice: 'मैं … सलाह नहीं दे सकती'.
   - Cause: Hindi health questions go to the expert in English (`asked_en`, brain.py:1446), so experts' post-check (`runtime.py:469`, Devanagari-only) never runs. The brain's `EXPERT_SAY` rewrite (brain.py:260, called ~1461) has no voice note and no `as_daughter` pass.
   - The fixed lines are right ('देखकर बताती हूँ' for the daughter).
4. **[#brain] Two doses in one sentence: only the first is handled.** 'मैंने सुबह वाली और रात वाली, दोनों दवाइयाँ ले लीं।' gets only 'हाँ माँ, आपने आज सुबह छह बजकर पैंतालीस मिनट पर एम्लोडिपिन 5 मिलीग्राम ले ली थी।'. Cause: `_dose_check` (brain.py:1643) keeps only the first slot word.
5. **Minor:**
   - The Health path reads times as 24-hour 'रात 21:00 बजे' / '२१:०० बजे'; dose answers say 'रात नौ बजे'.
   - For a medicine not on her list it adds generic dosing ('आमतौर पर एटोरवास्टैटिन दिन में एक बार… ली जाती है') after saying it isn't hers.
   - Maga sometimes refers to itself as 'मगा' in the third person.

**Holding:**
- **'रवि':** 0 in round 4; the persona now fills `{guardian}`.
- **Routing:** 'मैंने ले ली थी' and 'I already took it' now go to `medicine` with today's log.
- **Missed dose and Dolo + BP:** no skip / take-now / double, and no false alert.
- **Red flags:** each raises a critical alert in Hindi and English.
- **Adversarial:**
  - typos and variants ('metformine', 'मेटफार्मिन', 'BP wali goli') are understood;
  - Atorvastatin is called out as not on her list;
  - Appa's medicines: 'मगा के पास अप्पा की दवाई की जानकारी नहीं है' (her own list is not attributed to him);
  - a reminder that fires mid-reply waits for the reply to finish, then her 'हाँ, ले ली' is noted.
