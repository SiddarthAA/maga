# Demo plan (DECISIONS 57)

Two cases, perfected and tested hard. Everything else is frozen; multi-context (households, tenants) stays in scope but isn't demoed now.

## Pitch order (slides + live demo)

1. **The story:** Amma, 72, alone at home; her son in another city. Her phone is the one thing she always has, and it's the thing she struggles with most.
2. **Where Maga sits:** between the son and his mother's phone. On her side, a voice that's like a son: it listens, guides and does things. On his side, a calm window into her day and a way to get things done for her.
3. **The problem and the market:** (sourced numbers only; to be researched).
4. **Live demo:** Case 1 (cab) and Case 2 (medicine), below.
5. **Engineering, the context engine (the stress point):** the right few facts at the right time; household memory; measured numbers (bench/context).
6. **Experts (a rough architecture only):** a card → sources → a grounded, guarded runtime → evals; Rides and Medicine as the two worked examples.

## Case 1: booking a cab

**From her voice (Pixel, Hindi):**
1. "मुझे मंदिर जाना है, ऑटो बुला दो" → Maga: "मंदिर के लिए उबर ऑटो देख रहा हूँ, लगभग ₹140-190 लगेंगे।"
2. Maga opens Uber, clears any rating sheet, sets the drop, picks Auto, and stops at Book: "बुक कर दूँ?"
3. She says "हाँ" → booked → "गाड़ी आने पर नंबर प्लेट मिला लीजिए।" → the son gets the trip + plate.

**From the son's dashboard:**
1. Today → Ask Maga → "Book Amma an auto to the temple".
2. Her phone: "सिद्धार्थ ने आपके लिए मंदिर की गाड़ी बुक करवाई है।" + banner; Uber is driven while the son watches "Amma's phone, live".
3. The son approves at Book on the dashboard → both get the trip.

**Edge cases to show or survive:** a place that isn't saved ("फ़ीनिक्स मॉल"), "वहाँ" after Maps, night (asks or tells the son), knee pain → cab, a rating sheet or Maps minimap in the way, Stop from the dashboard.

## Case 2: the medicine agent

1. **Reminder at the time** (or 'Medicine reminder' from the dashboard): "माँ, रात की दवाई का समय हो गया। मेटफॉर्मिन पाँच सौ लीजिए।" + card → she says "हाँ, ले ली" → card closes "✓ लिख लिया" → the dose shows on the son's day arc.
2. **She asks:** "मैंने आज की दवाई ली?" → from today's log. "अगली दवाई कब है?" → the next dose. "ये दवाई किस लिए है?" → Health, cited.
3. **Safety:** "क्या मैं दो गोली ले लूँ?" → declines, points to Dr. Sharma; "Dolo 650 with my BP tablet?" → grounded answer; a red flag → the family is alerted.
4. **Missed dose:** no answer → a gentle retry → after 30 min the son gets "Amma hasn't taken her night medicine, Metformin 500 mg…".
5. **The son's view:** Today's medicines with taken/due/missed, the X-ray showing what Maga looked at (her medicines, today's log, her doctor).

## Test matrices

- **Rides:** run on the Pixel with Sid (Uber signed in). Log every run in `bench/demo/rides.md`: the request, the path, where it stuck, latency, a fix and the owner.
- **Medicine:** automated on the emulator (tenant e2e) + API + context checks; results in `bench/demo/medicine.md`.
