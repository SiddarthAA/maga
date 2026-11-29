"""Tests never touch real data (the context engine gets a fresh temp dir) and run on Indian time, like the product."""
import os
import tempfile
import time

_tmp = tempfile.mkdtemp(prefix="maga-test-")
os.environ.setdefault("CONTEXT_DIR", os.path.join(_tmp, "context"))
os.environ["TZ"] = "Asia/Kolkata"  # medicine times, day words and time ranges are local; CI runners are UTC
time.tzset()
