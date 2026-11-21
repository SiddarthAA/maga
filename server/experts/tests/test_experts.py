"""No network: cards load, chunking, query expansion, red flags, risk-tag parsing and citations."""
import asyncio

from core.contracts import ContextItem, ContextPack

from experts import build, runtime


def test_cards_valid():
    for c in runtime.CARDS.glob("*.yaml"):
        card = runtime.load_card(str(c))
        assert {"name", "title", "goal", "persona", "sources", "tools", "guardrails"} <= card.keys(), c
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
    kb = ContextPack(items=[ContextItem("[NHS Metformin] How to take: with food", "doc", "doc:https://nhs/m#c0", 1),
                            ContextItem("[NHS Metformin] Side effects: nausea", "doc", "doc:https://nhs/m#c3", 1),
                            ContextItem("[Wiki] x", "doc", "doc:https://wiki/x#c0", 1)])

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
    _, son = runtime.prompt(card, "What is Telma for?", kb, ["name: Telmisartan"], "appa", [], asker="siddarth")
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
    entries = [{"id": "aaaaaaaaaaa", "title": "Bhajan #shorts", "duration": 40, "view_count": 9_000_000},
               {"id": "bbbbbbbbbbb", "title": "Morning bhajan", "channel": "X", "duration": 600, "view_count": 50_000},
               {"id": "ccccccccccc", "title": "सुबह के भजन", "channel": "Anuradha Paudwal", "duration": 900, "view_count": 2_000_000},
               {"id": "UCchannel", "title": "a channel", "ie_key": "YoutubeTab"}]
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
