"""Pointing-format test: can Claude point at the right thing on a real Android screen?
Formats: px (Clicky-style pixel coords in the downscaled image), norm (0-1000), id/id_img (flat a11y node list, +image), idm/idm_img (one element per clickable node, labelled with its children's text, +image).
Ground truth = bounds of the target's nearest clickable ancestor from `uiautomator dump`. Run:
  uv run --no-project --with boto3 --with pillow python point_test.py [data_dir] [formats]   (inputs: pointing/ = emulator screencap + uiautomator dump)
"""

import io
import json
import os
import re
import statistics
import sys
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

import boto3
from PIL import Image

D = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "pointing")
MODELS = ["us.anthropic.claude-haiku-5-5", "us.anthropic.claude-sonnet-5-5", "us.anthropic.claude-opus-5-5"]
FORMATS = sys.argv[2].split(",") if len(sys.argv) > 2 else ["px", "norm", "id", "id_img", "idm", "idm_img"]
LONG = 1280  # Clicky's rule: long edge capped at 1280

# (screen, label-to-find, what she asks)
TARGETS = [
    ("home", "Photos", "how do i see my photos?"),
    ("home", "YouTube", "i want to watch videos, where do i press?"),
    ("home", "Gmail", "where is my email?"),
    ("home", "Phone", "how do i make a phone call?"),
    ("home", "Messages", "where do i read my sms messages?"),
    ("home", "Chrome", "which one opens the internet browser?"),
    ("home", "Voice search", "i want to search by speaking, which button?"),
    ("home", "Google Lens", "how do i search using the camera?"),
    ("home", "Google search", "where do i type to search google?"),
    ("home", "Sat, Nov 21", "where can i see today's date?"),
    ("settings", "Profile picture, double tap to open Google Account", "where is my google account?"),
    ("settings", "Search settings", "how do i search inside settings?"),
    ("settings", "Network & internet", "my wifi is not working, where do i go?"),
    ("settings", "Connected devices", "how do i connect my bluetooth earphones?"),
    ("settings", "Apps", "where do i see all my apps?"),
    ("settings", "Notifications", "too many notifications, where do i stop them?"),
    ("settings", "Battery", "how much battery is left?"),
    ("settings", "Storage", "my phone says storage is full, where do i check?"),
    ("settings", "Sound & vibration", "how do i make the ringtone louder?"),
]


def rect(b):
    a = list(map(int, re.findall(r"\d+", b)))
    return a  # l,t,r,b


def load(screen):
    root = ET.parse(f"{D}/{screen}.xml").getroot()
    parent = {c: p for p in root.iter() for c in p}

    def clickable_rect(n):
        m = n
        while m is not None and m.tag == "node":
            if m.get("clickable") == "true":
                return rect(m.get("bounds"))
            m = parent.get(m)
        return rect(n.get("bounds"))

    nodes, by_label = [], {}
    for n in root.iter("node"):
        label = n.get("text") or n.get("content-desc")
        if not label and n.get("clickable") != "true":
            continue
        r = clickable_rect(n)
        nodes.append(
            {"id": len(nodes), "label": label or "", "cls": n.get("class").split(".")[-1], "click": n.get("clickable") == "true", "rect": r}
        )
        if label:
            by_label.setdefault(label, r)
    # merged list: one element per clickable node, labelled with its descendants' text (fixes "empty row container" misses)
    merged = []
    for n in root.iter("node"):
        own = n.get("text") or n.get("content-desc") or ""
        if n.get("clickable") == "true":
            kids = [k.get("text") or k.get("content-desc") for k in n.iter("node") if k is not n]
            label = " / ".join([own] + [k for k in kids if k]) if own else " / ".join(k for k in kids if k)
            merged.append(
                {"id": len(merged), "label": label, "cls": n.get("class").split(".")[-1], "click": True, "rect": rect(n.get("bounds"))}
            )
        elif own and clickable_rect(n) == rect(n.get("bounds")) and n.get("clickable") != "true":
            merged.append(
                {"id": len(merged), "label": own, "cls": n.get("class").split(".")[-1], "click": False, "rect": rect(n.get("bounds"))}
            )
    img = Image.open(f"{D}/{screen}.png").convert("RGB")
    W, H = img.size
    s = LONG / max(W, H)
    w, h = round(W * s), round(H * s)
    buf = io.BytesIO()
    img.resize((w, h), Image.LANCZOS).save(buf, "JPEG", quality=80)
    tree = "\n".join(f'[{x["id"]}] {x["cls"]} "{x["label"]}"{" clickable" if x["click"] else ""}' for x in nodes)
    mtree = "\n".join(f'[{x["id"]}] {x["cls"]} "{x["label"]}"{" clickable" if x["click"] else ""}' for x in merged)
    return {
        "merged": merged,
        "mtree": mtree,
        "nodes": nodes,
        "by_label": by_label,
        "W": W,
        "H": H,
        "w": w,
        "h": h,
        "jpeg": buf.getvalue(),
        "tree": tree,
    }


SCREENS = {s: load(s) for s in ("home", "settings")}

BASE = (
    "You are a patient helper looking at an elderly person's Android phone. Answer in one short spoken sentence, "
    "then on the last line put exactly one pointer tag for the thing she should tap.\n"
)
FMT = {
    "px": "The image is {w}x{h} pixels, origin top-left. Tag: [POINT:x,y] with integer pixel coordinates of the centre of the element in that image.",
    "norm": "Use normalized coordinates: x and y from 0 to 1000 across the image width and height, origin top-left. Tag: [POINT:x,y] for the centre of the element.",
    "id": "You get the screen as a numbered list of UI elements. Tag: [POINT:#n] where n is the element number.",
    "idm": "You get the screen as a numbered list of UI elements. Tag: [POINT:#n] where n is the element number.",
    "idm_img": "You get a screenshot and the screen as a numbered list of UI elements. Tag: [POINT:#n] where n is the element number.",
    "id_img": "You get a screenshot and the screen as a numbered list of UI elements. Tag: [POINT:#n] where n is the element number.",
}
br = boto3.client("bedrock-runtime", region_name="us-west-2")


def ask(model, fmt, t):
    sc = SCREENS[t[0]]
    target = sc["by_label"][t[1]]
    content = []
    if fmt in ("px", "norm", "id_img", "idm_img"):
        content.append({"image": {"format": "jpeg", "source": {"bytes": sc["jpeg"]}}})
    if fmt in ("id", "id_img", "idm", "idm_img"):
        content.append({"text": "UI elements:\n" + (sc["mtree"] if fmt.startswith("idm") else sc["tree"])})
    content.append({"text": t[2]})
    t0 = time.time()
    r = br.converse(
        modelId=model,
        system=[{"text": BASE + FMT[fmt].format(w=sc["w"], h=sc["h"])}],
        messages=[{"role": "user", "content": content}],
        inferenceConfig={"maxTokens": 200},
    )
    dt = time.time() - t0
    out = "".join(c.get("text", "") for c in r["output"]["message"]["content"])
    pt = None
    if fmt.startswith("id"):
        els = sc["merged"] if fmt.startswith("idm") else sc["nodes"]
        m = re.search(r"\[POINT:#(\d+)", out)
        if m and int(m.group(1)) < len(els):
            l, tp, rr, b = els[int(m.group(1))]["rect"]
            pt = ((l + rr) / 2, (tp + b) / 2)
    else:
        m = re.search(r"\[POINT:\s*(-?\d+)\s*,\s*(-?\d+)", out)
        if m:
            x, y = int(m.group(1)), int(m.group(2))
            sx, sy = (sc["W"] / sc["w"], sc["H"] / sc["h"]) if fmt == "px" else (sc["W"] / 1000, sc["H"] / 1000)
            pt = (x * sx, y * sy)
    l, tp, rr, b = target
    hit = pt is not None and l <= pt[0] <= rr and tp <= pt[1] <= b
    err = None if pt is None else ((pt[0] - (l + rr) / 2) ** 2 + (pt[1] - (tp + b) / 2) ** 2) ** 0.5
    return {
        "model": model,
        "fmt": fmt,
        "target": t[1],
        "hit": hit,
        "err_px": err,
        "s": dt,
        "in_tok": r["usage"]["inputTokens"],
        "out": out.strip()[-80:],
        "stop": r.get("stopReason"),
    }


def demo():  # self-check of the mapping with a fake answer: centre of Photos must hit
    sc = SCREENS["home"]
    l, t, r, b = sc["by_label"]["Photos"]
    x = round((l + r) / 2 * sc["w"] / sc["W"])
    y = round((t + b) / 2 * sc["h"] / sc["H"])
    assert l <= x * sc["W"] / sc["w"] <= r and t <= y * sc["H"] / sc["h"] <= b


if __name__ == "__main__":
    demo()
    jobs = [(m, f, t) for m in MODELS for f in FORMATS for t in TARGETS]
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(lambda j: ask(*j), jobs))
    json.dump(res, open(f"{D}/results.json", "w"), indent=1)
    print(f"screens: home {SCREENS['home']['w']}x{SCREENS['home']['h']} from {SCREENS['home']['W']}x{SCREENS['home']['H']}")
    print("model | fmt | hits | median err px (device) | p50 s | in tokens")
    for m in MODELS:
        for f in FORMATS:
            c = [r for r in res if r["model"] == m and r["fmt"] == f]
            errs = [r["err_px"] for r in c if r["err_px"] is not None]
            print(
                f"{m.split('.')[-1]} | {f} | {sum(r['hit'] for r in c)}/{len(c)} | "
                f"{statistics.median(errs):.0f} | {statistics.median(r['s'] for r in c):.2f} | {c[0]['in_tok']}"
            )
    for r in res:
        if not r["hit"]:
            print("MISS", r["model"].split(".")[-1], r["fmt"], r["target"], r["err_px"] and round(r["err_px"]), "|", r["out"])
