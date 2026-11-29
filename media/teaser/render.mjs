// Render teaser.html with headless Chrome over the DevTools protocol: renderBeat(b) per frame, screenshot, pipe into ffmpeg.
//   node render.mjs                  teaser.mp4 (1920x1080, 60 fps, 37.5 s, music + sfx, -15 LUFS) and cover.png (the end card)
//   node render.mjs at "8,15.2" [dir]  single frames at those beats (72 BPM), for checking
//   node render.mjs audio [file]     just the soundtrack (default teaser.wav), for listening
//   node render.mjs check            Devanagari glyph coverage, and anything that spills off the stage
// One Chrome, closed when done. Frames stream straight into ffmpeg. (Same engine as ../experts.)
import { execFileSync, spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const [mode = "all", ...args] = process.argv.slice(2);
const TMP = mkdtempSync(join(tmpdir(), "teaser-"));
const PORT = 9343;
const W = 1920, H = 1080, FPS = 60;

const chrome = spawn("google-chrome", ["--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", "--mute-audio",
  `--remote-debugging-port=${PORT}`, `--user-data-dir=${join(TMP, "profile")}`, "about:blank"], { stdio: "ignore" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function pageSocket() {
  for (let i = 0; i < 100; i++) {
    try {
      const page = (await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json()).find((x) => x.type === "page");
      if (page) return page.webSocketDebuggerUrl;
    } catch {}
    await sleep(100);
  }
  throw new Error("chrome did not start");
}

const ws = new WebSocket(await pageSocket());
await new Promise((r) => ws.addEventListener("open", r, { once: true }));
let seq = 0;
const pending = new Map();
ws.addEventListener("message", (e) => {
  const m = JSON.parse(e.data);
  if (!pending.has(m.id)) return;
  const { resolve, reject } = pending.get(m.id);
  pending.delete(m.id);
  m.error ? reject(new Error(m.error.message)) : resolve(m.result);
});
const send = (method, params = {}) =>
  new Promise((resolve, reject) => { pending.set(++seq, { resolve, reject }); ws.send(JSON.stringify({ id: seq, method, params })); });
const evaluate = async (expression) => {
  const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text);
  return r.result.value;
};
const grab = async () => Buffer.from((await send("Page.captureScreenshot", { format: "png", optimizeForSpeed: true })).data, "base64");

function soundtrack(wav) {
  return evaluate("JSON.stringify([CUES, DURATION])").then((s) => {
    const [cues, seconds] = JSON.parse(s), json = join(TMP, "cues.json");
    writeFileSync(json, JSON.stringify(cues));
    // numpy comes from the backend's venv (cd server && uv sync)
    execFileSync(join(HERE, "../../server/.venv/bin/python"), ["-I", join(HERE, "music.py"), json, String(seconds), wav], { stdio: "inherit" });
    return seconds;
  });
}

try {
  await send("Emulation.setDeviceMetricsOverride", { width: W, height: H, deviceScaleFactor: 1, mobile: false });
  await send("Page.navigate", { url: pathToFileURL(join(HERE, "teaser.html")).href + "?capture" });
  while (!(await evaluate("document.readyState === 'complete' && !!window.ready").catch(() => false))) await sleep(100);
  await evaluate("window.ready.then(() => true)");

  if (mode === "at") {
    const out = args[1] ?? process.cwd();
    mkdirSync(out, { recursive: true });
    for (const b of args[0].split(",")) {
      await evaluate(`renderBeat(${b})`);
      writeFileSync(join(out, `beat-${b}.png`), await grab());
    }
    console.log(`wrote ${args[0].split(",").length} frames to ${out}`);
  } else if (mode === "audio") {
    const wav = args[0] ?? join(HERE, "teaser.wav");
    await soundtrack(wav);
    console.log(`wrote ${wav}`);
  } else if (mode === "check") {
    console.log(await evaluate(`(() => {
      const c = document.createElement("canvas").getContext("2d"), miss = new Set();
      for (const ch of new Set(document.getElementById("stage").textContent)) {
        if (!/[\\u0900-\\u097F]/.test(ch)) continue;
        c.font = '40px "Noto Sans Devanagari", monospace'; const a = c.measureText(ch).width;
        c.font = '40px "Noto Sans Devanagari", serif'; const b = c.measureText(ch).width;
        if (a !== b) miss.add(ch);
      }
      return "missing devanagari glyphs: " + ([...miss].join(" ") || "none");
    })()`));
    for (const b of [3.9, 7.9, 11.5, 15.5, 19.5, 23.5, 27.5, 31.5, 35.9, 39.4, 43.9]) {
      await evaluate(`renderBeat(${b})`);
      console.log(`beat ${b}:`, await evaluate(`(() => {
        const out = [];
        for (const el of document.querySelectorAll("#stage *")) {
          if (el.closest("svg") || el.closest("#world") || el.tagName === "svg") continue;
          let hidden = false;
          for (let p = el; p && p.id !== "stage"; p = p.parentElement) if (getComputedStyle(p).opacity === "0") hidden = true;
          if (hidden) continue;
          const r = el.getBoundingClientRect();
          if (r.width && (r.right > 1880 || r.left < 40 || r.bottom > 1060 || r.top < 20)) out.push((el.className.baseVal ?? el.className) + " " + Math.round(r.left) + "," + Math.round(r.top) + "-" + Math.round(r.right) + "," + Math.round(r.bottom));
        }
        return out.slice(0, 12).join(" | ") || "ok";
      })()`));
    }
  } else {
    const wav = join(TMP, "teaser.wav"), seconds = await soundtrack(wav), file = join(HERE, "teaser.mp4");
    const times = Array.from({ length: Math.round(seconds * FPS) }, (_, k) => k / FPS);
    const ff = spawn("ffmpeg", ["-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", String(FPS), "-c:v", "png", "-i", "-", "-i", wav,
      "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "slow", "-crf", "14", "-maxrate", "25M", "-bufsize", "50M",
      "-profile:v", "high", "-level", "4.2", "-pix_fmt", "yuv420p", "-r", String(FPS),
      "-af", "loudnorm=I=-15:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-shortest", "-movflags", "+faststart", file],
      { stdio: ["pipe", "inherit", "inherit"] });
    const done = new Promise((res, rej) => ff.on("close", (c) => (c ? rej(new Error(`ffmpeg exited ${c}`)) : res())));
    for (const [k, t] of times.entries()) {
      await evaluate(`render(${t})`);
      if (!ff.stdin.write(await grab())) await new Promise((r) => ff.stdin.once("drain", r));
      if (k % 60 === 0) process.stdout.write(`\rteaser.mp4 ${k}/${times.length}  `);
    }
    ff.stdin.end();
    await done;
    console.log(`\rwrote ${file}            `);
    await evaluate("renderBeat(43.6)");
    writeFileSync(join(HERE, "cover.png"), await grab());
    console.log(`wrote ${join(HERE, "cover.png")}`);
  }
} finally {
  ws.close();
  const exited = new Promise((r) => chrome.once("exit", r));
  chrome.kill();
  await exited;
  rmSync(TMP, { recursive: true, force: true, maxRetries: 5 });
}
