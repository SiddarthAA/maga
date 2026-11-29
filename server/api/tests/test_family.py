import time

from api import family, store

B = "/v1/tenants/maga"


def test_brief_rules_llm_cache_and_fallback(client, monkeypatch):
    assert client.get(f"{B}/users/amma/brief").json()["brief"] == "A quiet day so far."  # empty logs: never invents
    calls = []

    async def fake(name, today, pronouns=""):
        calls.append((name, today, pronouns))
        return {
            "brief": "Calm morning: news at today at 7:05 AM, her BP tablet at 8, and a fake KYC SMS that Maga stopped.",
            "nudges": [{"text": "an LLM nudge", "why": "ignored now"}],
        }

    monkeypatch.setattr(family, "llm_brief", fake)
    monkeypatch.setitem(client.app.state.v.real, "brain", True)
    store.insert("doses", tenant="maga", user="amma", medication="Amlodipine", status="taken", slot="morning", ts=time.time())
    b = client.get(f"{B}/users/amma/brief").json()
    assert b["source"] == "llm" and b["brief"].startswith("Calm morning") and b["nudges"] == []  # nudges are rules-only
    assert "at today at" not in b["brief"] and "news at 7:05 AM" in b["brief"]
    assert calls[0][0] == "Amma" and calls[0][1]["doses"][0].startswith("Amlodipine (morning): taken ")
    assert "today" not in calls[0][1]["doses"][0]  # today's facts carry bare times
    assert calls[0][2] == "they/them/their"
    client.get(f"{B}/users/amma/brief")
    assert len(calls) == 1  # cached
    store.add_alert("maga", "amma", "critical", "Maga stopped a scam message to Amma on Messages.")
    client.get(f"{B}/users/amma/brief")
    assert len(calls) == 2  # an alert landed: the cache dropped

    async def slow(name, today, pronouns=""):
        import asyncio

        await asyncio.sleep(10)

    monkeypatch.setattr(family, "llm_brief", slow)
    monkeypatch.setattr(family, "LLM_TIMEOUT_S", 0.1)
    store.insert("doses", tenant="maga", user="amma", medication="Metformin", status="missed", slot="night", ts=time.time())
    b = client.get(f"{B}/users/amma/brief").json()
    assert b == {"brief": "Took 1 of 2 medicines; 1 scam stopped.", "nudges": [], "ts": b["ts"], "source": "rules"}


def test_nudges_are_rules_from_the_rows(client):
    """Live bug: the LLM counted Maga's own reminder as her question, and nudged on a single missed dose."""
    client.post(f"{B}/users/amma/profile/medications", json={"name": "Metformin", "dose": "500 mg", "times": ["21:00"]})
    client.post(f"{B}/users/amma/profile/medications", json={"name": "Aspirin", "dose": "75 mg", "times": ["13:30"]})
    now = time.time()
    store.log_activity("maga", "amma", "turn", "What is Metformin for?")
    store.log_activity("maga", "amma", "action", "reminded her to take Metformin 500 mg (night)")  # Maga's line: never counted
    store.log_activity("maga", "amma", "turn", "I took my Metformin")  # not a question
    store.insert("doses", tenant="maga", user="amma", medication="Aspirin", status="missed", slot="afternoon", ts=now - 86400)
    assert family.nudges("maga", "amma") == []  # one question, one missed dose: no pattern
    store.log_activity("maga", "amma", "turn", "Metformin kis liye hai")
    store.insert("doses", tenant="maga", user="amma", medication="Aspirin", status="taken", slot="afternoon", ts=now, late=1)
    n = family.nudges("maga", "amma")
    assert [x["text"] for x in n] == ["Amma missed or took Aspirin late twice this week.", "Amma asked about Metformin twice this week."]
    assert n[0]["why"].startswith("yesterday at ") and "; today at " in n[0]["why"] and n[0]["action"]["kind"] == "remind"
    assert n[1]["why"].count("today at ") == 2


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


def test_brief_gives_one_dose_line_per_medicine_and_slot(client):
    """A test reminder left 'took Metformin at 11:03 AM and again late at 11:30 AM' (looked like a double dose)."""
    now = time.time()
    store.insert("doses", tenant="maga", user="amma", medication="Metformin", status="taken", slot="night", ts=now - 1800)
    store.insert("doses", tenant="maga", user="amma", medication="Metformin", status="taken", slot="night", ts=now, late=1)
    store.insert("doses", tenant="maga", user="amma", medication="Amlodipine", status="taken", slot="morning", ts=now - 900)
    doses = family.facts(client.app.state.v, "maga", "amma", family.midnight())["doses"]
    assert len(doses) == 2 and sum(d.startswith("Metformin (night)") for d in doses) == 1
    assert [d for d in doses if d.startswith("Metformin")][0].startswith("Metformin (night): taken late ")
