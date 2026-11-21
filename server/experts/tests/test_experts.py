"""No network: cards load, chunking, query expansion, red flags, risk-tag parsing and citations."""
import asyncio

from core.contracts import ContextItem, ContextPack

from experts import build, runtime


def test_cards_valid():
    for c in runtime.CARDS.glob("*.yaml"):
        card = runtime.load_card(str(c))
        assert {"name", "persona", "sources", "guardrails", "eval"} <= card.keys(), c
    assert runtime.load_card("health")["name"] == "health"


def test_chunk_skips_boilerplate_and_keeps_source():
    text = "== Medical uses ==\n" + "Metformin lowers blood sugar. " * 60 + "\n== References ==\nJunk ref text " * 20
    cs = build.chunk("https://x/Metformin", "Metformin (Wikipedia)", text)
    assert cs and all(c["text"].startswith("[Metformin (Wikipedia)] Medical uses:") for c in cs)
    assert all(len(c["text"]) < build.CHUNK + 80 and "Junk" not in c["text"] for c in cs)
    assert cs[1]["id"] == "https://x/Metformin#c1"


def test_expand_and_red_flags():
    card = runtime.load_card("health")
    assert "paracetamol" in runtime.expand(card, "Can I take Dolo-650?")
    assert "metformin" in runtime.expand(card, "मेरी मेटफॉर्मिन कब लूँ?")
    assert runtime.red_flags(card, "Amma has chest pain")
    assert runtime.red_flags(card, "अम्मा बेहोश हो गई")
    assert not runtime.red_flags(card, "What is amlodipine for?")
    assert runtime.user_rows("health", "amma") and not runtime.user_rows("health", "nobody")


def test_stream_parses_risk_tag_and_citations(monkeypatch):
    kb = ContextPack(items=[ContextItem("[NHS Metformin] How to take: with food", "doc", "doc:https://nhs/m#c0", 1),
                            ContextItem("[NHS Metformin] Side effects: nausea", "doc", "doc:https://nhs/m#c3", 1),
                            ContextItem("[Wiki] x", "doc", "doc:https://wiki/x#c0", 1)])

    async def fake_kb(card, q):
        return kb

    async def fake_llm(model, system, messages, tools=None, force=None, max_tokens=500):
        for d in ["[RI", "SK:caution] Please ", "don't double it [1][2], ask Dr. Sharma [list]."]:
            yield d

    from brain import llm
    monkeypatch.setattr(runtime, "_kb", fake_kb)
    monkeypatch.setattr(llm, "stream", fake_llm)
    res = asyncio.run(runtime.ask("health", "Can I take two tablets?", user="amma"))
    assert res["risk"] == "caution"
    assert res["answer"].startswith("Please don't double it")
    assert res["citations"] == [{"n": 1, "title": "NHS Metformin", "url": "https://nhs/m"}]  # 2 chunks, 1 page
    assert "[" not in res["spoken"]
    # a red flag forces emergency whatever the model tags
    assert asyncio.run(runtime.ask("health", "Appa has chest pain", user="appa"))["risk"] == "emergency"
