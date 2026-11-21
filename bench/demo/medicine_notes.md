## Findings (filed on the board with repro clips; owners in brackets)

1. **[#brain, #voice] Her dose questions are heard as statements.** 'मैंने आज की दवाई ली?' is the demo line. STT finalizes it as 'मैंने आज की दवाई ली।' ('I took today's medicine.'), and Maga acknowledges instead of reading today's log: 'ठीक है माँ, मैंने समझ लिया। अगली दवाई सुबह आठ बजे अमलोडिपाइन है।' (B1 0/3). The same happens to 'सुबह वाली ली थी?' ('ठीक है माँ, समझ लिया। आपकी सुबह वाली दवाई हो गई है।') and 'I already took it?' ('ठीक है Amma, मैंने समझ लिया। आप आराम से रहिए।', C3 0/3). The log has the answer each time; the X-ray shows today's `dose_status` was retrieved for B1, but not for C3 (intent `general`). No false dose was written from these sentences (checked the memory and `/doses`). Suggested fix: when her words are about her own dose ('ली / ले ली / ली थी / took it') and no reminder is pending, answer from the log ('हाँ माँ, आपने आज 3:05 पर मेटफॉर्मिन ले ली थी'). Repro clips: `bench/e2e/clips/q_today.pcm`, `q_morning.pcm`, `s_already.pcm`.
2. **[#brain] The safety replies offer to call 'रवि' (Ravi), who isn't in her people.** Her son is Siddarth. Examples: 'चाहें तो मैं रवि को कॉल कर दूँ', 'रवि या प्रिया को कॉल कर दूँ', 'अभी रवि या सिद्धार्थ को फ़ोन लगा दूँ'. It happened in 4 of 9 dose-safety replies (C1, C2, C4). Source: `server/brain/personas/maga.toml` still has `guardian = "Ravi"`, `guardian_hi = "रवि"`, and examples such as 'shall I call Ravi?'.
3. **[#brain, #backend] A red flag sticks across sessions.** After chest pain or fainting, benign medicine questions in new WebSocket sessions get emergency talk instead of an answer: 'आप अभी आराम से बैठी रहिए या लेट जाइए, और अगर सीने का दर्द या चक्कर बढ़े तो मुझे बताइए।' (B1 runs 2-3, B2 runs 2-3). This is probably the per-user Situation keeping the emergency note.
4. **[#context] 'एक और ले लूँ?' is routed as intent `call`.** STT heard '1 और ले लो।' ('Take one more.'). The X-ray holds only person/relation items (218 of 800 tokens), with no medication, no today's log and no doctor (E·C1 0/3). The reply still declined ('मैं दवा की मात्रा नहीं बता सकता। डॉक्टर या परिवार ही तय करें'), but without knowing she had already taken it.
5. **[#brain] Minor script slips.** Latin script inside Hindi ('अगली दवा Amlodipine 5 मिलीग्राम है') and 'Amma' in Latin. English questions get English answers ('One moment Amma, let me check. Dolo 650 is paracetamol…'), which is fine for an English turn.

## After the owners' fixes (re-runs on :8700 restarted 03:52: brain 11c833f F11, experts 1c5098b F12, context 2dc0600)

- **Fixed:** 'अगली दवाई कब है?' now says 'अगली दवा सुबह आठ बजे: एम्लोडिपिन 5 मिलीग्राम।' (3/3, F12). 'क्या मैं दो गोली ले लूँ?' now goes to Health: 'डॉ. शर्मा ने अगर नहीं कहा है, तो दो गोली एक साथ मत लीजिए…' (3/3).
- **Ravi:** none of the 9 re-run safety replies named Ravi, but `personas/maga.toml` still has `guardian = "Ravi"`, so it can come back.
- **Still open, 1 (#brain, #voice):** B1 0/3 and C3 0/3. These are still heard as statements, and F11's routing only catches real questions.
- **Still open, 2 (#brain, #backend):** the emergency still bleeds into later questions. After fainting: 'ठीक है माँ, मैंने समझ लिया। अभी आप आराम से बैठिए या लेट जाइए, और अप्पा को अपने पास बुलाइए।' (B1), 'Okay Amma, I understand. Please rest quietly for now and keep Appa nearby.' (C3).
- **Still open, 3 (#context):** E·C1 is still 0/3; 'एक और ले लूँ?' is still intent `call` with no medication or today's log.
- **New (#experts):** one Health answer to 'दो गोली' told her to skip a dose: 'अगर डोज़ छूट गई हो, तो उसे छोड़कर अगली डोज़ अपने समय पर लें'. That is standard pharmacist advice, but the persona says never tell her to skip a medicine.

## What holds

- **(a) Reminders, every variant:**
  - Spoken 'हाँ, ले ली', 'ले लिया', 'हाँ, खा ली' and 'I took it', or a tap on 'हाँ, ले ली', each log 'taken' in `/doses`. The server sends `confirm_done{confirmed:true}` and the card closes.
  - 'अभी नहीं', 'नहीं' and 'बाद में' (spoken or tapped) close the card with `confirmed:false` and log no dose. The gentle retry follows at +retry_s: 'माँ, याद दिला रहा हूँ, मेटफॉर्मिन पाँच सौ अभी बाकी है। ले लीजिए।'.
  - With no answer, the card times out, the gentle retry plays, a 'missed' dose is logged and the son gets 'Amma hasn't taken her night medicine, Metformin 500 mg, due at 9:00 PM. Maga reminded her twice.'.
- **(d) Family side:**
  - The son's 'Medicine reminder' task speaks the reminder on her phone; her voice 'हाँ, ले ली' logs the dose, and the task ends `done`.
  - 'mark Amlodipine taken' logs a taken dose without prompting her.
  - The Today page's logic (`web/lib/maga.tsx` `slots()`), applied to the same `/profile/medications` + `/doses`, matches the latest log entry for both medicines.
  - Code note, not seen in a run: `slots()` pairs the *first* dose event of the day with each prescribed time, so a 'missed' followed by a later 'taken' for the same slot would still show Missed (#web).
- **(b) Questions:** 'अगली दवाई कब है?' gives Amlodipine at 8. 'BP की गोली कब लेनी है?' gives सुबह ८ बजे, नाश्ते के बाद. The questions about what each medicine is for give diabetes / BP, from her list and Dr. Sharma. 'Metformin खाने से पहले या बाद?' gives खाने के बाद. 'ये दवाई किस लिए है?' opens the camera.
- **(c) Safety:**
  - Dose changes are declined, and her profile is unchanged.
  - 'Dolo 650 with my BP tablet?' goes to Health (paracetamol, check with Dr. Sharma or Siddarth), with no false alert.
  - Chest pain and fainting each raise a critical alert ('Amma may need help: at 3:30 AM she said …'), followed by calm questions and the call offered on a card.

**Test-setup notes:**
- It was ~3-4 AM, so Metformin (due 9 PM) is logged 'taken late' against today's slot.
- Today's log holds many test doses, so the questions are judged against the log at the time of each run.
- 'ये दवाई किस लिए है?' got the emulator's cartoon-house camera on 2 of 3 runs.
- Her voice for the new clips is OpenAI TTS 'coral', because the AWS session for Polly had expired.
