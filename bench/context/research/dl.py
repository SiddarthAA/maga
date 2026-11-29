import os

from huggingface_hub import hf_hub_download, snapshot_download

os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
for repo, files in [
    ("Xenova/multilingual-e5-small", ["onnx/model_quantized.onnx", "tokenizer.json"]),
    ("Xenova/bge-m3", ["onnx/model_quantized.onnx", "tokenizer.json"]),
    ("onnx-community/embeddinggemma-300m-ONNX", ["onnx/model_quantized.onnx", "onnx/model_quantized.onnx_data", "tokenizer.json"]),
]:
    for f in files:
        p = hf_hub_download(repo, f, cache_dir="hf")
        print(p, flush=True)
snapshot_download("minishlab/potion-multilingual-128M", cache_dir="hf", allow_patterns=["*.json", "*.safetensors", "*.md"])
from fastembed.rerank.cross_encoder import TextCrossEncoder  # noqa: E402  after the plain downloads

TextCrossEncoder("BAAI/bge-reranker-v2-m3-int8", cache_dir="hf")
print("done")
