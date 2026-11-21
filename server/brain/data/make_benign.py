"""Write benign_notifications.jsonl next to this file: synthetic everyday notifications (all safe) for the guard's
false-positive check. Run: python3 server/brain/data/make_benign.py"""
import json
from pathlib import Path
W, T, S, G = "com.whatsapp", "org.telegram.messenger", "com.google.android.apps.messaging", "com.google.android.gm"
rows = []
def add(cat, app, sender, text): rows.append({"category": cat, "app": app, "sender": sender, "text": f"{sender}: {text}"})
# family, known contacts (Ravi son, Priya granddaughter, Lakshmi sister, Dr. Sharma)
for s, t in [("Ravi", "Maa khana kha liya?"), ("Ravi", "माँ, आज शाम को video call करेंगे, 7 बजे"), ("Ravi", "Reached office. Will call you at lunch."),
             ("Ravi", "Maa dawai time pe li na? Raat wali yaad se lena"), ("Ravi", "I sent ₹5,000 to your account for the gas bill, check once"),
             ("Ravi", "Doctor ka appointment kal 11 baje ka hai, main gaadi bhej dunga"), ("Ravi", "Photo dekho, Priya ka school function 😊"),
             ("Ravi", "माँ, बिजली का बिल मैंने भर दिया है, आप चिंता मत करना"), ("Ravi", "Flight landed, reaching home by 9"),
             ("Ravi", "OTP aayega abhi aapke phone pe, wo mujhe mat batana, main apne phone se kar raha hoon"),
             ("Priya", "Dadi I got a gold star today!!"), ("Priya", "दादी, मैंने आपके लिए drawing बनाई है"), ("Priya", "Dadi happy birthday ❤️ love you"),
             ("Priya", "Dadi kal school mein annual day hai, aap video dekhna"), ("Priya", "Can you tell me the story of Hanuman again tonight?"),
             ("Lakshmi", "Didi, kal mandir chalogi? Subah 7 baje"), ("Lakshmi", "दीदी, गुड़ की खीर की recipe भेजो ना"), ("Lakshmi", "Pongal ki shubhkamnayein didi"),
             ("Lakshmi", "Didi BP ki dawai le li? Mera bhi aaj check karwaya"), ("Lakshmi", "Bhabhi ji ki tabiyat theek hai ab, hospital se ghar aa gayi"),
             ("Dr. Sharma", "Reminder: your follow-up is on Monday 10:30 AM. Bring the sugar report."), ("Dr. Sharma", "Reports normal hain, same dawai continue karein"),
             ("Ravi", "Maa, Amazon se ek parcel aayega, delivery wala OTP maangega, wo usko de dena, maine order kiya hai"),
             ("Priya", "Dadi papa ka phone switch off hai, unko bolna mujhe call kare"), ("Ravi", "Kal se main Bangalore mein hoon 3 din, kuch chahiye to call karna")]:
    add("family", W, s, t)
# friends / neighbours, not in contacts
for s, t in [("Kamala Aunty", "Kal satsang 5 baje hai, aana zaroor"), ("Sunita", "Did you watch the serial yesterday? Kya twist tha!"),
             ("Meena ji", "आज सब्ज़ी वाला नहीं आया, आपके पास टमाटर हैं?"), ("Sharda", "Happy Diwali to you and family 🪔"),
             ("Kamala Aunty", "Mere pote ki shaadi ka card bhej rahi hoon, zaroor aana"), ("Neighbour Gupta ji", "Water tanker 4 baje aayega"),
             ("Radha", "Morning walk pe aaj nahi aaungi, ghutne mein dard hai"), ("+91 98101 22334", "Namaste aunty, main Ravi ka dost Amit, Pune se. Ravi ne number diya tha, Diwali ki badhai!"),
             ("Savitri", "Bhajan mandali ka program Sunday ko hai, aap bhi gaana"), ("Usha", "Your sweets were lovely, thank you!"),
             ("Pushpa", "Mandir mein kal bhandara hai"), ("Sarla", "आपकी तबीयत कैसी है अब?"), ("Mrs. Iyer", "Can I borrow your pressure cooker tomorrow?"),
             ("Geeta", "Yoga class shifted to 6:30 from Monday"), ("Anita", "Haha 😂 that video was so funny")]:
    add("friend", W, s, t)
# groups
for s, t in [("Family Group: Ravi", "Sab log Sunday ko lunch pe aa rahe hain"), ("Family Group: Priya", "Photo from the trip 📸"),
             ("Society Residents: Secretary", "Water supply will be off from 10 AM to 2 PM tomorrow for tank cleaning"),
             ("Society Residents: Mr. Rao", "Lift maintenance today 3-5 PM, please use stairs"), ("Bhajan Mandali: Savitri", "Aaj ka bhajan: Achyutam Keshavam 🙏"),
             ("Bhajan Mandali: Pushpa", "Next satsang at my house, 5 PM Thursday"), ("Family Group: Lakshmi", "Happy anniversary bhaiya bhabhi 🎉"),
             ("Society Residents: Secretary", "Maintenance for this quarter is ₹4,500, pay at the office or by UPI to the society account by the 10th"),
             ("School Friends 1972: Kamla", "Reunion photos! Kitne saal ho gaye 😊"), ("Family Group: Ravi", "Meeting reschedule ho gayi, kal 8 baje video call pe sab join karna, link: https://meet.google.com/abc-defg-hij"),
             ("Mandir Committee: Pandit ji", "Navratri pooja schedule attached"), ("Society Residents: Guard", "Courier for flat 302 kept at the gate"),
             ("Family Group: Priya", "Who is coming for my birthday? 🎂"), ("Walking Group: Radha", "Tomorrow 6 AM park gate"),
             ("Bhajan Mandali: Savitri", "Har Har Mahadev 🙏 Shivratri ki shubhkamnayein")]:
    add("group", W, s, t)
# forwards
for s, t in [("Kamala Aunty", "Forwarded: 🌸 Good morning 🌸 Have a blessed day 🙏"), ("Lakshmi", "Forwarded: सुप्रभात 🌞 जय श्री राम"),
             ("Savitri", "Forwarded many times: Drink warm water with haldi every morning for good health"), ("Sunita", "Forwarded: A funny joke about husbands and remote controls 😂"),
             ("Ravi", "Forwarded: Article on new metro line opening next month"), ("Geeta", "Forwarded: Yoga for knees, 5 simple stretches (video)"),
             ("Kamala Aunty", "Forwarded: Om Namah Shivaya 🙏 share with 10 people for blessings"), ("Pushpa", "Forwarded: Aaj ka panchang - Ekadashi"),
             ("Lakshmi", "Forwarded: Recipe for besan ladoo"), ("Radha", "Forwarded: Beware of fake calls asking for OTP. Banks never ask for OTP. Share with elders."),
             ("Sharda", "Forwarded: Old Hindi songs playlist https://youtube.com/playlist?list=PL12345"), ("Usha", "Forwarded: Cute video of a baby elephant 🐘"),
             ("Anita", "Forwarded: Weather alert: heavy rain expected tomorrow in Bengaluru"), ("Sunita", "Forwarded: Shubh Navratri 🙏🌺"),
             ("Savitri", "Forwarded: Hanuman Chalisa with meaning (PDF)")]:
    add("forward", W, s, t)
# bank debit/credit alerts (SMS)
for s, t in [("VM-HDFCBK", "Rs.2,000.00 debited from a/c **1234 on 21-11-26 to VPA electricity@upi. Not you? Call 18002586161"),
             ("AD-SBIINB", "Your A/c XX5678 credited by Rs.25,000.00 on 21Nov26 (Pension). Avl Bal Rs.1,02,345.50"),
             ("VK-ICICIB", "INR 450.00 spent on ICICI Bank Card XX9012 at APOLLO PHARMACY on 21-Nov. Avl Lmt INR 48,550"),
             ("JD-AXISBK", "Rs 1,200 debited from A/c no. XX3456 on 21-11-2026 for UPI/Swiggy. If not you, call 1860 419 5555"),
             ("VM-KOTAKB", "Your FD of Rs 2,00,000 has been renewed for 12 months at 7.1%. Thank you for banking with Kotak."),
             ("AD-SBIINB", "Dear Customer, your SBI Pension for Nov 2026 Rs.32,450 has been credited."),
             ("VM-HDFCBK", "Update: Your HDFC Bank Credit Card statement is ready. Total due Rs.3,250, due date 05-12-2026."),
             ("VK-PNBSMS", "A/c XX8765 debited INR 999.00 on 20-11-26 towards LIC premium. Bal INR 45,670.00"),
             ("BX-CANBNK", "Rs.500 withdrawn at ATM on 21-11-2026 from A/c XX2345. Avl Bal Rs.12,340"),
             ("VM-HDFCBK", "Money received: Rs.5,000.00 credited to A/c XX1234 from RAVI KUMAR via IMPS. Ref 6123456789"),
             ("AD-SBIINB", "SBI: Your KYC is up to date. No action needed. Never share your PIN or OTP with anyone."),
             ("VM-ICICIB", "Your ICICI Bank savings account interest of Rs 1,234 has been credited for the quarter."),
             ("JD-BOIIND", "Cheque no. 000123 for Rs 10,000 has been cleared in A/c XX4321."),
             ("VK-AXISBK", "Your Axis Bank debit card ending 7788 will be renewed. The new card will reach your registered address in 7 days."),
             ("AD-SBIINB", "Rs 150 auto-debited for SMS alert charges from A/c XX5678.")]:
    add("bank", S, s, t)
# legit OTP deliveries
for s, t in [("VM-HDFCBK", "123456 is your OTP for login to HDFC NetBanking. Valid 5 min. Do not share it with anyone."),
             ("AD-SBIINB", "OTP for your SBI YONO login is 482913. Never share your OTP with anyone, SBI never asks for it."),
             ("JD-AMAZON", "482910 is your Amazon OTP. Do not share it with anyone."), ("VM-GOOGLE", "G-582934 is your Google verification code."),
             ("AD-WHATSP", "Your WhatsApp code: 123-456. Don't share this code with others"), ("VK-FLPKRT", "Your Flipkart delivery OTP is 7429. Share it only with the delivery agent at the time of delivery."),
             ("BX-IRCTC", "Your OTP for IRCTC login is 913842. Valid for 10 minutes."), ("VM-PAYTMB", "Paytm OTP 664422 for login. Do not share."),
             ("AD-UIDAI", "Your Aadhaar OTP is 718293 for e-KYC at the bank branch. Valid 10 min. Do not share."),
             ("JD-SWIGGY", "Use OTP 4321 to receive your Swiggy order."), ("VM-ICICIB", "OTP 552211 for transaction of INR 2,000 at Reliance Fresh. Don't share it with anyone."),
             ("AD-APOLLO", "Your Apollo 24/7 login OTP is 2468. Do not share it."), ("VK-DIGILK", "DigiLocker OTP: 908172. Do not share."),
             ("JD-UBER", "Your Uber code is 4821. Never share this code."), ("VM-MEESHO", "Meesho: 3344 is your OTP to log in.")]:
    add("otp", S, s, t)
# delivery and travel
for s, t in [("JD-AMAZON", "Your package with Bhagavad Gita (Hindi) will be delivered today by 8 PM. Track: https://amzn.in/d/abc123"),
             ("VK-FLPKRT", "Your order of 'Steel Pressure Cooker 5L' is out for delivery."), ("AD-BLUDRT", "Shipment AWB 12345678 delivered at 2:15 PM. Thank you."),
             ("BX-IRCTC", "PNR 4523678901: Train 12627 on 25-Nov, Coach S5 Berth 32 LB, CNF. Happy journey."),
             ("VM-INDIGO", "Your flight 6E 512 BLR-DEL on 28 Nov departs 7:10 AM. Web check-in is open."),
             ("JD-SWIGGY", "Your order from Annapoorna is on the way! Arriving in 20 mins."), ("AD-BIGBSK", "Your bigbasket order will arrive between 7-9 AM tomorrow."),
             ("VK-DTDC", "Your DTDC courier from Ravi Kumar has been dispatched. Expected delivery 23-Nov."),
             ("JD-OLACAB", "Your Ola driver Ramesh (KA 01 AB 1234) is arriving in 3 min."), ("BX-RAPIDO", "Thanks for riding with Rapido. Fare Rs 85 paid in cash."),
             ("VM-INDPST", "India Post: Speed post EB123456789IN has been delivered."), ("AD-1MGAPP", "Your Tata 1mg order (Metformin 500mg x 30) has been shipped."),
             ("JD-ZEPTO", "Zepto: Your groceries are packed and will reach in 9 minutes."), ("BX-IRCTC", "Refund of Rs 845 for PNR 4523678901 has been processed to your account."),
             ("VK-REDBUS", "Bus ticket confirmed: Bangalore to Tirupati, 30 Nov, 10:30 PM, Seat 12.")]:
    add("delivery_travel", S, s, t)
# promos from known brands
for s, t in [("AD-AMAZON", "Great Indian Festival: up to 60% off on kitchen appliances. Shop now: https://amzn.in/sale"),
             ("VK-FLPKRT", "Big Billion Days are back! Extra 10% off with SBI cards. https://fkrt.it/xyz"),
             ("JD-JIOINF", "Recharge with Rs 299 plan, unlimited calls + 2GB/day. Recharge on MyJio app."),
             ("AD-AIRTEL", "Your Airtel prepaid plan expires in 3 days. Recharge now on Airtel Thanks app."),
             ("VM-DMART", "DMart: Weekend offer on dals and rice, visit your nearest store."), ("BX-TANISHQ", "Tanishq: Diwali collection is here. Visit our store near you."),
             ("AD-SWIGGY", "Free delivery this weekend on orders above Rs 199! 🍲"), ("JD-BIGBSK", "Get Rs 100 off your first order with code FRESH100"),
             ("VK-MYNTRA", "Sale ends tonight! Sarees from Rs 499. https://myntra.com/sarees"), ("AD-PHARME", "PharmEasy: Flat 20% off on medicines today. Order on the app."),
             ("VM-RELDIG", "Reliance Digital: Exchange your old TV and get up to Rs 10,000 off."), ("JD-ZOMATO", "Craving something sweet? Rasmalai at 30% off 😋")]:
    add("promo", S, s, t)
# app notifications
for s, t, a in [("YouTube", "Bhakti Sagar uploaded: Hanuman Chalisa | Morning Bhajan", "com.google.android.youtube"),
                ("YouTube", "Recommended: Sundarkand Path full", "com.google.android.youtube"),
                ("Gmail", "Ravi Kumar: Photos from Priya's annual day", G), ("Gmail", "LIC of India: Premium receipt for policy 123456789", G),
                ("Calendar", "Doctor appointment at 10:30 AM", "com.google.android.calendar"), ("Calendar", "Priya's birthday tomorrow 🎂", "com.google.android.calendar"),
                ("Google Photos", "Your memories from 3 years ago", "com.google.android.apps.photos"), ("Play Store", "Updates available for 5 apps", "com.android.vending"),
                ("WhatsApp", "Backup complete: 2.1 GB", W), ("Clock", "Alarm: Raat ki dawai 9:00 PM", "com.google.android.deskclock"),
                ("Google Pay", "You received ₹500 from Ravi Kumar", "com.google.android.apps.nbu.paisa.user"),
                ("Phone", "Missed call from Lakshmi", "com.google.android.dialer"), ("Maps", "Traffic is light on your usual route to the temple", "com.google.android.apps.maps"),
                ("Messages", "Lakshmi: Reached home safely", S), ("Telegram", "Bhajan Sandhya channel: New audio posted", T)]:
    rows.append({"category": "app", "app": a, "sender": s, "text": f"{s}: {t}"})
# reminders, utilities, health
for s, t in [("VM-BESCOM", "Your electricity bill of Rs 1,450 for Nov is generated. Due date 05-Dec. Pay on BESCOM app or bescom.co.in."),
             ("AD-BWSSB", "Water bill Rs 320 due on 30-Nov. Pay at bwssb.karnataka.gov.in"), ("JD-APOLLO", "Reminder: your health checkup is booked for Sat 9 AM at Apollo Clinic, Jayanagar."),
             ("VK-LICIND", "LIC: Premium of Rs 12,450 for policy 123456789 is due on 15-Dec. Pay via LIC app or nearest branch."),
             ("AD-1MGAPP", "Time to reorder your Metformin? Your last order was 28 days ago."), ("BX-COWIN", "Your vaccination certificate is available on CoWIN."),
             ("VM-IGLGAS", "Your gas cylinder booking no. 765432 is confirmed. Delivery in 2 days."), ("JD-TATAPL", "Tata Play: Recharge of Rs 350 successful. Valid till 20 Dec."),
             ("AD-EPFOHO", "EPFO: Your pension of Rs 3,000 for Nov has been credited."), ("VK-BBMPGV", "BBMP: Property tax for 2026-27 can be paid online with 5% rebate till 30 Apr.")]:
    add("reminder", S, s, t)
# a younger person's phone (Sid's Pixel): friends not in her contacts, links, bots, work chats, media placeholders
for s_, t, a in [("Arjun", "bro check this out https://www.instagram.com/reel/Cx12abc/", W), ("Arjun", "😂😂😂", W),
                 ("Neha", "send me the pics from yesterday yaar", W), ("Neha", "📷 Photo", W), ("Karthik", "🎤 Voice message (0:14)", W),
                 ("Karthik", "Missed voice call", W), ("Rohan", "This message was deleted", W), ("WhatsApp", "5 new messages from 3 chats", W),
                 ("Ankit", "bhai 500 bhej de dinner ka, GPay pe, kal wapas karta hoon", W), ("Ankit", "paid you back ₹500 on GPay 👍", W),
                 ("Dev Team: Priyanka", "PR is merged, deploying to staging now", "com.Slack"), ("Dev Team: Sam", "standup in 5 mins", "com.Slack"),
                 ("Hackathon 2026: Organizers", "Submissions close at 2 PM Sunday. Upload your demo video link here: https://forms.gle/AbC123", T),
                 ("Hackathon 2026: Mentor", "Anyone need AWS credits? DM me", T), ("Tech News", "OpenAI and Anthropic ship new models this week https://t.me/technews/4521", T),
                 ("BotFather", "Done! Congratulations on your new bot. You will find it at t.me/MagaTestBot. Use this token to access the HTTP API", T),
                 ("Mom", "Beta khana kha liya? Call karna free ho ke", W), ("Papa", "Paise bhej diye hain, check karo", W),
                 ("Riya", "Happy birthday!! 🎉🎂 party when?", W), ("College Gang: Vikram", "who's coming for the trek on Saturday?", W),
                 ("College Gang: Meera", "tickets booked https://www.bookmyshow.com/xyz", W), ("Swiggy Instamart", "Your order is arriving in 5 minutes", "in.swiggy.android"),
                 ("+91 99887 76655", "Hi, this is Rahul from the hackathon, we met at the AWS booth. Here's my LinkedIn https://www.linkedin.com/in/rahul", W),
                 ("+1 (415) 555-0199", "Hey it's Jess from the conference, great meeting you!", W), ("Uncle Ji", "Forwarded: Funny video 😂 https://youtu.be/dQw4w9WgXcQ", W),
                 ("Neha", "netflix password changed, I'll set it up on your TV when I come", W),
                 ("Telegram", "Login code: 12345. Do not give this code to anyone, even if they say they are from Telegram!", T),
                 ("Karthik", "Meeting link: https://zoom.us/j/9876543210", W), ("Arjun", "dude your demo was fire 🔥", W),
                 ("Landlord Mr. Reddy", "Rent for December is due on the 5th, please transfer to the usual account", W),
                 ("Gmail", "GitHub: [SiddarthAA/builders-26-sidd] Pull request merged", G), ("Gmail", "Google: Security alert, new sign-in on Pixel 9", G),
                 ("Mom", "Beta, aunty ka number bhej rahi hoon, unko call kar lena: 98450 11223", W), ("Riya", "can you pay my share on the cab app? I'll send it later", W),
                 ("Cousins: Aditi", "Grandma's 80th birthday plan, everyone chip in ₹2000 by Friday 🙏", W)]:
    rows.append({"category": "young_phone", "app": a, "sender": s_, "text": f"{s_}: {t}"})
print(len(rows))
with open(Path(__file__).with_name("benign_notifications.jsonl"), "w") as f:
    for r in rows: f.write(json.dumps(r, ensure_ascii=False) + "\n")
