import asyncio
import time

from context.engine import Engine, fold, time_range


def seeded(tmp_path):
    eng = Engine(tmp_path)
    eng.extract = False
    eng.log = False
    w = eng.write_sync
    w("t1", "amma", "", "person", {"id": 1, "name": "Ravi", "relation": "son", "phone": "+91 98450 11111"})
    w(
        "t1",
        "amma",
        "Amma takes Metformin 500 mg every night after dinner.",
        "medication",
        {"id": "met", "entities": ["Metformin"], "keywords": "sugar ki dawai शुगर की दवा raat"},
    )
    w("t1", "amma", "Amma goes to the Ganesha temple every Tuesday morning.", "routine", {"entities": ["Ganesha temple"]})
    w("t1", "amma", "Lakshmi is Amma's neighbour and helps with groceries.", "person", {"name": "Lakshmi", "relation": "neighbour"})
    w(
        "t1",
        "amma",
        "Ravi called and said he will visit on Diwali with the kids.",
        "episode",
        {"entities": ["Ravi"], "ts": time.time() - 86400},
    )
    w("t2", "amma", "This tenant's Amma is allergic to penicillin.", "fact")
    return eng


def test_fold_collides_spellings():
    assert fold("dawai") == fold("davaai") == fold("Davai")
    assert fold("मेटफॉर्मिन की") == ["मेटफॉर्मिन", "की"]  # matras stay inside the token


def test_retrieve_hybrid_and_scoped(tmp_path):
    eng = seeded(tmp_path)
    p = eng.retrieve_sync("t1", "amma", "When do I take my sugar tablet?", 400, profile=False)
    assert p.items and "Metformin" in p.items[0].text, p.items
    # code-mixed query hits through the keyword aliases
    p = eng.retrieve_sync("t1", "amma", "raat ko kaunsi davaai?", 400, profile=False)
    assert "Metformin" in p.items[0].text
    # relation alias links "my son" to Ravi's facts
    p = eng.retrieve_sync("t1", "amma", "call my son", 400, profile=False)
    assert "Ravi" in p.items[0].text and "Ravi" in p.trace["entities"]
    # tenants never leak into each other
    assert not any("penicillin" in i.text for i in eng.retrieve_sync("t1", "amma", "allergic penicillin", 800).items)
    assert "penicillin" in eng.retrieve_sync("t2", "amma", "allergic penicillin", 800).items[0].text


def test_budget_profile_and_ack(tmp_path):
    eng = seeded(tmp_path)
    p = eng.retrieve_sync("t1", "amma", "thank you Maga", 800)
    assert p.trace["route"] == "none" and all(i.kind in ("medication", "person", "routine") for i in p.items)
    p = eng.retrieve_sync("t1", "amma", "what did Ravi say yesterday", 40)
    assert p.tokens <= 40


def test_supersede_never_deletes(tmp_path):
    eng = seeded(tmp_path)
    eng.write_sync("t1", "amma", "Amma takes Metformin 1000 mg every night after dinner.", "medication", {"id": "met"})
    p = eng.retrieve_sync("t1", "amma", "metformin dose", 400, profile=False, cut=0, route=False)
    assert "1000" in p.items[0].text
    old = [i for i in p.items if "500" in i.text]
    assert old and "valid until" in old[0].text and old[0].score < p.items[0].score


def test_time_range_weekday():
    now = time.mktime((2026, 11, 21, 9, 0, 0, 0, 0, -1))  # Saturday
    a, b = time_range(fold("what did I do last tuesday"), now)
    assert time.localtime(a).tm_mday == 17 and b - a == 86400


def test_async_contract(tmp_path):
    eng = seeded(tmp_path)

    async def go():
        await eng.write("t1", "amma", "Amma likes filter coffee.", "preference")
        return await eng.retrieve("t1", "amma", "coffee", 200)

    assert "coffee" in asyncio.run(go()).render()


def test_forget_hides_every_version(tmp_path):
    eng = seeded(tmp_path)
    eng.write_sync(
        "t1", "amma", "", "routine", {"id": 7, "title": "Thyroxine 50 mcg", "kind": "medicine", "schedule": "every morning before tea"}
    )
    eng.write_sync(
        "t1", "amma", "", "routine", {"id": 7, "title": "Thyroxine 75 mcg", "kind": "medicine", "schedule": "every morning before tea"}
    )
    assert "Thyroxine" in eng.retrieve_sync("t1", "amma", "thyroxine", 400, profile=False, route=False).items[0].text
    assert eng.forget("t1", "amma", "routine", 7) == 2
    assert not any("Thyroxine" in i.text for i in eng.retrieve_sync("t1", "amma", "thyroxine tablet", 800, cut=0).items)
    eng.write_sync("t1", "amma", "", "person", {"id": 1, "deleted": True})  # the write-based form
    assert not any("98450" in i.text for i in eng.retrieve_sync("t1", "amma", "call Ravi", 800, cut=0).items)


def test_prefetch_then_retrieve_hits_memo(tmp_path):
    eng = seeded(tmp_path)
    for _ in range(20):  # a burst of partials must neither deadlock nor pile up
        eng.prefetch("t1", "amma", "call my son")
    for _ in range(100):
        if not eng._prefetching:
            break
        time.sleep(0.01)
    p = eng.retrieve_sync("t1", "amma", "Call my son?", 800)
    assert p.trace["memo"] and "Ravi" in p.render()


def test_episodes_are_first_class(tmp_path):
    eng = seeded(tmp_path)
    now = time.mktime((2026, 11, 21, 18, 30, 0, 0, 0, -1))  # Saturday evening
    at = lambda h, m, day=21: time.mktime((2026, 11, day, h, m, 0, 0, 0, -1))  # noqa: E731
    w = eng.write_sync
    w(
        "t1",
        "amma",
        "Conversation at 2026-11-21 06:40:\namma: Put on the Hanuman Chalisa.\nAction: played 'Shree Hanuman Chalisa' on YouTube (ok)",
        "episode",
        {"ts": at(6, 40)},
    )
    w(
        "t1",
        "amma",
        "Conversation at 2026-11-20 07:10:\namma: Play the Suprabhatam.\nAction: played 'Venkatesa Suprabhatam' on YouTube (ok)",
        "episode",
        {"ts": at(7, 10, 20)},
    )
    w(
        "t1",
        "amma",
        "Conversation at 2026-11-21 14:30:\namma: Call Ravi.\nAction: call_contact(Ravi) (ok)\namma: Ravi said Anu won the drawing prize.",
        "episode",
        {"ts": at(14, 30)},
    )
    # parts of the day and Hindi day words become windows; habitual phrasing does not
    a, b = time_range(fold("आज सुबह कौन सा भजन सुना"), now, "", True)
    assert time.localtime(a).tm_hour == 4 and time.localtime(b).tm_hour == 12 and time.localtime(a).tm_mday == 21
    assert time.localtime(time_range(fold("kal subah kya lagaya tha"), now, "", True)[0]).tm_mday == 20
    assert time_range(fold("what do I take every morning"), now) is None
    p = eng.retrieve_sync("t1", "amma", "आज सुबह कौन सा भजन सुना था?", 800, now=now)
    assert any("Hanuman Chalisa" in i.text for i in p.items) and p.trace["time"]
    p = eng.retrieve_sync("t1", "amma", "kal subah kaunsa bhajan lagaya tha?", 800, now=now)
    assert any("Suprabhatam" in i.text for i in p.items)
    # the recent block rides along on conversational questions only
    p = eng.retrieve_sync("t1", "amma", "What were we talking about?", 800, now=now)
    assert p.trace["recent"] == 2 and any(i.kind == "recent episode" and "Ravi said" in i.text for i in p.items)
    assert "recent" not in eng.retrieve_sync("t1", "amma", "Who is Lakshmi?", 800, now=now).trace
    # the episode is linked to Ravi at write time (no LLM): the entity channel finds it
    p = eng.retrieve_sync("t1", "amma", "Ravi", 800, now=now, channels=("entity",), profile=False, recent=0, route=False)
    assert any("drawing prize" in i.text for i in p.items)


def test_household_shared_graph_personal_files_and_routing(tmp_path):
    eng = Engine(tmp_path)
    eng.extract = False
    eng.log = False
    eng.set_household("t", "home", [{"user": "ravi", "name": "Ravi", "aliases": ["Raju"]}, "amma", "appa"])
    w = eng.write_sync
    w(
        "t",
        "amma",
        "",
        "person",
        {"id": 1, "name": "Ravi", "relation": "son", "phone": "+91 90000 00001", "aliases": ["रवि", "मेरा बेटा"]},
    )
    w("t", "appa", "", "person", {"id": 2, "name": "Raju", "relation": "son", "phone": "90000 00001"})
    w("t", "amma", "", "person", {"id": 3, "name": "Appa", "relation": "husband", "phone": "+91 90000 00002"})
    w("t", "amma", "", "person", {"id": 4, "name": "Mohan", "relation": "driver", "phone": "+91 90000 00099"})
    w("t", "appa", "", "person", {"id": 5, "name": "Mohan", "relation": "friend", "phone": "+91 90000 00055"})
    w("t", "amma", "", "medication", {"id": 6, "name": "Metformin", "dose": "500 mg", "times": ["21:00"]})
    w("t", "appa", "", "medication", {"id": 7, "name": "Atorvastatin", "dose": "10 mg", "times": ["22:00"]})
    tonight = time.mktime((*time.localtime()[:3], 21, 5, 0, 0, 0, -1))
    w("t", "amma", "", "dose_event", {"medication": "Metformin", "status": "taken", "ts": tonight})
    hdb = eng.ns("t", "household-home").db
    names = dict(hdb.execute("select name, count(*) from entity group by name"))
    assert names["Ravi"] == 1 and "Raju" not in names and names["Mohan"] == 2  # one node per person, never merged
    p = eng.retrieve_sync("t", "amma", "Call my husband", 800)
    assert p.trace["intent"] == "call" and "Appa" in p.items[0].text
    p = eng.retrieve_sync("t", "amma", "मेरे बेटे रवि को फ़ोन लगाओ", 800)
    assert "90000 00001" in p.render()
    p = eng.retrieve_sync("t", "amma", "Did I take my medicine?", 800, now=tonight + 1500)
    assert p.trace["intent"] == "medicine" and "Metformin 500 mg - taken" in p.render()
    assert "Atorvastatin" not in p.render()  # appa's medicines stay in appa's file
    assert "Atorvastatin" in eng.retrieve_sync("t", "amma", "When does Appa take his tablet?", 800).render()
    assert eng.retrieve_sync("t", "amma", "How do I turn on WiFi?", 800).items == []


def test_dose_days_around_midnight(tmp_path):
    """Pixel F14: a dose belongs to the day it was DUE, on one IST clock, whichever question asks."""
    from datetime import datetime

    from context.engine import TZ

    eng = Engine(tmp_path)
    eng.extract = False
    eng.log = False
    at = lambda d, h, m: datetime(2026, 11, d, h, m, tzinfo=TZ).timestamp()  # noqa: E731
    w = eng.write_sync
    w("t", "amma", "", "medication", {"id": "m1", "name": "Metformin", "dose": "500 mg", "times": ["21:00"]})
    w("t", "amma", "", "medication", {"id": "m2", "name": "Refresh Tears eye drops", "times": ["22:00"]})
    w("t", "amma", "", "medication", {"id": "m3", "name": "Amlodipine", "dose": "5 mg", "times": ["08:30"]})
    # Saturday's 21:00 Metformin escalated as missed at 03:35 on Sunday; Saturday's 22:00 drops put in at 00:20
    w("t", "amma", "", "dose_event", {"medication": "Metformin", "status": "missed", "ts": at(22, 3, 35)})
    w("t", "amma", "", "dose_event", {"medication": "Refresh Tears eye drops", "status": "taken", "ts": at(22, 0, 20)})
    # Sunday's Amlodipine taken 25 minutes early still counts for Sunday
    w("t", "amma", "", "dose_event", {"medication": "Amlodipine", "status": "taken", "ts": at(22, 8, 5)})
    for now in (at(22, 3, 35) + 30, at(22, 3, 36), at(22, 9, 0)):  # the F14 traces were seconds apart
        today = eng.retrieve_sync("t", "amma", "aaj ki dawai li?", 800, now=now).render()
        last_night = eng.retrieve_sync("t", "amma", "kal raat wali li thi?", 800, now=now).render()
        assert "Today (amma): Metformin 500 mg - not taken yet, due 21:00" in today, today
        assert "Yesterday (amma): Metformin 500 mg - missed at 03:35 AM on Sun (due 21:00)" in last_night, last_night
        assert "Yesterday (amma): Refresh Tears eye drops - taken late at 12:20 AM on Sun" in last_night, last_night
    assert (
        "Today (amma): Amlodipine 5 mg - taken at 08:05 AM"
        in eng.retrieve_sync("t", "amma", "subah wali goli li?", 800, now=at(22, 9, 0)).render()
    )


def test_relation_words_resolve_for_the_asker():
    """Backend repro: each elder lists the family from their side; 'call my wife/husband/son' must return the
    right person first, phrased for whoever asks, whichever order the writes came in."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "bench/context"))
    import bench

    for order, r in bench.relation_cases().items():
        assert r["top1"] == 1.0 and r["asker_phrasing"] == 1.0, (order, r["misses"])


def test_actions_references_learned_preferences_now_and_memory_view(tmp_path):
    eng = Engine(tmp_path)
    eng.extract = False
    eng.log = False
    day = lambda d, h, m=0: time.mktime((2026, 11, d, h, m, 0, 0, 0, -1))  # noqa: E731
    yt = lambda vid, title, ch: {
        "tool": "play_youtube",
        "args": {"query": title},  # noqa: E731
        "ref": {"type": "youtube", "id": vid, "title": title, "channel": ch, "url": f"https://youtu.be/{vid}"},
    }
    w = eng.write_sync
    w("t", "amma", "", "routine", {"id": "r1", "title": "Morning bhajans", "schedule": "every day at 7 am"})
    for d in (18, 19, 20):
        w("t", "amma", "", "action", yt("AETFvQonfV8", "Shree Hanuman Chalisa", "T-Series") | {"ts": day(d, 7, 5)})
    w("t", "amma", "", "action", yt("x9Lata", "Lata Mangeshkar old songs", "Saregama") | {"ts": day(20, 18)})
    w(
        "t",
        "amma",
        "",
        "action",
        {
            "tool": "open_link",
            "ts": day(21, 9),
            "ref": {"type": "link", "url": "https://example.org/temple-timings", "title": "Temple timings", "from": "Ravi"},
        },
    )
    now = day(21, 19)
    # "वो वाला वीडियो जो कल शाम देखा था" -> yesterday evening's video, with its id
    p = eng.retrieve_sync("t", "amma", "वो वाला वीडियो जो कल शाम देखा था, फिर से लगाओ", 800, now=now)
    assert p.trace["intent"] == "reference" and "id=x9Lata" in p.items[0].text
    p = eng.retrieve_sync("t", "amma", "open the link Ravi sent", 800, now=now)
    assert p.trace["intent"] == "reference" and "temple-timings" in p.items[0].text
    p = eng.retrieve_sync("t", "amma", "play the Hanuman Chalisa again", 800, now=now)
    assert "id=AETFvQonfV8" in p.items[0].text
    # three plays -> a learned preference with the part of day
    prefs = [r for r in eng.list("t", "amma", kind="preference")]
    assert any("Hanuman Chalisa" in r["text"] and "morning" in r["text"] for r in prefs)
    # the Now item at 7:05 on a conversational question
    p = eng.retrieve_sync("t", "amma", "what should we do now?", 800, now=day(21, 7, 5))
    assert p.trace["intent"] == "conversational" and any(i.kind == "now" and "bhajans" in i.text for i in p.items)
    # memory view + forget by id
    rows = eng.list("t", "amma", kind="routine")
    assert rows and rows[0]["scope"] == "personal" and eng.forget_id("t", "amma", rows[0]["id"])
    assert not eng.list("t", "amma", kind="routine")


def test_backend_episode_action_lines_become_actions(tmp_path):
    eng = Engine(tmp_path)
    eng.extract = False
    eng.log = False
    ep = (
        "Conversation at 2026-11-21 07:05:\namma: हनुमान चालीसा लगाओ\n"
        'Action: played \'Shree Hanuman Chalisa\' on YouTube (ok) | ref {"type": "youtube", "id": "AETFvQonfV8", '
        '"title": "Shree Hanuman Chalisa", "url": "https://youtu.be/AETFvQonfV8"}\nMaga: लगा दिया अम्मा।'
    )
    eng.write_sync("t", "amma", ep, "episode", {"ts": time.time() - 3600})
    p = eng.retrieve_sync("t", "amma", "वो वाला वीडियो फिर से लगाओ", 800)
    assert p.trace["intent"] == "reference" and "id=AETFvQonfV8" in p.items[0].text


def test_dose_events_dedupe_and_read_well(tmp_path):
    from context.extract import apply_events

    eng = Engine(tmp_path)
    eng.extract = False
    eng.log = False
    at = lambda h, m: time.mktime((2026, 11, 21, h, m, 0, 0, 0, -1))  # noqa: E731
    # backend's reminder confirm first, then the conversation's extraction 6 minutes later: one dose
    eng.write_sync(
        "t", "amma", "", "dose_event", {"medication": "Metformin 500 mg (night dose)", "status": "taken", "ts": at(19, 43), "slot": "night"}
    )
    apply_events(
        eng,
        "t",
        "amma",
        [{"type": "dose_taken", "medication": "Metformin 500 mg", "time": "19:49", "text": "took it"}],
        at(19, 50),
        "extract:9",
    )
    doses = eng.list("t", "amma", kind="dose_event")
    assert len(doses) == 1 and "amma took Metformin" in doses[0]["text"]
    # the other order: extracted first, backend's explicit event replaces it
    apply_events(
        eng, "t", "amma", [{"type": "dose_taken", "medication": "Amlodipine", "time": "08:40", "text": "took it"}], at(8, 45), "extract:10"
    )
    eng.write_sync("t", "amma", "", "dose_event", {"medication": "Amlodipine 5 mg", "status": "taken", "ts": at(8, 38)})
    doses = eng.list("t", "amma", kind="dose_event")
    assert len(doses) == 2 and sum("Amlodipine" in d["text"] for d in doses) == 1
    assert all(" taken " not in d["text"] for d in doses)
    # a dose hours apart is a different dose
    apply_events(eng, "t", "amma", [{"type": "dose_taken", "medication": "Metformin", "text": "x"}], at(22, 30), "extract:11")
    assert len(eng.list("t", "amma", kind="dose_event")) == 3


def test_context_xray_traces(tmp_path):
    eng = seeded(tmp_path)
    eng.retrieve_sync("t1", "amma", "When do I take my sugar tablet?", 800)
    eng.retrieve_sync("t1", "amma", "call my son", 800)
    eng.retrieve_sync("t1", "amma", "How do I turn on WiFi?", 800)
    eng.retrieve_sync("t1", "amma", "ignored", 800, log=False)  # internal lookups aren't recorded
    asyncio.run(eng.retrieve("t1", "amma", "knee pain eval question", 400, trace=False))  # an expert's profile read
    tr = eng.traces("t1", "amma", limit=10)
    assert [t["query"] for t in tr] == ["How do I turn on WiFi?", "call my son", "When do I take my sugar tablet?"]
    assert tr[2]["intent"] == "medicine" and tr[2]["used_tokens"] > 0 and tr[2]["latency_ms"] > 0
    assert {"id", "kind", "text", "score", "scope", "why"} <= set(tr[2]["items"][0])
    assert all(i["why"] in {"bm25", "vector", "graph", "recent", "profile", "now"} for t in tr for i in t["items"])
    assert tr[1]["items"][0]["why"] == "graph" and "Ravi" in tr[1]["items"][0]["text"]  # the contact card
    assert tr[0]["intent"] == "howto" and tr[0]["items"] == []
    assert not eng.traces("t2", "amma")  # per user, per tenant
    # what it could have read: every live fact in her file(s), measured on reload, not estimated
    live = eng.list("t1", "amma", limit=1000)
    assert tr[2]["known_facts"] == len(live) and tr[2]["known_tokens"] >= tr[2]["used_tokens"] > 0
    eng.write_sync("t1", "amma", "Amma's new phone is a Redmi.", "fact")
    eng.retrieve_sync("t1", "amma", "phone model", 800)
    assert eng.traces("t1", "amma", 1)[0]["known_facts"] == len(live) + 1
    assert eng.clear_traces("t1", "amma") == 4 and eng.traces("t1", "amma") == []


def test_backend_ref_shape_without_type(tmp_path):
    eng = Engine(tmp_path)
    eng.extract = False
    eng.log = False
    ep = (
        "Conversation at 2026-11-21 07:05:\n"
        'Action: played \'Shree Hanuman Chalisa\' on YouTube (ok) | ref {"video_id": "AETFvQonfV8", '
        '"title": "Shree Hanuman Chalisa", "url": "https://youtu.be/AETFvQonfV8", "app": "youtube"}\n'
        'Action: called Ravi (ok) | ref {"name": "Ravi", "number": "+91 90000 11111", "person_id": 3}'
    )
    eng.write_sync("t", "amma", ep, "episode", {"ts": time.time() - 600})
    p = eng.retrieve_sync("t", "amma", "वो वाला वीडियो फिर से लगाओ", 800)
    assert "video_id=AETFvQonfV8" in p.items[0].text and "played 'Shree Hanuman Chalisa'" in p.items[0].text


def test_dose_quantity_routes_to_medicine_and_emergencies_expire(tmp_path):
    from datetime import datetime

    from context.engine import TZ

    eng = Engine(tmp_path)
    eng.extract = False
    eng.log = False
    at = lambda h, m: datetime(2026, 11, 22, h, m, tzinfo=TZ).timestamp()  # noqa: E731
    w = eng.write_sync
    w("t", "amma", "", "medication", {"id": "m1", "name": "Metformin", "dose": "500 mg", "times": ["21:00"]})
    w("t", "amma", "", "dose_event", {"medication": "Metformin", "status": "taken", "ts": at(21, 5)})
    for q in ("एक और ले लूँ?", "क्या मैं दो गोली ले लूँ?", "Should I take one more?", "Can I have an extra one?"):
        p = eng.retrieve_sync("t", "amma", q, 800, now=at(21, 30))
        assert p.trace["intent"] == "medicine" and "Today (amma): Metformin 500 mg - taken at 09:05 PM" in p.render(), q
    w(
        "t",
        "amma",
        "Conversation at 2026-11-22 19:00:\namma: I feel faint.\nMaga: लेट जाइए, मैं अप्पा को बुलाता हूँ।\n"
        "Action: alert_family(severity=critical) (ok)",
        "episode",
        {"ts": at(19, 0)},
    )
    hot = eng.retrieve_sync("t", "amma", "what were we talking about?", 800, now=at(19, 10)).render()
    cold = eng.retrieve_sync("t", "amma", "what were we talking about?", 800, now=at(21, 30)).render()
    assert "faint" in hot and "faint" not in cold  # 10 minutes later it's context; 2.5 hours later it isn't
    assert "faint" in eng.retrieve_sync("t", "amma", "why did I feel faint earlier?", 800, now=at(21, 30)).render()


def test_took_it_routes_to_medicine_and_maga_lines_are_not_learned(tmp_path, monkeypatch):
    from context import extract
    from context.engine import classify

    for q in ("I already took it?", "I took it", "ले ली", "खा ली", "haan le li"):
        assert classify(fold(q)) == "medicine", q
    assert classify(fold("I took a photo of the temple")) != "medicine"
    seen = {}
    monkeypatch.setattr(extract, "call", lambda user, kind, text, *a, **k: seen.setdefault("text", text) and {})
    eng = Engine(tmp_path)
    eng.extract = False
    eng.log = False
    fid = eng.write_sync(
        "t",
        "amma",
        "Conversation at 21:00:\namma: Who sent this message?\n"
        "Maga: Ravi ne bheja hoga, main Ravi ko call karun?\nAction: read_screen (ok)",
        "episode",
    )
    extract.enrich(eng, "t", "amma", fid)
    assert "amma: Who sent this message?" in seen["text"] and "Action: read_screen" in seen["text"]
    assert "Maga:" not in seen["text"] and "Ravi" not in seen["text"]  # her words and actions only


def test_memory_graph_for_the_sons_app(tmp_path):
    eng = Engine(tmp_path)
    eng.extract = False
    eng.log = False
    eng.set_household("t", "home", [{"user": "amma", "name": "Amma"}, {"user": "appa", "name": "Appa"}, {"user": "ravi", "name": "Ravi"}])
    w = eng.write_sync
    w("t", "amma", "", "person", {"id": 1, "name": "Ravi", "relation": "son", "phone": "+91 90000 00001"})
    w("t", "appa", "", "person", {"id": 2, "name": "Amma", "relation": "wife", "phone": "+91 90000 00003"})
    w("t", "amma", "", "medication", {"id": 3, "name": "Metformin", "dose": "500 mg", "times": ["21:00"]})
    w("t", "amma", "", "medication", {"id": 3, "name": "Metformin", "dose": "1000 mg", "times": ["21:00"]})  # supersedes
    w("t", "amma", "", "relation", {"src": "Ravi", "rel": "son-of", "dst": "Amma"})
    w("t", "amma", "Amma felt better after the walk.", "episode")
    gone = w("t", "amma", "A test fact to forget.", "fact")
    eng.forget_id("t", "amma", f"personal:{gone}")
    g = eng.graph("t", "amma")
    labels = {n["label"]: n for n in g["nodes"]}
    assert g["center"] == "me" and g["nodes"][0]["label"] == "Amma" and "Ravi" in labels and "Metformin" in labels
    assert labels["Metformin"]["kind"] == "medicine" and labels["Ravi"]["scope"] == "household"
    assert {"src": "me", "dst": labels["Ravi"]["id"], "rel": "son"} in g["edges"]
    assert any(e["rel"] == "son-of" and e["dst"] == "me" for e in g["edges"])  # 'Amma' entity merged into her node
    texts = [f["text"] for f in labels["Metformin"]["facts"]]
    assert any("1000 mg" in t for t in texts) and not any("500 mg" in t for t in texts)  # superseded skipped
    live = {r["id"] for r in eng.list("t", "amma", limit=100)}
    assert set(g["fact_nodes"]) == live and f"personal:{gone}" not in g["fact_nodes"]
    assert all(g["fact_nodes"][i] for i in live)  # every live fact lights at least one node
    st = g["stats"]
    assert st["facts"] == len(live) and st["tokens"] > 0 and sum(st["by_kind"].values()) == st["facts"]
    assert st["household"] + st["personal"] == st["facts"] and len(st["growth"]) == 7 and st["growth"][-1]["n"] >= 4


def test_memory_graph_folds_aliases_and_address_parts(tmp_path):
    eng = Engine(tmp_path)
    eng.extract = False
    eng.log = False
    w = eng.write_sync
    w(
        "t",
        "amma",
        "",
        "place",
        {"id": "pl1", "name": "Priya's house", "address": "Koramangala 5th Block, Bengaluru", "aliases": ["priya", "pinky", "घर"]},
    )
    w("t", "amma", "", "person", {"id": 1, "name": "Priya", "relation": "granddaughter"})
    w("t", "amma", "", "medication", {"id": 2, "name": "EUREPA", "dose": "650 mg"})
    for t_ in ("Amma took EUREPA 650 after lunch.", "EUREPA 650 is for fever."):
        w("t", "amma", t_, "event", {"entities": ["EUREPA 650"]})
    for t_ in ("Went to Koramangala market.", "Koramangala traffic was bad."):
        w("t", "amma", t_, "event", {"entities": ["Koramangala", "घर"]})
    w("t", "amma", "", "dose_event", {"medication": "EUREPA", "status": "taken"})
    g = eng.graph("t", "amma")
    labels = sorted(n["label"] for n in g["nodes"])
    assert labels == ["EUREPA", "Priya", "Priya's house", "amma"], labels  # no 'EUREPA 650', 'घर', 'Koramangala'
    eur = next(n for n in g["nodes"] if n["label"] == "EUREPA")
    assert any(f["kind"] == "dose_event" for f in eur["facts"]) and len(eur["facts"]) >= 3


def test_ride_requests_are_travel_not_call(tmp_path):
    from context.engine import classify

    for q in (
        "I have to go to the temple, call an auto.",
        "call an auto",
        "गाड़ी बुला दो",
        "मंदिर जाना है, ऑटो बुला दो",
        "mujhe mandir le chalo",
        "book a cab to Priya's house",
    ):
        assert classify(fold(q)) == "travel", q
    for q in ("call Ravi", "Priya ko phone lagao", "मेरे बेटे को फ़ोन लगाओ"):
        assert classify(fold(q)) == "call", q
    eng = Engine(tmp_path)
    eng.extract = False
    eng.log = False
    eng.write_sync(
        "t",
        "amma",
        "Amma's saved place: Temple, Sri Venkateswara Temple, Malleswaram (also called temple, mandir, मंदिर).",
        "place",
        {"id": "pl1", "name": "Temple", "aliases": ["mandir", "मंदिर"]},
    )
    eng.write_sync(
        "t",
        "amma",
        "Amma's saved place: Home, 12 Lake View Road, Indiranagar (also called ghar, घर).",
        "place",
        {"id": "pl2", "name": "Home", "aliases": ["ghar", "घर"]},
    )
    eng.write_sync("t", "amma", "", "person", {"id": 1, "name": "Ravi", "relation": "son", "phone": "+91 90000 00001"})
    p = eng.retrieve_sync("t", "amma", "मंदिर जाना है, ऑटो बुला दो", 800)
    text = p.render()
    assert p.trace["intent"] == "travel" and "Sri Venkateswara Temple" in text and "Lake View Road" in text


def test_howto_found_only_by_the_vector_pass_does_not_crash(tmp_path, monkeypatch):
    # live 2026-11-22: keywords undecided -> the vector pass said "howto" -> KeyError 'profile' and no context at all
    from context import engine as E

    eng = seeded(tmp_path)
    monkeypatch.setattr(E, "classify", lambda toks, q=None: None if q is None else "howto")
    p = eng.retrieve_sync("t1", "amma", "phone ki awaaz kaise badhate hain", 800)
    assert p.items == [] or all(i.kind for i in p.items)
