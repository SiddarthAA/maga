"""Same step as step_latency, plus a 540x1200 screenshot. Run: uv run --no-project --with boto3 --with pillow python img_latency.py"""

import io
import statistics

import step_latency as s
from PIL import Image, ImageDraw

img = Image.new("RGB", (540, 1200), "white")
d = ImageDraw.Draw(img)
for k, t in enumerate(s.titles):
    y = 170 + k * 130
    d.rectangle((10, y, 530, y + 90), outline="gray")
    d.text((20, y + 60), t, fill="black")
buf = io.BytesIO()
img.save(buf, "PNG")
s.msg[0]["content"].append({"image": {"format": "png", "source": {"bytes": buf.getvalue()}}})
ts = []
for _ in range(5):
    dt, usage, out = s.run("us.anthropic.claude-haiku-5-5")
    ts.append(dt)
print(usage, out[0]["action"], out[0].get("index"), f"p50={statistics.median(ts):.2f}s min={min(ts):.2f}s max={max(ts):.2f}s")
