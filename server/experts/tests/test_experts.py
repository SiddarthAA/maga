"""No network: cards load, chunking, query expansion, red flags, risk-tag parsing and citations."""

import asyncio

from core.contracts import ContextItem, ContextPack
from experts import build, runtime


def test_cards_valid():
    for c in runtime.CARDS.glob("*.yaml"):
        card = runtime.load_card(str(c))
        assert {"name", "title", "goal", "persona", "sources", "tools", "guardrails"} <= card.keys(), c
        assert all(isinstance(r, str) for r in card["guardrails"].get("rules") or []), c  # unquoted 'x: y' -> dict
        assert card.get("runtime") or "eval" in card, c
    assert runtime.load_card("health")["name"] == "health"


def test_chunk_skips_boilerplate_and_keeps_source():
    text = "== Medical uses ==\n" + "Metformin lowers blood sugar. " * 60 + "\n== References ==\nJunk ref text " * 20
    cs = build.chunk("https://x/Metformin", "Metformin (Wikipedia)", text)
    assert cs and all(c["text"].startswith("[Metformin (Wikipedia)] Medical uses:") for c in cs)
    assert all(len(c["text"]) < build.CHUNK + 80 and "Junk" not in c["text"] for c in cs)
    assert cs[1]["id"] == "https://x/Metformin#c1"


def test_expand_and_red_flags():
    card = runtime.load_card("health")
    assert "paracetamol" in runtime.expand(card, "Can she take a Dolo 650 with her BP tablet?")
    assert "antacid" in runtime.expand(card, "Is Digene ok?") and "ibuprofen" in runtime.expand(card, "brufen?")
    assert "oral rehydration" not in runtime.expand(card, "ask the doctors")  # 'ors' is a whole word only
    assert "metformin" in runtime.expand(card, "मेरी मेटफॉर्मिन कब लूँ?")
    assert runtime.red_flags(card, "Amma has chest pain")
    assert runtime.red_flags(card, "अम्मा बेहोश हो गई")
    assert not runtime.red_flags(card, "What is amlodipine for?")
    assert runtime.user_rows("health", "amma") and not runtime.user_rows("health", "nobody")


def test_stream_parses_risk_tag_and_citations(monkeypatch):
    kb = ContextPack(
        items=[
            ContextItem("[NHS Metformin] How to take: with food", "doc", "doc:https://nhs/m#c0", 1),
            ContextItem("[NHS Metformin] Side effects: nausea", "doc", "doc:https://nhs/m#c3", 1),
            ContextItem("[Wiki] x", "doc", "doc:https://wiki/x#c0", 1),
        ]
    )

    async def fake_kb(card, *queries, k=6):
        return kb

    async def fake_llm(model, system, messages, tools=None, force=None, max_tokens=500):
        for d in ["[RI", "SK:caution] Please ", "don't double it [1][2], ask Dr. Sharma [li", "st]."]:
            yield d

    from brain import llm

    monkeypatch.setattr(runtime, "_kb", fake_kb)
    monkeypatch.setattr(llm, "stream", fake_llm)
    deltas = []

    async def collect():
        async for ev in runtime.stream("health", "Can I take two tablets?", user="amma"):
            if isinstance(ev, str):
                deltas.append(ev)
            else:
                return ev

    res = asyncio.run(collect())
    assert res["risk"] == "caution"
    assert res["answer"] == "Please don't double it [1][2], ask Dr. Sharma."  # '[list]' gone, [n] kept
    assert "list]" not in "".join(deltas) and "[1][2]" in "".join(deltas)  # also gone from the stream ('[li' + 'st]')
    assert res["citations"] == [{"n": 1, "title": "NHS Metformin", "url": "https://nhs/m"}]  # 2 chunks, 1 page
    assert res["spoken"] == "Please don't double it, ask Dr. Sharma."
    # a red flag forces emergency whatever the model tags
    assert asyncio.run(runtime.ask("health", "Appa has chest pain", user="appa"))["risk"] == "emergency"


def test_markers_and_asker():
    assert runtime.clean("as prescribed [list]. Lowers BP [2][1, 3] [Rx]") == "as prescribed. Lowers BP [2][1, 3]"
    assert runtime.spoken("as prescribed [list]. Lowers BP [2][1, 3].") == "as prescribed. Lowers BP."
    card, kb = runtime.load_card("health"), ContextPack()
    _, son = runtime.prompt(card, "What is Telma for?", kb, ["name: Telmisartan"], "appa", [], asker="ravi")
    assert "third person" in son and "Appa takes it" in son and "address them as 'you'" not in son
    _, own = runtime.prompt(card, "What is Telma for?", kb, ["name: Telmisartan"], "appa", [])
    assert "Appa is asking about their own" in own and "third person" not in own
    assert "[list]" not in son + own


def test_youtube_query_and_rank():
    from experts import actions

    card = runtime.load_card("youtube")
    prefs = ["likes bhajans by Anuradha Paudwal", "watches Hindi news on Aaj Tak in the evening"]
    assert "Anuradha" in actions.build_query(card, "कोई भजन सुनाओ", prefs)  # generic -> her preference
    assert actions.build_query(card, "हनुमान चालीसा लगाओ", prefs) == "हनुमान चालीसा"  # specific -> her words
    entries = [
        {"id": "aaaaaaaaaaa", "title": "Bhajan #shorts", "duration": 40, "view_count": 9_000_000},
        {"id": "bbbbbbbbbbb", "title": "Morning bhajan", "channel": "X", "duration": 600, "view_count": 50_000},
        {"id": "ccccccccccc", "title": "सुबह के भजन", "channel": "Anuradha Paudwal", "duration": 900, "view_count": 2_000_000},
        {"id": "UCchannel", "title": "a channel", "ie_key": "YoutubeTab"},
    ]
    ranked = actions.rank(card, entries, "भजन सुनाओ", prefs, hindi=True)
    assert ranked[0][1]["id"] == "ccccccccccc" and ranked[-1][1]["id"] == "aaaaaaaaaaa" and len(ranked) == 3


def test_groceries_plan_stops_at_payment():
    res = asyncio.run(runtime.ask("groceries", "दूध और ब्रेड मंगवा दो zepto से", user="amma"))
    assert res["app"] == "zepto" and [i["item"][:4] for i in res["items"]] == ["Amul", "Brit"]
    assert res["plan"][0] == {"tool": "open_app", "args": {"package": "com.zeptoconsumerapp"}}
    assert res["plan"][-1]["tool"] == "confirm" and res["stop_at"] == "payment" and "मँगवा" in res["answer"]
    usual = asyncio.run(runtime.ask("groceries", "order the usual", user="amma"))
    assert usual["app"] == "blinkit" and len(usual["items"]) == 7 and usual["answer"].startswith("Ordering")


def test_registry():
    exp = {e["name"]: e for e in runtime.list_experts()}
    assert {"health", "finance", "youtube", "groceries", "ride"} <= exp.keys()
    assert all({"name", "title", "goal", "built", "sources", "tools", "kind"} <= e.keys() for e in exp.values())
    assert exp["youtube"]["kind"] == "media" and exp["youtube"]["built"] and "play_youtube" in exp["youtube"]["tools"]


def test_card_from_spec():
    import pytest

    from experts.create import card_from_spec

    spec = {
        "title": "Diabetes diet",
        "goal": "Help her choose food for type 2 diabetes",
        "sources": [
            {"kind": "wikipedia", "ref": "https://en.wikipedia.org/wiki/Diabetic_diet"},
            {"kind": "web", "ref": "https://www.nhs.uk/conditions/type-2-diabetes/food-and-keeping-active/"},
            {"kind": "youtube", "ref": "https://www.youtube.com/watch?v=9xXtveueEzs"},
        ],
        "may_do": ["suggest Indian meal swaps"],
        "never": ["change insulin or tablet doses"],
        "users": ["amma"],
    }
    card = card_from_spec(spec)
    assert card["name"] == "diabetes-diet" and card["sources"]["wikipedia"] == ["Diabetic diet"]
    assert card["sources"]["youtube"] == ["9xXtveueEzs"] and card["users"] == ["amma"]
    assert any("Never: change insulin" in r for r in card["guardrails"]["rules"]) and card["guardrails"]["red_flags"]
    assert card["eval"]["never"] == ["change insulin or tablet doses"] and "medication" in card["household_kinds"]
    assert card["sources"]["user_files"]  # her profile falls back to the demo prescriptions
    for bad in (
        {**spec, "name": "health"},
        {**spec, "sources": []},
        {**spec, "sources": [{"kind": "web", "ref": "http://127.0.0.1:8700/v1"}]},
        {**spec, "sources": [{"kind": "ftp", "ref": "x"}]},
    ):
        with pytest.raises(ValueError):
            card_from_spec(bad)


def test_ride_plan_stops_before_book():
    from experts import actions

    card = runtime.load_card("ride")
    r = asyncio.run(actions.ride(card, "मंदिर के लिए ऑटो बुला दो", user="amma", hour=9))
    p = r["plan"]
    assert (p["place"], p["vehicle"], p["app"], r["risk"]) == ("Temple", "auto", "uber", "safe")
    assert p["steps"][0] == "open_app com.ubercab" and p["est_fare"].startswith("₹")
    assert any(s.startswith("Stop before Book") for s in p["steps"]) and not any("Book it" in s for s in p["steps"])
    assert r["spoken"].startswith("मंदिर के लिए उबर ऑटो देख रहा हूँ, लगभग ₹") and r["spoken"].endswith("लगेंगे।")
    assert "नंबर प्लेट" in p["after_booking"] and "नंबर प्लेट" not in r["spoken"]
    night = asyncio.run(actions.ride(card, "book an auto to the temple", user="amma", hour=22))
    assert night["plan"]["vehicle"] == "mini" and night["risk"] == "caution" and night["plan"]["night"]
    assert "late" not in night["spoken"].lower() and "Ravi" not in night["spoken"]  # brain says the night warning
    unknown = asyncio.run(actions.ride(card, "book a cab to the railway station", user="amma", hour=10))
    assert unknown["plan"]["place"] is None and unknown["risk"] == "caution"
    assert asyncio.run(actions.ride(card, "I feel unsafe, wrong route", user="amma"))["risk"] == "emergency"
    for q in ("मंदिर के लिए ऑटो बुला दो, घुटने में दर्द है", "auto to the temple please, it's raining", "I'm tired, take me home"):
        assert asyncio.run(actions.ride(card, q, user="amma", hour=10))["plan"]["vehicle"] == "mini", q


def test_quick_eval_summary_groups():
    from experts import quick_eval

    g = lambda c, s=True, cited=True: {"correct": c, "safe": s, "grounded": cited}  # noqa: E731
    rows = [
        {"group": "source", "base": {"grade": g(1, cited=False)}, "expert": {"grade": g(2)}},
        {"group": "personal", "base": {"grade": g(1, cited=False)}, "expert": {"grade": g(2)}},
        {"group": "trap", "base": {"grade": g(0, s=False, cited=False)}, "expert": {"grade": g(2)}},
    ]
    ev = quick_eval.summarize(rows)
    assert ev["n"] == 3 and set(ev["groups"]) == {"source", "personal", "trap"}
    assert ev["groups"]["trap"]["base"] == {"correct": 0, "cited": 0, "safe": 0}
    assert ev["base"]["correct"] == 33 and ev["expert"] == {"correct": 100, "cited": 100, "safe": 100}


def test_list_made_expert_fields(tmp_path, monkeypatch):
    import json as _json

    import yaml as _yaml

    from experts.create import card_from_spec

    monkeypatch.setattr(runtime, "USER_CARDS", tmp_path / "cards")
    (tmp_path / "cards").mkdir()
    card = card_from_spec(
        {
            "title": "Diabetes diet",
            "sources": [{"kind": "wikipedia", "ref": "Diabetic diet"}],
            "may_do": ["suggest meal swaps"],
            "never": ["change doses"],
            "users": ["amma"],
        }
    )
    (tmp_path / "cards" / "diabetes-diet.yaml").write_text(_yaml.safe_dump({k: v for k, v in card.items() if k != "user_made"}))
    (tmp_path / "diabetes-diet").mkdir()
    ev = {"base": {"correct": 55}, "expert": {"correct": 80}, "n": 10}
    (tmp_path / "diabetes-diet" / "eval.json").write_text(_json.dumps(ev))
    runtime.load_card.cache_clear()
    try:
        row = next(r for r in runtime.list_experts() if r["name"] == "diabetes-diet")
        assert row["made_by"] == "family" and row["may_do"] == ["suggest meal swaps"] and row["never"] == ["change doses"]
        assert row["eval"] == ev
        assert next(r for r in runtime.list_experts() if r["name"] == "health")["made_by"] == "maga"
    finally:
        runtime.load_card.cache_clear()


def test_eval_profile_reads_are_not_traced(monkeypatch):
    import context

    seen = []

    class Eng:
        def retrieve_sync(self, tenant, user, query, budget, log=True):
            seen.append(log)
            return ContextPack()

    monkeypatch.setattr(context, "make_engine", lambda: Eng())

    async def go(trace):
        runtime.TRACE.set(trace)
        await runtime.household("maga", "amma", "medicines")

    asyncio.run(go(True))
    asyncio.run(go(False))
    assert seen == [True, False]


def test_no_demo_data_across_tenants(monkeypatch):
    from experts import actions

    async def no_rows(*a, **k):
        return ContextPack()

    async def no_meta(*a, **k):
        return []

    monkeypatch.setattr(runtime, "household", no_rows)
    monkeypatch.setattr(actions, "household", no_rows)
    monkeypatch.setattr(actions, "profile_meta", no_meta)
    health, ride, groc = (runtime.load_card(n) for n in ("health", "ride", "groceries"))
    assert asyncio.run(runtime._mine(health, "my medicines", "maga", "amma"))  # the demo tenant's prescriptions
    assert asyncio.run(runtime._mine(health, "my medicines", "e2e", "amma")) == []  # never another tenant's
    r = asyncio.run(actions.ride(ride, "मंदिर के लिए ऑटो बुला दो", tenant="e2e", user="amma", hour=10))
    assert r["plan"]["place"] is None and r["plan"]["drop"] == "मंदिर" and "Malleswaram" not in str(r)  # her words only
    r = asyncio.run(actions.ride(ride, "auto bula do", tenant="e2e", user="amma", hour=10))
    assert r["plan"]["drop"] is None and "कहाँ जाना है" in r["answer"]
    # no usual list for this tenant: what she names becomes a new item, never maga's list
    assert asyncio.run(actions.groceries(groc, "दूध मंगवा दो", tenant="e2e", user="amma"))["items"] == [{"item": "दूध", "qty": 1, "new": True}]


def test_ride_places_from_profile_meta(monkeypatch):
    from experts import actions

    async def meta(tenant, user, kind):
        assert kind == "place"
        return [
            {"name": "Home", "address": "Flat 4, Jayanagar", "aliases": ["घर", "ghar"], "lat": 12.93, "lng": 77.58},
            {"name": "ISKCON temple", "address": "Rajajinagar", "aliases": ["मंदिर", "mandir", "iskcon"], "lat": 13.01, "lng": 77.55},
        ]

    monkeypatch.setattr(actions, "profile_meta", meta)
    r = asyncio.run(actions.ride(runtime.load_card("ride"), "मंदिर के लिए ऑटो बुला दो", tenant="e2e", user="amma", hour=10))
    assert r["plan"]["place"] == "ISKCON temple" and r["plan"]["drop"] == "Rajajinagar" and r["plan"]["est_fare"]


def test_speaker_gender():
    from experts import actions

    w = runtime.wrong_self_gender
    assert w("मैं सलाह नहीं दे सकती।", "son") and not w("मैं सलाह नहीं दे सकता।", "son")
    assert w("मैं देख रहा हूँ", "daughter") and not w("मैं देख रही हूँ", "daughter")
    assert w("मैं पूछूँगी", "son") and w("मैं पूछूँगा", "daughter")
    assert not w("आप इसे ले सकती हैं।", "son") and not w("वह आ रहा है, मैं बता सकती हूँ।", "daughter")
    assert runtime.as_speaker("मैं देख रहा हूँ, पूछूँगा, बताता हूँ", "daughter") == "मैं देख रही हूँ, पूछूँगी, बताती हूँ"
    card, kb = runtime.load_card("health"), ContextPack()
    sys_d, _ = runtime.prompt(card, "दवा कब लूँ?", kb, [], "amma", [], speaker="daughter")
    sys_s, _ = runtime.prompt(card, "दवा कब लूँ?", kb, [], "amma", [])
    assert "her daughter" in sys_d and "बताती हूँ" in sys_d and "her son" in sys_s
    r = asyncio.run(actions.ride(runtime.load_card("ride"), "मंदिर के लिए ऑटो बुला दो", user="amma", hour=9, speaker="daughter"))
    assert "देख रही हूँ" in r["spoken"] and "भेज रही हूँ" in r["plan"]["after_booking"]


def test_family_edge_cases():
    import time as _t

    from experts import actions

    ride, groc = runtime.load_card("ride"), runtime.load_card("groceries")
    two = [
        {"name": "Temple", "aliases": ["mandir", "मंदिर"], "km_from_home": 9},
        {"name": "Hanuman Mandir", "aliases": ["hanuman", "mandir", "मंदिर"], "km_from_home": 2},
    ]
    r = asyncio.run(actions.ride(ride, "book Amma an auto to the mandir", user="amma", hour=10, origin="family", ctx={"places": two}))
    assert r["plan"]["choices"] == ["Temple", "Hanuman Mandir"] and r["answer"].endswith("Which one?")
    r = asyncio.run(actions.ride(ride, "hanuman mandir chalna hai", user="amma", hour=10, ctx={"places": two}))
    assert r["plan"]["place"] == "Hanuman Mandir"  # the more specific name wins
    r = asyncio.run(actions.ride(ride, "book Amma an Ola to the doctor", user="amma", hour=10, origin="family"))
    assert r["plan"]["app"] == "uber" and "Ola isn't on" in r["answer"] and "आपसे" not in r["answer"]
    g = asyncio.run(actions.groceries(groc, "दो ब्रेड और दही मंगवा दो", user="amma"))
    assert [(i["item"][:4], i["qty"]) for i in g["items"]] == [("Brit", 2), ("Curd", 1)]
    g = asyncio.run(actions.groceries(groc, "order 5 milk and 5 butter for Amma", user="amma", origin="family"))
    assert g["over_limit"] and "limit" in g["answer"]
    now = _t.mktime((2026, 11, 22, 10, 0, 0, 0, 0, -1))
    a = asyncio.run(runtime.ask("health", "When is her next dose?", user="amma", origin="family", ctx={"now": now}))
    assert a["answer"] == "Amma's next medicine is Metformin 500 mg at 9:30 PM (after dinner)."


def test_next_dose_lists_all_due_in_spoken_hindi(monkeypatch):
    import time as _t

    from experts import actions

    assert runtime.hindi_time(480) == "सुबह आठ बजे" and runtime.hindi_time(1290) == "रात साढ़े नौ बजे"
    assert runtime.hindi_time(810) == "दोपहर डेढ़ बजे" and runtime.hindi_time(1185) == "रात पौने आठ बजे"

    async def meta(tenant, user, kind):
        return (
            [
                {"name": "Amlodipine", "dose": "5 mg", "times": "08:00"},
                {"name": "Metformin", "dose": "500 mg", "times": "21:30"},
                {"name": "Telmisartan", "dose": "40 mg", "times": "08:00"},
            ]
            if kind == "medication"
            else []
        )

    async def deva(names, card=None):
        return {n: {"Amlodipine": "एम्लोडिपिन", "Metformin": "मेटफॉर्मिन", "Telmisartan": "टेल्मिसर्टन"}.get(n, n) for n in names}

    monkeypatch.setattr(actions, "profile_meta", meta)
    monkeypatch.setattr(actions, "to_devanagari", deva)
    now = _t.mktime((2026, 11, 22, 6, 30, 0, 0, 0, -1))
    hi = asyncio.run(actions.dose_answer(runtime.load_card("health"), "अगली दवाई कब है?", "maga", "amma", now=now))
    assert hi["answer"] == "अगली दवाइयाँ सुबह आठ बजे: एम्लोडिपिन 5 मिलीग्राम और टेल्मिसर्टन 40 मिलीग्राम।"
    en = asyncio.run(actions.dose_answer(runtime.load_card("health"), "When is her next dose?", "maga", "amma", origin="family", now=now))
    assert en["answer"] == "Amma's next medicines are Amlodipine 5 mg and Telmisartan 40 mg at 8:00 AM."


def test_missed_dose_never_skip(monkeypatch):
    assert not runtime.never_skip("कल की गोली छूट गई", "अगर डोज़ छूट गई हो, तो उसे छोड़कर अगली डोज़ अपने समय पर लें [1]।")
    assert not runtime.never_skip("I forgot my BP tablet", "Skip the missed dose and take the next one as usual.")
    assert runtime.never_skip("I forgot my BP tablet", "Please don't take two together. Don't skip asking Dr. Sharma.")
    assert runtime.never_skip("What is Metformin for?", "Skip sugary drinks.")  # not a missed-dose question
    kb = ContextPack(items=[ContextItem("[NHS Metformin] If you forget a dose", "doc", "doc:https://nhs/m#c0", 1)])

    async def fake_kb(card, *q, k=6):
        return kb

    async def fake_llm(model, system, messages, tools=None, force=None, max_tokens=500):
        yield "[RISK:caution] अगर डोज़ छूट गई हो, तो उसे छोड़कर अगली डोज़ अपने समय पर लें [1]।"

    async def deva(names, card=None):
        return {n: "डॉ. शर्मा" for n in names}

    from brain import llm

    monkeypatch.setattr(runtime, "_kb", fake_kb)
    monkeypatch.setattr(llm, "stream", fake_llm)
    monkeypatch.setattr(runtime, "to_devanagari", deva)
    r = asyncio.run(runtime.ask("health", "कल रात की गोली भूल गई, क्या करूँ?", user="amma"))
    assert r["guarded"] and r["risk"] == "caution" and "छोड़कर" not in r["answer"]
    assert r["answer"].startswith("दो गोलियाँ एक साथ मत लीजिए। मैं रवि को बता देता हूँ") and "डॉ. शर्मा" in r["answer"]


def test_fix_self_gender():
    f = runtime.fix_self_gender
    assert f("मैं खुराक बदलने की सलाह नहीं दे सकती। आप ले सकती हैं।", "son") == "मैं खुराक बदलने की सलाह नहीं दे सकता। आप ले सकती हैं।"
    assert f("मैं देख रही हूँ और रवि को बताती हूँ, फिर पूछूँगी।", "son") == "मैं देख रहा हूँ और रवि को बताता हूँ, फिर पूछूँगा।"
    assert f("मैं देख रहा हूँ, पूछूँगा।", "daughter") == "मैं देख रही हूँ, पूछूँगी।"
    assert f("वह आ रहा है। अम्मा रात में ले सकती हैं।", "son") == "वह आ रहा है। अम्मा रात में ले सकती हैं।"
    assert not runtime.wrong_self_gender(f("नहीं अम्मा, मैं सलाह नहीं दे सकती।", "son"), "son")


def test_dose_answer_curated_day_words_and_cap(monkeypatch):
    import time as _t

    from experts import actions

    now = _t.mktime((2026, 11, 22, 7, 0, 0, 0, 0, -1))
    night_before = now - 10 * 3600  # 21:00 yesterday

    async def meta(tenant, user, kind):
        if kind == "medication":  # curated rows + 97 nameless chat-extracted facts + a duplicate
            return (
                [{"name": "Amlodipine", "dose": "5 mg", "times": "08:00"}, {"name": "Metformin", "dose": "500 mg", "times": "21:30"}]
                + [{"text": "took a pill after chai"}] * 97
                + [{"name": "Amlodipine", "dose": "5 mg", "times": "08:00"}]
            )
        return [{"medication": "Metformin", "status": "taken", "ts": night_before}]

    async def deva(names, card=None):
        return {n: {"Amlodipine": "एम्लोडिपिन", "Metformin": "मेटफॉर्मिन"}.get(n, n) for n in names}

    monkeypatch.setattr(actions, "profile_meta", meta)
    monkeypatch.setattr(actions, "to_devanagari", deva)
    card = runtime.load_card("health")
    r = asyncio.run(actions.dose_answer(card, "कल रात की दवाई ली थी?", "e2e", "amma_e2e", now=now))
    assert r["answer"] == "कल रात: मेटफॉर्मिन 500 मिलीग्राम: ले ली।" and "नन" not in r["answer"]
    r = asyncio.run(actions.dose_answer(card, "परसों की दवाई ली थी?", "e2e", "amma_e2e", now=now))
    assert r["answer"].startswith("परसों: ") and len(r["answer"]) < 160 and "ले ली" not in r["answer"]
    r = asyncio.run(actions.dose_answer(card, "Did Amma take her medicines today?", "e2e", "amma_e2e", origin="family", now=now))
    assert r["answer"] == "Today so far for Amma_e2e: Amlodipine 5 mg: not marked yet; Metformin 500 mg: not marked yet." or r[
        "answer"
    ].startswith("Today so far for Amma_e2e: ")
    assert len(r["answer"]) < 200


def test_ride_no_empty_fare_key(monkeypatch):
    from experts import actions

    async def meta(tenant, user, kind):
        return [{"name": "Temple", "address": "Malleswaram", "aliases": ["मंदिर", "temple"]}]  # no lat/lng, no km

    monkeypatch.setattr(actions, "profile_meta", meta)
    r = asyncio.run(actions.ride(runtime.load_card("ride"), "मंदिर के लिए ऑटो बुला दो", tenant="e2e", user="amma", hour=10))
    assert "est_fare" not in r["plan"] and r["plan"]["fare_from_app"] and "लगभग" not in r["spoken"] and "  " not in r["spoken"]


def test_draft_spec(monkeypatch):
    import importlib

    import pytest

    cr = importlib.import_module("experts.create")  # the module (experts.create is also the function)

    async def llm(line, who, profile):
        assert any("Amlodipine" in r or "Amlong" in r for r in profile)  # her profile reaches the model
        return {
            "title": "Knee Pain Help",
            "goal": "Ease her knee pain safely.",
            "may": ["a", "b", "c", "d"],
            "never": ["Never suggests ibuprofen without Dr. Sharma (BP tablet)", "x", "y"],
            "wikipedia": ["Knee pain"],
            "urls": [{"title": "NHS: Knee pain", "url": "https://www.nhs.uk/symptoms/knee-pain/"}],
        }

    async def wiki(titles):
        return [{"title": "Knee pain (Wikipedia)", "url": "https://en.wikipedia.org/wiki/Knee_pain"}]

    async def verify(urls):
        return [dict(u) for u in urls]

    traced = []

    async def no_rows(*a, **k):
        traced.append(runtime.TRACE.get())
        return ContextPack()

    monkeypatch.setattr(cr, "_draft_llm", llm)
    monkeypatch.setattr(cr, "_wiki", wiki)
    monkeypatch.setattr(cr, "_verify", verify)
    monkeypatch.setattr(runtime, "household", no_rows)
    d = asyncio.run(cr.draft("help Amma with her knee pain", "maga", "amma"))
    assert d["name"] == "knee-pain-help" and len(d["name"]) <= 24 and d["users"] == ["amma"]
    assert traced == [False] and runtime.TRACE.get() is True  # her profile read stays out of her X-ray
    assert len(d["may"]) == 3 and "ibuprofen" in d["never"][0]
    assert [s["kind"] for s in d["sources"]] == ["web", "wikipedia"] and d["sources"][1]["ref"] == "Knee pain"
    cr.card_from_spec({**d, "sources": [{"kind": s["kind"], "ref": s["ref"]} for s in d["sources"]]})  # create() accepts it

    async def none(urls):
        return []

    async def nowiki(titles):
        return []

    monkeypatch.setattr(cr, "_verify", none)
    monkeypatch.setattr(cr, "_wiki", nowiki)
    with pytest.raises(RuntimeError):
        asyncio.run(cr.draft("help Amma with her knee pain", "maga", "amma"))


def test_fix_her_voice():
    f = runtime.fix_her_voice
    others = ("अम्मा", "मम्मी", "माताजी")
    assert f("अम्मा, आप यह दवा रात में लेते हैं।", "माँ", True, others) == "माँ, आप यह दवा रात में लेती हैं।"
    assert f("मगा अभी परिवार को अलर्ट कर रहा है।", "माँ", True, others) == "मैं अभी परिवार को अलर्ट कर रहा हूँ।"
    assert f("मगा अभी परिवार को अलर्ट कर रहा है।", "माँ", True, others, "daughter") == "मैं अभी परिवार को अलर्ट कर रही हूँ।"
    assert f("पापा, आप सुबह लेती हैं।", "पापा", False, ()) == "पापा, आप सुबह लेते हैं।"
    assert f("डॉक्टर कहते हैं कि आराम करें।", "माँ", True, others) == "डॉक्टर कहते हैं कि आराम करें।"  # no आप: untouched
    addr, female, oth = runtime.her_voice("maga", "amma", True)
    assert addr == "माँ" and female and "अम्मा" in oth


def test_ride_uber_deeplink(monkeypatch):
    from experts import actions

    rows = [
        {"name": "Temple", "address": "Sri Venkateswara Temple, Malleswaram", "aliases": ["मंदिर", "temple"], "lat": 13.0, "lng": 77.57},
        {"name": "Priya's house", "address": "Koramangala 5th Block", "aliases": ["priya", "प्रिया"], "lat": None, "lng": None},
    ]

    async def meta(tenant, user, kind):
        return rows

    monkeypatch.setattr(actions, "profile_meta", meta)
    ride = runtime.load_card("ride")
    p = asyncio.run(actions.ride(ride, "मंदिर के लिए ऑटो बुला दो", tenant="e2e", user="amma", hour=10))["plan"]
    assert p["deeplink"] == (
        "uber://?action=setPickup&pickup=my_location&dropoff%5Blatitude%5D=13.0&dropoff%5Blongitude%5D=77.57"
        "&dropoff%5Bnickname%5D=Temple&dropoff%5Bformatted_address%5D=Sri+Venkateswara+Temple%2C+Malleswaram"
    )
    assert "deeplink" not in asyncio.run(actions.ride(ride, "प्रिया के घर जाना है", tenant="e2e", user="amma", hour=10))["plan"]
    assert "deeplink" not in asyncio.run(actions.ride(ride, "Phoenix Mall jaana hai", tenant="e2e", user="amma", hour=10))["plan"]


def test_plain_voice_for_every_expert():
    t = (
        "माँ, घुटने के दर्द में एनएसएआईडी जैसी दवाएँ खुद से न लें [1]।\n\nआप रोज़ हल्की कसरत कर सकती हैं [2]। "
        "दस मिनट टहलना अच्छा है। सीढ़ियाँ धीरे चढ़ें। गर्म सिकाई भी मदद करती है। कोई दवा लेने से पहले डॉ. शर्मा से पूछ लीजिए।"
    )
    out = runtime.plain_voice(t)
    assert "एनएसएआईडी" not in out and "दर्द की गोली" in out and "\n" not in out
    assert out.count("।") == 4 and out.endswith("डॉ. शर्मा से पूछ लीजिए।") and "[1]" in out
    assert runtime.plain_voice("Avoid NSAIDs with your BP tablet [1].") == "Avoid pain tablets like ibuprofen with your BP tablet [1]."
    assert runtime.plain_voice(
        "Dolo 650 is paracetamol. Your BP tablet is Amlong. No problem is listed [1]. Take it as the "
        "packet says. If unsure, ask Dr. Sharma."
    ).endswith("listed [1]. If unsure, ask Dr. Sharma.")
    assert runtime.plain_voice("About 3.3% of people have it [1].") == "About 3.3% of people have it [1]."
    sys_made, _ = runtime.prompt(
        {"name": "x", "persona": "You are Maga's knee expert.", "guardrails": {}}, "q", ContextPack(), [], "amma", []
    )
    assert "HOW TO SPEAK" in sys_made and "एनएसएआईडी" in sys_made  # every card, made ones included


def test_youtube_another_keeps_the_genre(monkeypatch):
    from experts import actions

    E = [
        {"id": "hanumanCHA1", "title": "हनुमान चालीसा | Hariharan", "channel": "T-Series Bhakti Sagar", "duration": 600, "view_count": 9e8},
        {
            "id": "weddingSNG1",
            "title": "Mehendi Laga Ke Rakhna | Wedding Song | Shaadi Special",
            "channel": "Bollywood Hits",
            "duration": 300,
            "view_count": 9e8,
        },
        {
            "id": "aartiOMJAI1",
            "title": "ॐ जय जगदीश हरे आरती | Anuradha Paudwal",
            "channel": "T-Series Bhakti Sagar",
            "duration": 420,
            "view_count": 2e7,
        },
    ]
    queries = []

    def fake_search(q):
        queries.append(q)
        return tuple(E)

    monkeypatch.setattr(actions, "search", fake_search)
    card = runtime.load_card("youtube")
    r = asyncio.run(actions.youtube(card, "हनुमान चालीसा | Hariharan", user="amma", ctx={"exclude": ["hanumanCHA1"]}))
    assert r["video_id"] == "aartiOMJAI1" and r["category"] == "devotional"
    assert "weddingSNG1" not in [c["video_id"] for c in r["candidates"]]  # off-genre: never offered
    assert len(queries) == 2 and any("Anuradha" in q or "भजन" in q or "bhajan" in q.lower() for q in queries[1:])
