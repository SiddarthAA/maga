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
    session.SITUATIONS.clear()  # per-user state outlives a session in prod; not across tests
    with TestClient(appmod.app) as c:
        yield c
