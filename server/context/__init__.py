"""Context engine. `make_engine()` returns the process-wide engine (one embedder per process)."""
from functools import lru_cache

from .engine import Engine, fold


@lru_cache(maxsize=None)
def make_engine() -> Engine:
    return Engine()


__all__ = ["Engine", "make_engine", "fold"]
