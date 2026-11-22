// Render engine.html with headless Chrome over the DevTools protocol: render(t) per frame, screenshot, pipe into ffmpeg.
//   node render.mjs                engine.mp4 (all scenes, 1920x1080, 30 fps, with sound), cover.mp4 (the 10 s overview),
//                                  engine.gif (the overview's seamless 3 s loop, 960 wide) and cover.png, next to this file
//   node render.mjs stills [dir]   each scene's end state (scene-0.png … scene-7.png) and the overview (overview.png)
//   node render.mjs at <t> …       frames of the full timeline at those seconds (at-<t>.png, in the current folder)
// One Chrome, closed when done. Frames stream straight into ffmpeg, so nothing big lands on disk.
import { execFileSync, spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const [mode = "all", ...args] = process.argv.slice(2);
const OUT = mode === "stills" ? args[0] ?? HERE : mode === "at" ? process.cwd() : HERE;
const TMP = mkdtempSync(join(tmpdir(), "engine-"));
const PORT = 9338;
const W = 1920, H = 1080, FPS = 30, GIF_FPS = 20, GIF_FROM = 7, LOOP = 3; // any 3 s window after the overview's build loops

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
const shot = async (file) => writeFileSync(file, await grab());

// draw(t) for each t, piped as PNGs into one ffmpeg
async function encode(file, draw, times, fps, ffargs) {
  const ff = spawn("ffmpeg", ["-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", String(fps), "-c:v", "png", "-i", "-", ...ffargs, file],
    { stdio: ["pipe", "inherit", "inherit"] });
  const done = new Promise((res, rej) => ff.on("close", (c) => (c ? rej(new Error(`ffmpeg exited ${c} on ${file}`)) : res())));
  for (const [k, t] of times.entries()) {
    await evaluate(`${draw}(${t})`);
    if (!ff.stdin.write(await grab())) await new Promise((r) => ff.stdin.once("drain", r));
    if (k % 150 === 0) process.stdout.write(`\r${file.split("/").pop()} ${k}/${times.length}  `);
  }
  ff.stdin.end();
  await done;
  console.log(`\rwrote ${file}            `);
}
function sound(cues, seconds, name) {
  const json = join(TMP, `${name}.json`), wav = join(TMP, `${name}.wav`);
  writeFileSync(json, JSON.stringify(cues));
  execFileSync("python3", ["-I", join(HERE, "sfx.py"), json, String(seconds), wav]);
  return wav;
}
const mp4 = (wav) => ["-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "slow", "-crf", "16", "-pix_fmt", "yuv420p",
  "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart"];
const frames = (seconds, fps, from = 0) => Array.from({ length: Math.round(seconds * fps) }, (_, k) => +(from + k / fps).toFixed(4));

try {
  await send("Emulation.setDeviceMetricsOverride", { width: W, height: H, deviceScaleFactor: 1, mobile: false });
  await send("Page.navigate", { url: pathToFileURL(join(HERE, "engine.html")).href + "?capture" });
  while (!(await evaluate("document.readyState === 'complete' && !!window.ready").catch(() => false))) await sleep(100);
  await evaluate("window.ready.then(() => true)");

  if (mode === "stills") {
    mkdirSync(OUT, { recursive: true });
    const scenes = await evaluate("SCENES");
    for (const [i, d] of scenes.entries()) {
      await evaluate(`renderScene(${i}, ${d - 0.02})`);
      await shot(join(OUT, `scene-${i}.png`));
    }
    await evaluate("renderOverview(OVERVIEW - 0.02)");
    await shot(join(OUT, "overview.png"));
    console.log(`wrote ${scenes.length} scenes and the overview to ${OUT}`);
  } else if (mode === "at") {
    for (const t of args) { await evaluate(`render(${+t})`); await shot(join(OUT, `at-${t}.png`)); }
  } else {
    const [duration, overview] = [await evaluate("DURATION"), await evaluate("OVERVIEW")];
    const engineWav = sound(await evaluate("CUES"), duration, "engine"), coverWav = sound(await evaluate("OVCUES"), overview, "cover");
    await encode(join(OUT, "engine.mp4"), "render", frames(duration, FPS), FPS, mp4(engineWav));
    await encode(join(OUT, "cover.mp4"), "renderOverview", frames(overview, FPS), FPS, mp4(coverWav));
    await encode(join(OUT, "engine.gif"), "renderOverview", frames(LOOP, GIF_FPS, GIF_FROM), GIF_FPS,
      ["-vf", "scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=256:stats_mode=full[p];[b][p]paletteuse=dither=sierra2_4a", "-loop", "0"]);
    await evaluate("renderOverview(OVERVIEW - 0.02)");
    await shot(join(OUT, "cover.png"));
    console.log(`wrote ${join(OUT, "cover.png")}`);
  }
} finally {
  ws.close();
  const exited = new Promise((r) => chrome.once("exit", r));
  chrome.kill();
  await exited;
  rmSync(TMP, { recursive: true, force: true, maxRetries: 5 });
}
