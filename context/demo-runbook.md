# Demo runbook (recording), cab + medicine

Updated 2026-11-22 ~11:45 IST; ✓ marks a step verified end to end on the Pixel (bench/demo/pixel-r3.md). Pitch order: context/demo.md. Phone: Sid's Pixel = Amma's phone (tenant maga, user amma). Web: https://shawarma.chipmunk-balance.ts.net:10000/

## 0. Reset before recording (lead does this, ~3 min)
1. `kill -- -"$(cat server/data/backend.pid)"; cd server && uv run --env-file ../.env python ../bench/demo/seed_day.py; cd .. && tools/backend`. This gives a clean, believable day: bhajans 6:30, a scam stopped 7:15, morning medicines 8:00, Appa's Aspirin nudge. The X-ray then holds only her questions.
2. Rebuild the web app: `cd web && ./run`.
3. Pixel:
   - Maga open on its home screen; the phone charging, Do Not Disturb on, volume about 70%.
   - Uber signed in, with a payment method you're OK with.
   - Open Uber once and dismiss any rating sheet.
   - Close YouTube.
4. The browser at 1440 px on Home, with the chat closed. The screen recorder is set to capture the phone (scrcpy) and the browser side by side.

## 1. The son's dashboard: what judges see first (~60 s)
| Click | What you say |
|---|---|
| **Home** | "Good morning, Siddarth. One look tells me Amma is doing well and Appa has one thing to check." Point at the medicine rings, the brief (written from her real day), and the glowing day path. |
| Appa's card: **Maga noticed** | "Maga noticed Appa missed or took his Aspirin late twice this week. That's counted from his log, not guessed." |
| **Amma** (rail) | The day path, the medicine rings with the 7-day strip, "Maga did today". Expand the 8:00 AM row: her Hindi, with English under each line. |

## 2. Case 1: the cab, from HER voice (~60 s) ✓ (verified 11:27 and 11:36: the Book question 10–18 s after she names the place; the fare = the selected Uber row)
1. On the phone, tap the orb: **"मुझे मंदिर जाना है, ऑटो बुला दो"**.
2. Maga:
   - opens Uber with Peddamma Temple already set as the drop;
   - picks Auto;
   - asks **"माँ, पेद्दम्मा मंदिर के लिए उबर ऑटो सेवर लगभग ₹89, बुक कर दूँ?"**
   - Also verified: the home button **🚕 गाड़ी बुलाओ** → "कहाँ जाना है?" → say a full phrase, **"मॉल जाना है"** (a bare "मॉल" can be misheard) → "उबर गो एसी लगभग ₹59, बुक कर दूँ?".
3. Say **"हाँ"** for a real booking, or **"नहीं"** for a dry run. On हाँ:
   - Maga taps Choose → Confirm pickup → Request;
   - reads back the number plate and ETA;
   - the son gets the trip on Today and Alerts.
4. **Optional edge cases:**
   - "कितना लगेगा?" → the fare;
   - "ऑटो नहीं, कैब" → it switches vehicle;
   - "रुको" mid-way → it stops: "कुछ बुक नहीं हुआ".

## 3. Case 1b: the cab, from the SON's web app (~60 s), web → phone ✓ (verified 11:40: approval in 7.6 s)
1. In the chat bar, click **Book a ride** → **Temple** → **Auto** → send.
2. Her phone says Siddarth asked for it and drives Uber. The chat shows **her screen live** in a phone frame, with the steps ticking.
3. At Book: **"Book Uber Auto to Peddamma Temple, about ₹89?"** → **Book it** (real) or **Not now**.
4. Say: "Maga never books or pays without a yes: hers, or mine."

## 4. Case 2: medicine (~60 s) ✓ (verified: chat reminder → card → "हाँ ले ली" → taken on Today; the brief mentions it)
1. Chat bar: **Remind her medicine** → **Metformin**. Her phone: **"माँ, रात की दवाई का समय हो गया। मेटफॉर्मिन पाँच सौ लीजिए।"** plus a big card.
2. Say **"हाँ, ले ली"**. The card closes with "मैंने लिख लिया". The son's Today ring fills, and the brief updates.
3. Ask her questions:
   - **"मैंने आज की दवाई ली?"**: from today's log;
   - **"क्या मैं दो गोली ले लूँ?"**: declines kindly and points to Dr. Sharma;
   - **"मेटफॉर्मिन किस लिए है?"**: Health answers in 3 plain sentences, cited.
4. Optional: the chat bar question **"Did Amma take her tablets today?"** gets an answer plus "What Maga looked at".

## 5. Under the hood (~90 s): the moat
- **Memory:** her graph. Replay **"मैंने आज की दवाई ली?"**: particles flow to the picked facts. "14 of 44 facts · 392 of 1,016 tokens · 7.6 ms, no LLM, no network."
- **Experts:**
  - Health: **86% correct vs 49%**, **100% safe vs 58%**, cites a source 98%.
  - Open Health → "Ask Health about Amma" live.
  - **Make an expert:** "better sleep for Amma" gives a Maga draft with never-rules from her medicines (just show the draft; don't build live).
- Then the motion graphics: https://shawarma.chipmunk-balance.ts.net:10002/ (context engine `present.html`, then experts `present.html`; → to advance).

## Fallbacks
- **Uber shows only intercity, or no Auto:** Maga says so plainly and books nothing. Say "that's the safety gate"; it's a feature.
- **Maga mishears:** tap the orb and repeat, or use the home button **🚕 गाड़ी बुलाओ**.
- **The phone drops off the server:** reopen Maga (it reconnects); worst case, the lead restarts `tools/backend`.
- Never demo the "call Siddarth" button live (it dials for real).
