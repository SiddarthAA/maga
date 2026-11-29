"""Measure one auto-mode agent step (a11y tree in, one tool call out) on Bedrock Claude."""

import json
import statistics
import time

import boto3

br = boto3.client("bedrock-runtime", region_name="us-west-2")

# Fake but realistic YouTube search-results screen, compact a11y format (one line per node).
nodes = [
    "[0] FrameLayout pkg=com.google.android.youtube",
    "[1] ImageView desc='Navigate up' click (0,63,147,210)",
    "[2] EditText text='bhajan' id=search_edit_text edit click (147,63,880,210)",
    "[3] ImageView desc='Voice search' click (880,63,1027,210)",
    "[4] TextView text='All' click (32,231,140,320)",
    "[5] TextView text='Shorts' click (156,231,320,320)",
    "[6] TextView text='Videos' click (336,231,500,320)",
]
titles = [
    "Om Jai Jagdish Hare | Anuradha Paudwal",
    "Hanuman Chalisa | Gulshan Kumar",
    "Morning Bhajans Non Stop",
    "Achyutam Keshavam | Krishna Bhajan",
    "Shri Ram Jai Ram Dhun",
    "Vitthala Vitthala Kannada Bhajan",
    "Raghupati Raghav Raja Ram",
    "Gayatri Mantra 108 times",
]
i = 7
for k, t in enumerate(titles):
    y = 340 + k * 520
    nodes.append(f"[{i}] ViewGroup desc='{t} - 3 years ago - 12 minutes - play video' click ({0},{y},{1080},{y + 500})")
    i += 1
    nodes.append(f"[{i}] TextView text='{t}' ({40},{y + 300},{1000},{y + 360})")
    i += 1
    nodes.append(f"[{i}] ImageView desc='Action menu' click ({1000},{y + 300},{1080},{y + 380})")
    i += 1
tree = "\n".join(nodes)

tools = [
    {
        "toolSpec": {
            "name": "act",
            "description": "Perform exactly one UI action on the current screen.",
            "inputSchema": {
                "json": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["tap", "type", "scroll", "back", "home", "open_app", "wait", "done", "ask_user"],
                        },
                        "index": {"type": "integer"},
                        "text": {"type": "string"},
                        "direction": {"type": "string", "enum": ["up", "down"]},
                        "critical": {
                            "type": "boolean",
                            "description": "true if this action pays, sends, deletes, books or is irreversible",
                        },
                        "say": {"type": "string", "description": "short line to speak to the user"},
                    },
                    "required": ["action", "critical", "say"],
                }
            },
        }
    }
]

system = [{"text": "You operate an Android phone for an elderly user. Goal-directed, one action per turn. Use node indices."}]
msg = [
    {
        "role": "user",
        "content": [
            {"text": f"Goal: play a Hanuman bhajan on YouTube.\nStep 3/15. Previous: typed 'bhajan', pressed search.\nScreen:\n{tree}"}
        ],
    }
]


def run(model):
    t = time.perf_counter()
    r = br.converse(
        modelId=model,
        system=system,
        messages=msg,
        toolConfig={"tools": tools, "toolChoice": ({"tool": {"name": "act"}} if "haiku" in model else {"auto": {}})},
        inferenceConfig={"maxTokens": 400},
    )
    dt = time.perf_counter() - t
    out = [c["toolUse"]["input"] for c in r["output"]["message"]["content"] if "toolUse" in c]
    return dt, r["usage"], out


if __name__ == "__main__":
    for model in ["us.anthropic.claude-haiku-5-5", "us.anthropic.claude-sonnet-5-5"]:
        ts = []
        for n in range(5):
            dt, usage, out = run(model)
            ts.append(dt)
            if n == 0:
                print(model, usage, json.dumps(out))
                assert out and out[0]["action"] == "tap", out  # self-check: should tap a Hanuman result
        print(f"{model}: p50={statistics.median(ts):.2f}s min={min(ts):.2f}s max={max(ts):.2f}s n={len(ts)}")
