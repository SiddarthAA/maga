import time

from api import family, store

B = "/v1/tenants/maga"


def test_brief_rules_llm_cache_and_fallback(client, monkeypatch):
    assert client.get(f"{B}/users/amma/brief").json()["brief"] == "A quiet day so far."  # empty logs: never invents
    calls = []

    async def fake(name, today, week):
        calls.append((name, today))
        return {"brief": "Calm morning: her BP tablet at 8, and a fake KYC SMS that Maga stopped.",
                "nudges": [{"text": "Ask her about Metformin", "why": "asked what Metformin is for on 21 and 22 Nov",
                            "action": {"label": "Call Amma", "kind": "call", "arg": "amma"}}, {"text": "no evidence"},
                           {"text": "No standing out from the last 7 days.", "why": "nothing notable"}]}
    monkeypatch.setattr(family, "llm_brief", fake)
    monkeypatch.setitem(client.app.state.v.real, "brain", True)
    store.insert("doses", tenant="maga", user="amma", medication="Amlodipine", status="taken", slot="morning", ts=time.time())
    b = client.get(f"{B}/users/amma/brief").json()
    assert b["source"] == "llm" and b["brief"].startswith("Calm morning") and len(b["nudges"]) == 1  # the one with a why
    assert b["nudges"][0]["why"] and calls[0][0] == "Amma" and "Amlodipine (morning): taken" in calls[0][1]["doses"][0]
    client.get(f"{B}/users/amma/brief")
    assert len(calls) == 1  # cached
    store.add_alert("maga", "amma", "critical", "Maga stopped a scam message to Amma on Messages.")
    client.get(f"{B}/users/amma/brief")
    assert len(calls) == 2  # an alert landed: the cache dropped

    async def slow(name, today, week):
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
