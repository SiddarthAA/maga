B = "/v1/tenants/maga"


def test_seed_and_people_crud_feeds_context(client):
    assert client.get("/healthz").json()["ok"]
    assert {u["id"]: u["role"] for u in client.get(f"{B}/users").json()} == {"amma": "elder", "ravi": "guardian"}
    people = client.get(f"{B}/users/amma/people").json()
    assert [p["name"] for p in people] == ["Ravi", "Priya", "Dr. Sharma", "Lakshmi"]
    assert len(client.get(f"{B}/users/amma/routines").json()) == 4
    engine = client.app.state.v.engine
    assert [w[3] for w in engine.written].count("person") == 4  # seed taught the context engine

    p = client.post(f"{B}/users/amma/people", json={"name": "Meena", "relation": "daughter", "aliases": ["Meenu"]}).json()
    assert p["aliases"] == ["Meenu"]
    p = client.patch(f"{B}/users/amma/people/{p['id']}", json={"phone": "+91 1"}).json()
    assert p["phone"] == "+91 1" and p["relation"] == "daughter"
    last = engine.written[-1]
    assert last[3] == "person" and last[4]["relation"] == "daughter" and last[4]["phone"] == "+91 1" and last[4]["id"] == p["id"]
    assert client.patch(f"{B}/users/amma/people/{p['id']}", json={"aliases": "x"}).status_code == 422
    assert client.delete(f"{B}/users/amma/people/{p['id']}").json()["ok"]
    assert engine.written[-1][3:] == ("person", {"id": p["id"], "deleted": True})  # tombstone supersedes the fact
    assert client.get(f"{B}/users/amma/people/{p['id']}").status_code == 404


def test_routines_settings_consent_alerts(client):
    r = client.post(f"{B}/users/amma/routines", json={"title": "Walk", "kind": "habit", "schedule": "6 PM"}).json()
    assert client.app.state.v.engine.written[-1][3] == "routine"
    assert client.patch(f"{B}/users/amma/routines/{r['id']}", json={"schedule": "7 PM"}).json()["schedule"] == "7 PM"

    s = client.patch(f"{B}/users/amma/settings", json={"mode": "auto", "spend_limit": 100}).json()
    assert s["mode"] == "auto" and s["spend_limit"] == 100 and "allowed_apps" in s
    assert client.get(f"{B}/users/amma").json()["mode"] == "auto"

    c = client.post(f"{B}/consent", json={"who": "ravi", "what": "voice_clone", "sample_ref": "s3://x"}).json()
    assert client.patch(f"{B}/consent/{c['id']}", json={"revoked": True}).json()["revoked_at"]

    a = client.post(f"{B}/alerts", json={"user": "amma", "severity": "info", "text": "hi"}).json()
    assert client.get(f"{B}/alerts", params={"since": a["ts"] - 1}).json()[-1]["id"] == a["id"]
    assert client.get(f"{B}/alerts", params={"since": a["ts"]}).json() == []
    assert client.patch(f"{B}/alerts/{a['id']}", json={"acked": True}).json()["acked"] is True
    assert client.post(f"{B}/alerts", json={"user": "amma", "severity": "loud", "text": "x"}).status_code == 422


def test_photos_listing_and_traversal(client, tmp_path):
    assert set(client.get(f"{B}/photos").json()) == {"Ravi", "Priya", "Lakshmi"}  # placeholders until real ones exist
    d = tmp_path / "family/photos/Priya"
    d.mkdir(parents=True)
    (d / "a.jpg").write_bytes(b"\xff\xd8jpeg")
    (d / "notes.txt").write_text("secret")
    listing = client.get(f"{B}/photos", params={"person": "priya"}).json()
    assert listing == {"Priya": [f"{B}/photos/Priya/a.jpg"]}
    assert client.get(listing["Priya"][0]).content == b"\xff\xd8jpeg"
    assert client.get(f"{B}/photos/Priya/notes.txt").status_code == 404
    assert client.get(f"{B}/photos/..%2F..%2Fmaga.db/x.jpg").status_code == 404


def test_local_seed_and_telegram(tmp_path, monkeypatch):
    import json
    import time

    from fastapi.testclient import TestClient

    from api import app as appmod, store
    monkeypatch.setattr(store, "PATH", tmp_path / "maga.db")
    (tmp_path / "seed.local.json").write_text(json.dumps({"people": [{"name": "Kavya", "relation": "daughter"}]}))
    sent = []
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    monkeypatch.setattr(store, "TG_LAST", {})
    monkeypatch.setattr(store.httpx, "post", lambda url, json, timeout: sent.append(json) or type("R", (), {"status_code": 200}))
    with TestClient(appmod.app) as c:
        assert [p["name"] for p in c.get(f"{B}/users/amma/people").json()] == ["Kavya"]
        assert len(c.get(f"{B}/users/amma/routines").json()) == 4  # keys it doesn't override stay fake
        c.post(f"{B}/alerts", json={"user": "amma", "severity": "critical", "text": "chest pain"})
        for _ in range(50):
            if sent:
                break
            time.sleep(0.02)
    assert sent == [{"chat_id": "42", "text": "Maga alert: chest pain"}]  # no severity words for the family


def test_households_and_profile_feed_the_engine(client):
    engine = client.app.state.v.engine
    hs = client.get(f"{B}/households").json()
    assert hs[0]["id"] == "home" and {m["id"] for m in hs[0]["members"]} == {"amma", "ravi"}
    ids = lambda h: [m["user"] for m in engine.households[("maga", h)]]
    assert ids("home") == ["amma", "ravi"]  # startup told the engine who lives together
    assert engine.households[("maga", "home")][0] == {"user": "amma", "name": "Amma", "role": "elder", "aliases": []}
    assert [u["id"] for u in client.get(f"{B}/users", params={"role": "elder"}).json()] == ["amma"]
    client.post(f"{B}/households", json={"id": "village", "name": "Village house"})
    client.patch(f"{B}/users/ravi", json={"household": "village"})
    assert ids("village") == ["ravi"] and ids("home") == ["amma"]
    assert client.delete(f"{B}/households/village").status_code == 409  # still has a member

    P = f"{B}/users/amma/profile"
    m = client.post(f"{P}/medications", json={"name": "Metformin", "dose": "500 mg", "times": ["9:00", "21:00"],
                                              "food": "after dinner", "purpose": "diabetes"}).json()
    assert m["data"]["times"] == ["09:00", "21:00"]
    t, u, text, kind, meta = engine.written[-1]
    assert kind == "medication" and meta == m["data"] | {"id": m["id"]} and text == ""  # context's shape; it writes the sentence
    assert client.post(f"{P}/medications", json={"name": "X", "times": ["25:00"]}).status_code == 422
    assert client.patch(f"{P}/medications/{m['id']}", json={"dose": "1000 mg"}).json()["data"]["dose"] == "1000 mg"
    r = client.post(f"{P}/relations", json={"src": "Siddarth", "rel": "son-of", "dst": "Amma"}).json()
    assert engine.written[-1][3:] == ("relation", {"src": "Siddarth", "rel": "son-of", "dst": "Amma", "id": r["id"]})
    for section, body in (("conditions", {"name": "diabetes"}), ("doctors", {"name": "Dr. Sharma"}),
                          ("preferences", {"text": "likes morning bhajans"})):
        assert client.post(f"{P}/{section}", json=body).status_code == 201
    assert [w[3] for w in engine.written[-3:]] == ["condition", "doctor", "preference"]
    assert len(client.get(f"{P}/medications").json()) == 1 and client.get(f"{P}/bogus").status_code == 404
    assert client.delete(f"{P}/relations/{r['id']}").json()["ok"]
    assert engine.written[-1][3:] == ("relation", {"id": r["id"], "deleted": True})
