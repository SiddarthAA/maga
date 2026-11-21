import os
import tempfile

os.environ["MAGA_STUBS"] = "all"
os.environ.setdefault("LATENCY_LOG", os.path.join(tempfile.mkdtemp(), "latency.jsonl"))

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    from api import app as appmod, store
    monkeypatch.setattr(store, "PATH", tmp_path / "maga.db")
    with TestClient(appmod.app) as c:
        yield c
