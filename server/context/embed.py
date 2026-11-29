"""Local ONNX embedder, loaded once per process. No network on the read path.

CONTEXT_EMBEDDER=e5 (default): Xenova/multilingual-e5-small int8, 118 MB, ~3 ms/query.
CONTEXT_EMBEDDER=gemma: onnx-community/embeddinggemma-300m-ONNX fp32, 1.2 GB, ~29 ms/query.
Weights are cached under server/data/hf (gitignored); first use downloads them.
"""

from __future__ import annotations

import os
from functools import cache, lru_cache
from pathlib import Path

import numpy as np

HF = Path(os.environ.get("CONTEXT_HF_CACHE", Path(__file__).resolve().parents[1] / "data/hf"))

MODELS = {
    # name: (repo, onnx file, extra files, pooling, query prefix, doc prefix)
    "e5": ("Xenova/multilingual-e5-small", "onnx/model_quantized.onnx", [], "mean", "query: ", "passage: "),
    "gemma": (
        "onnx-community/embeddinggemma-300m-ONNX",
        "onnx/model.onnx",
        ["onnx/model.onnx_data"],
        "sent",
        "task: search result | query: ",
        "title: none | text: ",
    ),
}


def _fetch(repo: str, name: str) -> str:
    from huggingface_hub import hf_hub_download

    try:
        return hf_hub_download(repo, name, cache_dir=HF, local_files_only=True)
    except Exception:
        return hf_hub_download(repo, name, cache_dir=HF)


class Embedder:
    def __init__(self, name: str):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        repo, onnx, extra, self.pool, self.qp, self.dp = MODELS[name]
        self.name = name
        for f in extra:
            _fetch(repo, f)
        o = ort.SessionOptions()
        o.intra_op_num_threads = int(os.environ.get("CONTEXT_ORT_THREADS", "4"))
        self.sess = ort.InferenceSession(_fetch(repo, onnx), o, providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.sess.get_inputs()}
        self.tok = Tokenizer.from_file(_fetch(repo, "tokenizer.json"))
        self.tok.enable_truncation(256)
        self.tok.enable_padding()
        self.dim = self._enc(["warm up"], "").shape[1]

    def _enc(self, texts: list[str], prefix: str) -> np.ndarray:
        enc = self.tok.encode_batch([prefix + t for t in texts])
        ids = np.array([e.ids for e in enc], dtype=np.int64)
        mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self.inputs:
            feed["token_type_ids"] = np.zeros_like(ids)
        out = self.sess.run(None, feed)
        if self.pool == "sent":
            v = out[1]
        else:
            v = (out[0] * mask[..., None]).sum(1) / mask.sum(1, keepdims=True)
        v = v.astype(np.float32)
        return v / np.linalg.norm(v, axis=1, keepdims=True)

    @lru_cache(maxsize=512)  # noqa: B019  one Embedder per process (embedder() is cached), so no leak
    def query(self, text: str) -> np.ndarray:
        return self._enc([text], self.qp)[0]

    def docs(self, texts: list[str], batch: int = 32) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), np.float32)
        return np.vstack([self._enc(texts[i : i + batch], self.dp) for i in range(0, len(texts), batch)])


@cache
def embedder(name: str | None = None) -> Embedder:
    return Embedder(name or os.environ.get("CONTEXT_EMBEDDER", "e5"))
