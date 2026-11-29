"""Tests never touch real data: the context engine and the database get a fresh temp dir per test session."""
import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="maga-test-")
os.environ.setdefault("CONTEXT_DIR", os.path.join(_tmp, "context"))
