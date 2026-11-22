import time

from api import family, store

B = "/v1/tenants/maga"


def test_brief_rules_llm_cache_and_fallback(client, monkeypatch):
    assert client.get(f"{B}/users/amma/brief").json()["brief"] == "A quiet day so far."  # empty logs: never invents
    calls = []

    async def fake(name, today, week, pronouns=""):
        calls.append((name, today, pronouns))
        return {"brief": "Calm morning: her BP tablet at 8, and a fake KYC SMS that Maga stopped.",
                "nudges": [{"text": "Amma asked about Metformin twice", "why": "yesterday at 11:40 AM and today at 9:10 AM",
                            "action": {"label": "Call Amma", "kind": "call", "arg": "amma"}}, {"text": "no evidence"},
                           {"text": "No standing out from the last 7 days.", "why": "nothing notable"}]}
    monkeypatch.setattr(family, "llm_brief", fake)
    monkeypatch.setitem(client.app.state.v.real, "brain", True)
    store.insert("doses", tenant="maga", user="amma", medication="Amlodipine", status="taken", slot="morning", ts=time.time())
    b = client.get(f"{B}/users/amma/brief").json()
    assert b["source"] == "llm" and b["brief"].startswith("Calm morning") and len(b["nudges"]) == 1  # the one with a why
    assert b["nudges"][0]["why"] and calls[0][0] == "Amma" and "Amlodipine (morning): taken at today at " not in calls[0][1]["doses"][0]
    assert calls[0][1]["doses"][0].startswith("Amlodipine (morning): taken today at ") and calls[0][2] == "they/them/their"
    client.get(f"{B}/users/amma/brief")
    assert len(calls) == 1  # cached
    store.add_alert("maga", "amma", "critical", "Maga stopped a scam message to Amma on Messages.")
    client.get(f"{B}/users/amma/brief")
    assert len(calls) == 2  # an alert landed: the cache dropped

    async def slow(name, today, week, pronouns=""):
        import asyncio
        await asyncio.sleep(10)
    monkeypatch.setattr(family, "llm_brief", slow)
    monkeypatch.setattr(family, "LLM_TIMEOUT_S", 0.1)
    store.insert("doses", tenant="maga", user="amma", medication="Metformin", status="missed", slot="night", ts=time.time())
    b = client.get(f"{B}/users/amma/brief").json()
    assert b == {"brief": "Took 1 of 2 medicines; 1 scam stopped.", "nudges": [], "ts": b["ts"], "source": "rules"}


EN = {"रवि को फ़ोन लगाओ": "Call Ravi.", "भजन लगा दो": "Put on bhajans."}


def test_translate_batches_and_caches(client, monkeypatch):
    batches = []

    async def fake(texts):
        batches.append(list(texts))
        return [EN[t] for t in texts]
    monkeypatch.setattr(family, "llm_translate", fake)
    texts = ["रवि को फ़ोन लगाओ", "Call Ravi", "भजन लगा दो", "रवि को फ़ोन लगाओ", "bhajan laga do"]
    r = client.post("/v1/translate", json={"texts": texts, "to": "en"}).json()["texts"]
    assert r == ["Call Ravi.", "Call Ravi", "Put on bhajans.", "Call Ravi.", "bhajan laga do"]
    assert batches == [["रवि को फ़ोन लगाओ", "भजन लगा दो"]]  # one call, deduped, only Devanagari
    client.post("/v1/translate", json={"texts": ["भजन लगा दो"]})
    assert len(batches) == 1  # cached in sqlite
    assert client.post("/v1/translate", json={"texts": ["x"] * 41}).status_code == 422
    assert client.post("/v1/translate", json={"texts": ["x"], "to": "fr"}).status_code == 422


def test_translate_never_caches_a_non_english_answer(client, monkeypatch):
    async def echo(texts):
        return list(texts)  # the model echoed the Hindi
    monkeypatch.setattr(family, "llm_translate", echo)
    assert client.post("/v1/translate", json={"texts": ["रवि को फ़ोन लगाओ"]}).json()["texts"] == ["रवि को फ़ोन लगाओ"]
    assert store.one("select en from translations where src=?", "रवि को फ़ोन लगाओ") is None


def test_brief_days_are_human():
    import datetime as dt
    now = dt.datetime.now(family.TZ)
    yday = (now - dt.timedelta(days=1)).replace(hour=11, minute=40).timestamp()
    old = (now - dt.timedelta(days=3)).replace(hour=8, minute=0).timestamp()
    assert family.when(yday) == "yesterday at 11:40 AM"
    assert family.when(old) == f"on {(now - dt.timedelta(days=3)).strftime('%A')} at 8:00 AM"


def test_nudges_need_a_real_pattern():
    p = family.patterned
    assert p({"text": "Amma asked about Metformin twice.", "why": "yesterday at 11:40 AM; today at 9:10 AM"})
    assert not p({"text": "Amma asked about Metformin again.", "why": "Yesterday at 11:40 AM; no second question this week."})
    assert not p({"text": "Amma took her medicines on time.", "why": "today at 8:05 AM"})
    assert p({"text": "Amma mentioned knee pain.", "why": "today at 10:02 AM she said her knee hurts"})
