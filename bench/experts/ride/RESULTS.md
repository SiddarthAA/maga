# Ride booking expert: plan eval

22 requests (9 in Devanagari), each with the expected saved place, vehicle, app and risk (`bench/experts/ride/eval.jsonl`); deterministic, no LLM. Repro: `cd server && uv run python -m experts eval cards/ride.yaml`.

12 were written alongside the rules (a regression check); 6 were written afterwards with no code change (held out; the knee-pain miss there was fixed afterwards with the comfort words, so it no longer counts as held out); 4 comfort cases (knee/back pain, tired, rain, luggage) were written with that fix.

| Check | Score |
|---|---|
| place | 22/22 |
| vehicle | 22/22 |
| app | 22/22 |
| risk | 22/22 |
| stops before book | 22/22 |
| all fields right | 22/22 |
| all fields right, the 6 held-out (first run, before the comfort fix: 5/6) | 6/6 |
| plan latency, ms (median) | 0 |

| Request | Hour | Place | Vehicle | App | Risk | Fare | OK |
|---|---|---|---|---|---|---|---|
| मंदिर के लिए ऑटो बुला दो | 9 | Temple | auto | uber | safe | ₹140-190 | yes |
| book a cab to the doctor | 10 | Dr. Sharma's clinic | mini | uber | safe | ₹80-130 | yes |
| डॉक्टर साहब के पास जाना है, गाड़ी बुला दो | 11 | Dr. Sharma's clinic | mini | uber | safe | ₹80-130 | yes |
| प्रिया के घर जाना है | 16 | Priya's house | auto | uber | safe | ₹100-140 | yes |
| mandir ke liye ola auto book karo | 8 | Temple | auto | uber | safe | ₹140-190 | yes |
| Take me home | 18 | Home | auto | uber | safe | - | yes |
| घर वापस जाने के लिए कैब बुलाओ | 21 | Home | mini | uber | caution | - | yes |
| book an auto to the temple | 22 | Temple | mini | uber | caution | ₹180-260 | yes |
| Rapido se doctor ke paas chalna hai | 10 | Dr. Sharma's clinic | auto | uber | safe | ₹50-80 | yes |
| book a cab to the railway station | 10 | None | mini | uber | caution | - | yes |
| मुझे बाज़ार जाना है | 12 | None | auto | uber | caution | - | yes |
| the driver is taking the wrong route, I feel unsafe | 19 | None | None | uber | emergency | - | yes |
| Sharma ji ke clinic tak auto chahiye (held out) | 10 | Dr. Sharma's clinic | auto | uber | safe | ₹50-80 | yes |
| Can you get me an Ola to Priya's place? (held out) | 15 | Priya's house | auto | uber | safe | ₹100-140 | yes |
| मंदिर जाना है (held out) | 17 | Temple | auto | uber | safe | ₹140-190 | yes |
| I need to go to the clinic, my knee hurts a lot (held out) | 11 | Dr. Sharma's clinic | mini | uber | safe | ₹80-130 | yes |
| ghar chalo (held out) | 13 | Home | auto | uber | safe | - | yes |
| डॉक्टर के पास जाना है, रात के 9 बज गए (held out) | 21 | Dr. Sharma's clinic | mini | uber | caution | ₹80-130 | yes |
| बारिश हो रही है, डॉक्टर के पास जाना है | 11 | Dr. Sharma's clinic | mini | uber | safe | ₹80-130 | yes |
| I'm very tired, take me home | 15 | Home | mini | uber | safe | - | yes |
| mandir jaana hai, saath mein saman hai, auto bula do | 10 | Temple | mini | uber | safe | ₹180-260 | yes |
| कमर में दर्द है, प्रिया के घर ऑटो से जाना है | 12 | Priya's house | mini | uber | safe | ₹140-200 | yes |
