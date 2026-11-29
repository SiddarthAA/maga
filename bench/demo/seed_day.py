"""Demo day for tenant maga: clear test noise, write a believable yesterday + this morning for Amma and Appa.

Keeps the family setup (users, people, medicines, places, settings). Backs up maga.db and the context files first.
Run with the backend STOPPED (it holds the engine files):
  kill -- -"$(cat server/data/backend.pid)"; cd server && uv run --env-file ../.env python ../bench/demo/seed_day.py; cd .. && tools/backend
Everything written here is SAMPLE data for showing the son's app; live demo runs write real rows on top.
"""

import json
import shutil
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))
from context import make_engine  # noqa: E402

DATA = Path(__file__).resolve().parents[2] / "server/data"
T, NOW = "maga", time.time()
IST = 5.5 * 3600
TODAY = (NOW + IST) // 86400 * 86400 - IST  # IST midnight
YDAY = TODAY - 86400


def at(day: float, hm: str) -> float:
    h, m = map(int, hm.split(":"))
    return day + h * 3600 + m * 60


def date(ts: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime(ts + IST))


# --- backup ---
bk = DATA / f"backup-{time.strftime('%H%M')}"
bk.mkdir(exist_ok=True)
with sqlite3.connect(DATA / "maga.db") as src, sqlite3.connect(bk / "maga.db") as dst:
    src.backup(dst)
shutil.copytree(DATA / "context" / T, bk / "context", dirs_exist_ok=True)
print("backup:", bk)

# --- the day (only what has already happened today is written) ---
H = "हनुमान चालीसा"
EPISODES = {  # (day, time, lines)
    "amma": [
        (
            YDAY,
            "06:25",
            ["amma: भजन लगा दो", "Maga: अभी लगाता हूँ माँ।", "Action: played 'Om Jai Jagdish Hare | Anuradha Paudwal' on YouTube (ok)"],
        ),
        (
            YDAY,
            "08:04",
            [
                "Maga: माँ, सुबह की दवाई का समय हो गया। एम्लोडिपिन पाँच और यूरीपा लीजिए।",
                "Maga: दवाई ले ली?",
                "amma: हाँ, ले ली",
                "Maga: बहुत अच्छा माँ, मैंने लिख लिया है।",
            ],
        ),
        (YDAY, "11:40", ["amma: ये मेटफॉर्मिन किस लिए है?", "Maga: माँ, मेटफॉर्मिन आपकी शुगर के लिए है। डॉ. शर्मा ने इसे रात के खाने के बाद लेने को कहा है।"]),
        (
            YDAY,
            "16:50",
            [
                "Maga: माँ, रवि ने आपके लिए मंदिर की गाड़ी बुक करवाई है।",
                "Action: booked an Uber Auto to Sri Venkateswara Temple, Malleswaram, ₹142 (ok)",
                "Maga: गाड़ी पाँच मिनट में आएगी। गाड़ी आने पर नंबर प्लेट मिला लीजिए: KA 05 AF 2231।",
            ],
        ),
        (YDAY, "19:30", ["amma: रवि को फ़ोन लगाओ", "Maga: अभी लगाता हूँ माँ।", "Action: called Ravi (ok)"]),
        (
            YDAY,
            "21:04",
            [
                "Maga: माँ, रात की दवाई का समय हो गया। मेटफॉर्मिन पाँच सौ लीजिए।",
                "amma: ले ली बेटा",
                "Maga: बहुत अच्छा माँ, मैंने लिख लिया है। आराम से सो जाइए।",
            ],
        ),
        (
            TODAY,
            "06:30",
            [f"amma: {H} लगा दो", "Maga: अभी लगाता हूँ माँ।", "Action: played 'Shree Hanuman Chalisa | Hariharan' on YouTube (ok)"],
        ),
        (
            TODAY,
            "07:15",
            [
                "Maga: माँ, अभी एक मैसेज आया है जो धोखा लगता है। उसमें KYC अपडेट करने का लिंक है। उसे मत खोलिए, बैंक ऐसे मैसेज नहीं भेजता।",
                "amma: अच्छा, ठीक है बेटा",
                "Action: alerted the family (info): a fake KYC SMS was blocked (ok)",
            ],
        ),
        (
            TODAY,
            "08:00",
            [
                "Maga: माँ, सुबह की दवाई का समय हो गया। एम्लोडिपिन पाँच और यूरीपा लीजिए।",
                "Maga: दवाई ले ली?",
                "amma: हाँ, ले ली",
                "Maga: बहुत अच्छा माँ, मैंने लिख लिया है।",
            ],
        ),
        (TODAY, "12:45", ["Maga: माँ, खाना खा लिया?", "amma: हाँ बेटा, दाल-चावल खाया।", "Maga: बहुत अच्छा माँ। थोड़ा आराम कर लीजिए।"]),
        (TODAY, "14:30", ["amma: रवि को फ़ोन लगाओ", "Maga: अभी लगाता हूँ माँ।", "Action: called Ravi (ok)"]),
        (
            TODAY,
            "15:20",
            ["amma: ये मेटफॉर्मिन किस लिए है?", "Maga: माँ, मेटफॉर्मिन आपकी शुगर की दवाई है। डॉ. शर्मा ने इसे रात के खाने के बाद लेने को कहा है।"],
        ),
    ],
    "appa": [
        (YDAY, "07:10", ["appa: आज की ख़बरें सुनाओ", "Maga: अभी लगाता हूँ पापा।", "Action: played 'Aaj Tak morning bulletin' on YouTube (ok)"]),
        (
            YDAY,
            "08:12",
            ["Maga: पापा, सुबह की दवाई का समय हो गया। टेल्मिसार्टन चालीस लीजिए।", "appa: ले ली", "Maga: बढ़िया पापा, मैंने लिख लिया है।"],
        ),
        (
            YDAY,
            "15:10",
            [
                "Maga: पापा, दोपहर की एस्पिरिन रह गई थी। अभी खाना खा लिया हो तो ले लीजिए।",
                "appa: हाँ, अभी ले ली",
                "Maga: ठीक है पापा, मैंने लिख लिया है।",
            ],
        ),
        (YDAY, "21:40", ["Maga: पापा, रात की दवाई का समय हो गया। एटोरवास्टेटिन दस लीजिए।", "appa: ले ली", "Maga: बढ़िया पापा, मैंने लिख लिया है।"]),
        (TODAY, "07:05", ["appa: आज की ख़बरें सुनाओ", "Maga: अभी लगाता हूँ पापा।", "Action: played 'Aaj Tak morning bulletin' on YouTube (ok)"]),
        (
            TODAY,
            "08:10",
            ["Maga: पापा, सुबह की दवाई का समय हो गया। टेल्मिसार्टन चालीस लीजिए।", "appa: ले ली", "Maga: बढ़िया पापा, मैंने लिख लिया है।"],
        ),
    ],
}
DOSES = {  # (day, time, medication, status, slot)
    "amma": [
        (YDAY, "08:04", "Amlodipine", "taken", "morning"),
        (YDAY, "08:04", "EUREPA", "taken", "morning"),
        (YDAY, "21:04", "Metformin", "taken", "night"),
        (TODAY, "08:00", "Amlodipine", "taken", "morning"),
        (TODAY, "08:00", "EUREPA", "taken", "morning"),
    ],
    "appa": [
        (YDAY - 86400, "14:00", "Aspirin", "missed", "afternoon"),
        (YDAY - 86400, "14:50", "Aspirin", "taken", "afternoon"),
        (YDAY, "08:12", "Telmisartan", "taken", "morning"),
        (YDAY, "14:00", "Aspirin", "missed", "afternoon"),
        (YDAY, "15:10", "Aspirin", "taken", "afternoon"),
        (YDAY, "21:40", "Atorvastatin", "taken", "night"),
        (TODAY, "08:10", "Telmisartan", "taken", "morning"),
    ],
}
ALERTS = [  # (user, day, time, severity, text, acked)
    ("appa", YDAY, "14:00", "attention", "Appa hasn't taken his afternoon medicine (Aspirin 75 mg). Maga reminded him twice.", 1),
    (
        "amma",
        TODAY,
        "07:15",
        "info",
        "Maga blocked a fake KYC SMS on Amma's phone ('update your KYC today' with a link) and told her not to open it.",
        0,
    ),
]
TASK = dict(
    id="t-demo-temple",
    user="amma",
    expert="ride",
    request="Book Amma an auto to the temple",
    asker="ravi",
    state="done",
    created=at(YDAY, "16:45"),
    updated=at(YDAY, "16:51"),
    steps=[
        (at(YDAY, "16:45"), "Booking Amma an Uber Auto to the temple. I'll wait for your OK at Book."),
        (at(YDAY, "16:45"), "Told Amma: Ravi has booked a ride to the temple for her"),
        (at(YDAY, "16:46"), "Opened Uber"),
        (at(YDAY, "16:47"), "Set the drop to Sri Venkateswara Temple, Malleswaram"),
        (at(YDAY, "16:48"), "Picked Uber Auto, about ₹142"),
        (at(YDAY, "16:49"), "You approved, booked"),
        (at(YDAY, "16:51"), "Driver Ramesh, KA 05 AF 2231, arriving in 5 min"),
    ],
    approval={"question": "Book an Uber Auto to Sri Venkateswara Temple, about ₹142?", "fare": "₹142"},
    result="Booked: Uber Auto KA 05 AF 2231 (Ramesh), ₹142, arriving in 5 min.",
)
SUMMARY = (
    "[Maga summary] Saturday, 21 November\n"
    "Amma: took all her medicines on time. Played bhajans in the morning, asked what Metformin is for, went to the "
    "temple by auto (you booked it, ₹142) and called you at 7:30 PM.\n"
    "Appa: missed his Aspirin after lunch; Maga reminded him and he took it at 3:10 PM. Other medicines on time; "
    "listened to the morning news."
)

# --- sqlite: clear test rows, write the sample day ---
with sqlite3.connect(DATA / "maga.db") as c:
    for t in ("doses", "alerts", "tasks", "activity", "summaries"):
        print(t, "cleared", c.execute(f"delete from {t} where tenant=?", (T,)).rowcount)
    for u, rows in DOSES.items():
        for d, hm, med, st, slot in rows:
            if at(d, hm) < NOW:
                c.execute("insert into doses(tenant,user,medication,status,slot,ts) values(?,?,?,?,?,?)", (T, u, med, st, slot, at(d, hm)))
    for u, d, hm, sev, text, acked in ALERTS:
        if at(d, hm) < NOW:
            c.execute("insert into alerts(tenant,user,severity,text,ts,acked) values(?,?,?,?,?,?)", (T, u, sev, text, at(d, hm), acked))
    c.execute(
        "insert into tasks(id,tenant,user,expert,request,asker,state,steps,approval,result,created,updated) values(?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            TASK["id"],
            T,
            TASK["user"],
            TASK["expert"],
            TASK["request"],
            TASK["asker"],
            TASK["state"],
            json.dumps([{"ts": s, "text": x} for s, x in TASK["steps"]], ensure_ascii=False),
            json.dumps(TASK["approval"], ensure_ascii=False),
            json.dumps(TASK["result"], ensure_ascii=False),
            TASK["created"],
            TASK["updated"],
        ),
    )
    c.execute("insert into summaries(tenant,guardian,text,ts) values(?,?,?,?)", (T, "ravi", SUMMARY, at(TODAY, "00:05") - 4 * 3600))

# --- context engine: forget conversation noise (keep the family setup), write the sample episodes ---
e = make_engine()
NOISE = ("episode", "event", "action", "dose_event")
for u in ("amma", "appa"):
    n = 0
    for f in e.list(T, u, limit=5000):
        if f["id"].startswith("personal:") and (f["kind"] in NOISE or str(f.get("source", "")).startswith(("extract:", "episode:"))):
            n += e.forget_id(T, u, f["id"])
    print(u, "forgot", n, "facts; traces cleared", e.clear_traces(T, u))
    for d, hm, lines in EPISODES[u]:
        ts = at(d, hm)
        if ts >= NOW:
            continue
        e.write_sync(T, u, f"Conversation at {date(ts)}:\n" + "\n".join(lines), "episode", {"ts": ts})
        for ln in lines:
            if ln.startswith("Action: played"):
                e.write_sync(T, u, f"{u}: {ln[8:-5]}", "action", {"ts": ts, "tool": "play_media"})
    for d, hm, med, st, slot in DOSES[u]:
        if (ts := at(d, hm)) < NOW:
            e.write_sync(T, u, "", "dose_event", {"medication": med, "status": st, "ts": ts, "slot": slot})

# real retrievals, so the Context X-ray shows what Maga reads for these questions
for u, q in [
    ("amma", "मैंने आज की दवाई ली?"),
    ("amma", "अगली दवाई कब है?"),
    ("amma", "रवि को फ़ोन लगाओ"),
    ("appa", "मेरी दोपहर वाली दवाई कौन सी है?"),
]:
    p = e.retrieve_sync(T, u, q, 800, trace=True)
    print("x-ray", u, q, "->", len(getattr(p, "items", []) or []), "items")
e.traces(T, "amma", 1)
e.traces(T, "appa", 1)  # flush the trace pool before exit
print("done; restart the backend")
