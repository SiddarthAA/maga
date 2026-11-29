import json
import statistics as st
import time

import boto3

br = boto3.client("bedrock-runtime", region_name="us-west-2")
q = "amma ki raat wali dawai kaunsi hai?"
docs = [
    "Amma takes Metformin 500 mg every night after dinner.",
    "Amma takes Amlodipine 5 mg every morning for blood pressure.",
    "Priya is Amma's granddaughter.",
    "Rahul lives in Seattle.",
] * 5


def t(fn, n=8):
    xs = []
    for i in range(n):
        a = time.perf_counter()
        fn()
        xs.append((time.perf_counter() - a) * 1000)
    xs = xs[1:]  # drop warmup
    return f"p50={st.median(xs):.0f}ms min={min(xs):.0f} max={max(xs):.0f}"


def inv(mid, body):
    return json.loads(br.invoke_model(modelId=mid, body=json.dumps(body))["body"].read())


tests = {
    "titan-embed-v2 (1 query)": lambda: inv("amazon.titan-embed-text-v2:0", {"inputText": q, "dimensions": 1024, "normalize": True}),
    "cohere.embed-multilingual-v3 (1 query)": lambda: inv("cohere.embed-multilingual-v3", {"texts": [q], "input_type": "search_query"}),
    "cohere.embed-v4 (1 query)": lambda: inv(
        "cohere.embed-v4:0", {"texts": [q], "input_type": "search_query", "embedding_types": ["float"]}
    ),
    "cohere.rerank-v3-5 (20 docs)": lambda: inv("cohere.rerank-v3-5:0", {"query": q, "documents": docs, "top_n": 5, "api_version": 2}),
}
for k, f in tests.items():
    try:
        print(k, t(f), flush=True)
    except Exception as e:
        print(k, "ERR", str(e)[:200], flush=True)


def haiku():
    a = time.perf_counter()
    r = br.converse_stream(
        modelId="us.anthropic.claude-haiku-5-5",
        messages=[{"role": "user", "content": [{"text": "Classify: does this need memory lookup? Reply yes or no. Utterance: " + q}]}],
        inferenceConfig={"maxTokens": 5},
    )
    for ev in r["stream"]:
        if "contentBlockDelta" in ev:
            return (time.perf_counter() - a) * 1000


try:
    xs = [haiku() for _ in range(6)][1:]
    print("haiku-5.5 TTFT", f"p50={st.median(xs):.0f}ms min={min(xs):.0f} max={max(xs):.0f}")
except Exception as e:
    print("haiku ERR", str(e)[:200])
