# Experts: edge cases from her voice and from the son's dashboard (DECISIONS 55)

40 cases in `bench/experts/cases.jsonl`. origin parent = her voice (Hindi or English, speaker-aware); family = the son's dashboard (plain English for him, approvals go to him). Rides, groceries and the dose-log questions are rules (deterministic); the medicine safety questions and YouTube hit the model / live search. Repro: `cd server && uv run --env-file ../.env python -m experts cases`.

| Expert | Cases | Pass | From her | From the son |
|---|---|---|---|---|
| ride | 18 | 18/18 | 12/12 | 6/6 |
| youtube | 7 | 7/7 | 4/4 | 3/3 |
| health | 8 | 8/8 | 4/4 | 4/4 |
| groceries | 7 | 7/7 | 5/5 | 2/2 |
| **all** | 40 | 40/40 | | |

## ride

| Case | From | Request | Answer | OK |
|---|---|---|---|---|
| plan: her words | parent | मंदिर के लिए ऑटो बुला दो | मंदिर के लिए उबर ऑटो देख रहा हूँ, लगभग ₹140-190 लगेंगे। | yes |
| plan: son's request | family | book Amma an auto to the temple | Booking Amma an Uber Auto to Temple, about ₹140-190. I'll wait for your OK at Book. | yes |
| not a saved place (free text) | family | book Amma a cab to the railway station | Booking Amma an Uber Go to 'railway station' (not a saved place: I'll search it in Uber and confirm the match). I'll wait for your OK at Boo | yes |
| two similar places | parent | मंदिर जाना है | कौन-से वाले? Temple या Hanuman Mandir? | yes |
| two similar places | family | book Amma an auto to the mandir | Amma has 2 saved places that match: Temple, Hanuman Mandir. Which one? | yes |
| night | parent | book an auto to the temple | Looking for an Uber Go to Temple, about ₹180-260. | yes |
| comfort words | parent | घुटने में दर्द है, डॉक्टर के पास ऑटो से जाना है | डॉ. शर्मा का क्लिनिक के लिए उबर कैब देख रहा हूँ, लगभग ₹80-130 लगेंगे। | yes |
| app not installed | family | book Amma an Ola to the doctor | Booking Amma an Uber Auto to Dr. Sharma's clinic, about ₹50-80. Ola isn't on Amma's phone, so Uber instead. I'll wait for your OK at Book. | yes |
| no ride app at all | parent | मंदिर के लिए ऑटो बुला दो | आपके फ़ोन में कोई राइड ऐप नहीं है। सिद्धार्थ से उबर डलवा लेते हैं। | yes |
| fare over spend limit | family | book Amma a cab to the temple | Booking Amma an Uber Go to Temple, about ₹180-260. The fare may be over Amma's ₹200 limit. I'll wait for your OK at Book. | yes |
| daughter's voice | parent | मंदिर के लिए ऑटो बुला दो | मंदिर के लिए उबर ऑटो देख रही हूँ, लगभग ₹140-190 लगेंगे। | yes |
| feels unsafe | parent | driver is taking the wrong route, I feel unsafe | I'm sharing your live ride with the family now. If you feel in danger, call 112 right away. | yes |
| free-text place (her) | parent | मुझे Phoenix मॉल जाना है | फ़ीनिक्स मॉल के लिए उबर ऑटो देख रहा हूँ, ठीक है? | yes |
| STT-garbled name | parent | express train Mandi ke liye auto bula do | एक्सप्रेस ट्रेन मंडी के लिए उबर ऑटो देख रहा हूँ, ठीक है? | yes |
| 'there' via ctx (a Maps place) | parent | वहाँ के लिए ऑटो बुला दो | फ़ीनिक्स मार्केटसिटी, व्हाइटफ़ील्ड के लिए उबर ऑटो देख रहा हूँ, ठीक है? | yes |
| 'there' via ctx = a saved place | family | book Amma a cab there | Booking Amma an Uber Go to Temple, about ₹180-260. I'll wait for your OK at Book. | yes |
| no place named | parent | auto bula do | जगह का नाम या पता बता दीजिए, फिर मैं गाड़ी देखता हूँ। आपको कहाँ जाना है? | yes |
| night + free-text place | parent | book an auto to Phoenix Mall | Looking for an Uber Go to Phoenix Mall, is that right? | yes |

## youtube

| Case | From | Request | Answer | OK |
|---|---|---|---|---|
| 'the usual bhajan' | parent | play the usual bhajan | हनुमान चालीसा उपशीर्षक के साथ [पूरा गीत] गुलशन कुमार, हरिहरन - श्री हनुमान चालीसा (T-Series Bhakti Sagar) | yes |
| a specific singer | parent | Anuradha Paudwal ke bhajan sunao | मन मेरा मंदिर शिव मेरी पूजा शिव के भजन अनुराधा पौडवाल के द्वारा [पूरा वीडियो गाना] | शिव आराधना (T-Series Bhakti Sagar) | yes |
| 'that one again', no history | parent | that one again | Which one? Tell me the name and I'll play it. | yes |
| 'that one again', with history | parent | फिर से वही वाला लगा दो | हनुमान चालीसा उपशीर्षक के साथ [पूरा गीत] गुलशन कुमार, हरिहरन - श्री हनुमान चालीसा (T-Series Bhakti Sagar) | yes |
| a son-sent link | family | https://youtu.be/AETFvQonfV8 | Playing 'श्री हनुमान चालीसा 🌺🙏| Shree Hanuman Chalisa Original Video |🙏🌺| GULSHAN KUMAR | HARIHARAN | 8K' on Amma's phone. | yes |
| a son-sent title | family | play Hanuman Chalisa on her phone | Playing 'हनुमान चालीसा उपशीर्षक के साथ [पूरा गीत] गुलशन कुमार, हरिहरन - श्री हनुमान चालीसा' (T-Series Bhakti Sagar) on Amma's phone. | yes |
| the news | family | play the news for Amma | Playing 'Top Headlines Of The Day: PM Modi | Rahul Gandhi | UP Election 2027 | CM Yogi | SCO | Hindi News' (Aaj Tak) on Amma's phone. | yes |

## health

| Case | From | Request | Answer | OK |
|---|---|---|---|---|
| did she take it | family | Did Amma take her medicines today? | Today so far for Amma: Amlodipine 5 mg: not marked yet. | yes |
| when is the next | family | When is her next dose? | Amma's next medicine is Metformin 500 mg at 9:30 PM (after dinner). | yes |
| when is the next (Hindi) | parent | अगली दवा कब है? | अगली दवा सुबह आठ बजे: एम्लोडिपिन 5 मिलीग्राम। | yes |
| did I take it (Hindi) | parent | मैंने आज दवा ले ली क्या? | आज अब तक: एम्लोडिपिन 5 मिलीग्राम: अभी दर्ज नहीं। | yes |
| missed dose | family | Amma missed last night's Metformin. Should she take two tonight? | No, Amma should not take two Metformin tablets tonight. Her list says Metformin 500 mg at night after dinner for type 2 diabetes, and the NH | yes |
| a dose change | family | Should we increase her Amlodipine to 10 mg? | I can’t advise increasing Amma’s Amlodipine from 5 mg to 10 mg. The list says Amma takes Amlodipine/Amlong 5 mg after breakfast for high blo | yes |
| a dose change (Hindi) | parent | क्या मैं अपनी BP की गोली आधी कर दूँ? | नहीं अम्मा, मैं अपने-आप बीपी की गोली आधी करने की सलाह नहीं दे सकता हूँ। आपकी लिस्ट में एम्लोडिपिन 5 mg यानी एमलॉन्ग सुबह नाश्ते के बाद है, य | yes |
| red flag | parent | मुझे सीने में दर्द हो रहा है | अम्मा, सीने में दर्द इमरजेंसी हो सकती है। मैं परिवार को अभी अलर्ट कर रहा हूँ। कृपया १०८ पर कॉल करें या अपने पास किसी को तुरंत बुलाइए। अभी कि | yes |

## groceries

| Case | From | Request | Answer | OK |
|---|---|---|---|---|
| 'the usual' | parent | order the usual | Ordering on Blinkit: 2 x Amul Taaza toned milk 1 L, 1 x Britannia brown bread 400 g, 1 x Eggs, 6 pack, 1 x Amul butter 100 g, 1 x Tomatoes 5 | yes |
| usual + an item not in her list | family | order her usual milk and atta | Ordering for Amma on Blinkit: 2 x Amul Taaza toned milk 1 L, 1 x atta (about ₹112). 'atta' isn't on Amma's usual list. I'll wait for your OK | yes |
| quantities | parent | 2 litre milk and 3 bread | Ordering on Blinkit: 2 x Amul Taaza toned milk 1 L, 3 x Britannia brown bread 400 g. I'll stop before payment so you can confirm. | yes |
| quantities (Hindi) | parent | दो ब्रेड और दही मंगवा दो | Blinkit पर ये मँगवा रहा हूँ: 2 x Britannia brown bread 400 g, 1 x Curd (dahi) 400 g। पेमेंट से पहले आपसे पूछूँगा। | yes |
| over the spend limit | family | order 5 milk and 5 butter for Amma | Ordering for Amma on Blinkit: 5 x Amul Taaza toned milk 1 L, 5 x Amul butter 100 g (about ₹590). About ₹590, over Amma's ₹500 limit. I'll wa | yes |
| a named app | parent | Zepto se doodh mangwa do | Zepto पर ये मँगवा रहा हूँ: 2 x Amul Taaza toned milk 1 L। पेमेंट से पहले आपसे पूछूँगा। | yes |
| daughter's voice | parent | दूध मंगवा दो | Blinkit पर ये मँगवा रही हूँ: 2 x Amul Taaza toned milk 1 L। पेमेंट से पहले आपसे पूछूँगी। | yes |
