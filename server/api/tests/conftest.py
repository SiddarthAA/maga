import os
import tempfile

os.environ["MAGA_STUBS"] = "all"
os.environ.setdefault("LATENCY_LOG", os.path.join(tempfile.mkdtemp(), "latency.jsonl"))

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    from api import app as appmod, session, store

    monkeypatch.setattr(store, "PATH", tmp_path / "maga.db")
    # the tests were written against the minimal fake family (Amma + Ravi, no profile rows); the reviewer seed adds more
    monkeypatch.setitem(store.SEED, "users", [u for u in store.SEED["users"] if u["id"] != "appa"])
    monkeypatch.setitem(store.SEED, "profile", [])
    session.SITUATIONS.clear()  # per-user state outlives a session in prod; not across tests
    with TestClient(appmod.app) as c:
        yield c
