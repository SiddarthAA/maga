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
    assert last[3] == "person" and "Meena is amma's daughter" in last[2] and "+91 1" in last[2]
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
    assert sent == [{"chat_id": "42", "text": "[Maga alert] critical: chest pain"}]
