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
