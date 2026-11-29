import json
import sys
import time

import boto3

sys.path.insert(0, ".")
from emb_eval import FACTS

br = boto3.client("bedrock-runtime", region_name="us-west-2")
prompt = (
    "For each memory fact below, output search aliases an elderly Indian speaker might use to ask about it: "
    "Hindi in Devanagari, Hindi romanized (Hinglish), Kannada in Kannada script, Kannada romanized. 6-12 short keywords/phrases per fact, space-separated. "
    "Return ONLY a JSON list of strings, one per fact, same order.\n\n" + "\n".join(f"{i}. {x}" for i, x in enumerate(FACTS))
)
a = time.perf_counter()
r = br.converse(
    modelId="us.anthropic.claude-haiku-5-5", messages=[{"role": "user", "content": [{"text": prompt}]}], inferenceConfig={"maxTokens": 3000}
)
txt = "".join(c.get("text", "") for c in r["output"]["message"]["content"])
dt = time.perf_counter() - a
txt = txt[txt.index("[") : txt.rindex("]") + 1]
al = json.loads(txt)
assert len(al) == len(FACTS), len(al)
json.dump(al, open("aliases.json", "w"), ensure_ascii=False, indent=1)
print(f"haiku alias gen for {len(FACTS)} facts: {dt:.1f}s, usage={r['usage']}")
print(al[10])
print(al[11])
