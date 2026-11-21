"""Context engine. `make_engine()` returns the process-wide engine (one embedder per process)."""
from functools import lru_cache

from .engine import Engine, fold


@lru_cache(maxsize=None)
def make_engine() -> Engine:
    """Builds the engine and pays the one-time costs now (ONNX session + first inference, scipy's sparse
    kernels), so the first real query in a fresh process isn't the slow one."""
    import numpy as np
    import scipy.sparse as sp

    from .embed import embedder
    embedder().query("warm up the query path")
    sp.csr_matrix(np.eye(2, dtype=np.float32)) @ np.ones(2, np.float32)
    return Engine()


__all__ = ["Engine", "make_engine", "fold"]
