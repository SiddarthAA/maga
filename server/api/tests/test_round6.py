import sys
import threading
import time
from types import SimpleNamespace

from api import stubs

B = "/v1/tenants/maga"
SPEC = {"name": "diabetes-diet", "title": "Diabetes diet", "goal": "Help Amma eat well with diabetes.",
        "sources": [{"kind": "wikipedia", "ref": "Diabetic diet"}, {"kind": "web", "ref": "https://example.org/diet"}],
        "may_do": ["explain foods"], "never": ["change doses"], "users": ["amma"]}


def until(cond, s=3.0):
    t = time.time()
    while time.time() - t < s and not cond():
        time.sleep(0.02)
    return cond()


def test_spec_is_validated_at_the_boundary(client, monkeypatch):
    monkeypatch.setitem(sys.modules, "experts", None)
    bad = [{"name": "Diabetes Diet"}, {"name": "x" * 25}, {"sources": []}, {"sources": [SPEC["sources"][0]] * 7},
           {"sources": [{"kind": "wikipedia", "ref": "/etc/passwd"}]}, {"sources": [{"kind": "wikipedia", "ref": "file:///etc/passwd"}]},
           {"sources": [{"kind": "wikipedia", "ref": "../../secrets"}]}, {"sources": [{"kind": "web", "ref": "ftp://x.org/a"}]},
           {"sources": [{"kind": "youtube", "ref": "dQw4w9WgXcQ"}]}, {"sources": [{"kind": "pdf", "ref": "https://x.org/a.pdf"}]}]
    for b in bad:
        assert client.post("/v1/experts", json=SPEC | b).status_code == 422, b
    assert client.post("/v1/experts", json=SPEC | {"users": ["nobody"]}).status_code == 404
    r = client.post("/v1/experts", json=SPEC)  # valid, but experts.create isn't there
    assert r.status_code == 503 and "experts.create" in r.json()["detail"]


def test_make_an_expert_job(client, monkeypatch):
    gate = threading.Event()

    def create(spec, on_progress=None):
        on_progress("card", spec["name"])
        for s in spec["sources"]:
            on_progress("fetch", f"{s['ref']}: 12 chunks")
        gate.wait(3)
        on_progress("done", "")
        return {"name": spec["name"], "title": spec["title"], "built": True, "eval": {"n": 10}}
    monkeypatch.setitem(sys.modules, "experts", SimpleNamespace(create=create, list=lambda: [{"name": "health"}]))
    r = client.post("/v1/experts", json=SPEC)
    assert r.status_code == 202
    job = r.json()["job"]
    assert client.post("/v1/experts", json=SPEC | {"name": "other"}).status_code == 409  # one at a time
    assert until(lambda: len(client.get(f"/v1/experts/jobs/{job}").json()["steps"]) == 3)
    assert client.get(f"/v1/experts/jobs/{job}").json()["state"] == "running"
    gate.set()
    assert until(lambda: client.get(f"/v1/experts/jobs/{job}").json()["state"] == "done")
    j = client.get(f"/v1/experts/jobs/{job}").json()
    assert [s["step"] for s in j["steps"]] == ["card", "fetch", "fetch", "done"] and j["expert"]["eval"] == {"n": 10}
    assert client.get(f"{B}/users/amma/settings").json()["experts_enabled"] == ["health", "diabetes-diet"]
    assert client.post("/v1/experts", json=SPEC | {"name": "health"}).status_code == 409  # exists
    assert client.get("/v1/experts/jobs/nope").status_code == 404


def test_failed_build_reports_the_error(client, monkeypatch):
    def create(spec, on_progress=None):
        on_progress("card", "")
        raise RuntimeError("wikipedia said no")
    monkeypatch.setitem(sys.modules, "experts", SimpleNamespace(create=create, list=lambda: []))
    job = client.post("/v1/experts", json=SPEC).json()["job"]
    assert until(lambda: client.get(f"/v1/experts/jobs/{job}").json()["state"] == "error")
    assert client.get(f"/v1/experts/jobs/{job}").json()["error"] == "RuntimeError: wikipedia said no"
    assert client.get(f"{B}/users/amma/settings").json()["experts_enabled"] == ["health"]


def test_context_traces(client, monkeypatch):
    assert client.get(f"{B}/users/amma/context-traces").status_code == 503
    got = {}
    trace = [{"id": 1, "ts": 1.0, "query": "call my son", "intent": "call", "budget": 250, "used_tokens": 60,
              "latency_ms": 3.1, "items": [], "skipped": 4}]
    monkeypatch.setattr(stubs.StubEngine, "traces", lambda self, t, u, limit=20: got.update(limit=limit) or trace, raising=False)
    assert client.get(f"{B}/users/amma/context-traces", params={"limit": 5}).json() == trace and got["limit"] == 5
