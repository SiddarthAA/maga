// The Maga pixel kit: palette tokens, sprite CSS and the pixel props (Amma, the orb and its speaking rings,
// the file cabinet, the background-model robot, a check, a cross, speech-bubble tails).
// Lift it whole: <script src="pixel.js"></script> in <head>, then pixelMount(document) once the DOM is there.
//   <div data-sprite="amma|ammaSmile|orb|rings|check|cross|robot" data-scale="10"></div>
//   <div class="cab" data-cab="amma|appa|household"></div>     (.on lights it: green lip, glow, blinking LEDs)
//   <div class="orb"><div class="spr" data-sprite="orb" data-scale="10"></div></div>   (.on: lit and breathing)
//   <div class="tail"></div> inside a .box bubble at top:100% (add .flip to point right)
// Every loop here divides 3 s, so any 3 s window of a finished scene loops seamlessly.
document.head.insertAdjacentHTML("afterbegin", `<style>
:root{--bg:#0f1210;--ink:#ecebe7;--body:#d3d8d1;--mute:#8a948c;--dim:#5b655d;--line:#2a332c;--panel:#141815;--edge:#2b342d;--shade:#090b0a;
  --g:#7CC242;--gdim:#3c6224;--gbg:#15210f;--amber:#F2A93B;--tomato:#E5533D;
  --person:#d6d3cb;--medicine:#7CC242;--dose:#55b9a3;--place:#6f9ed6;--conv:#a68ad8}
@keyframes led{0%{opacity:1}50%{opacity:.3}}
.eyes{transform-box:fill-box;transform-origin:center;animation:blink 3s step-end infinite}
@keyframes blink{0%{transform:scaleY(1)}88%{transform:scaleY(.2)}94%{transform:scaleY(1)}}
.orb{filter:saturate(.25) brightness(.5)}
.orb.on{filter:none}
.orb.on .spr{animation:breathe 3s step-end infinite}
@keyframes breathe{0%{filter:drop-shadow(0 0 14px rgba(124,194,66,.45))}25%{filter:drop-shadow(0 0 22px rgba(124,194,66,.6))}50%{filter:drop-shadow(0 0 30px rgba(124,194,66,.72))}75%{filter:drop-shadow(0 0 22px rgba(124,194,66,.6))}}
.rings path{opacity:0;animation:ring 1.5s step-end infinite}
.rings path.rb{animation-delay:.375s}
.aled{animation:led 1.5s step-end infinite}
@keyframes ring{0%{opacity:.75}25%{opacity:.4}50%{opacity:.12}75%{opacity:0}}
/* the pixel file cabinet */
.cab svg{filter:saturate(.6)}
.cab .cled{fill:#2d352f}
.cab.on svg{filter:drop-shadow(0 0 18px rgba(124,194,66,.3))}
.cab.on .lip{fill:var(--g)}
.cab.on .cled{fill:var(--g);animation:led .75s step-end infinite}
.cab.on .cled.b{animation-delay:-.375s}
</style>`);

// ---------- pixel sprites: one character per pixel, '.' is empty ----------
const SPR = {
  amma: [
    "......hHh......",
    ".....hHHHd.....",
    "......HHd......",
    "....hHHdHHd....",
    "...hHHHdHHHd...",
    "...HHSSSSSHd...",
    "...HSSSBSSSd...",
    "...HSESSSESd...",
    "...ySSSsSSSy...",
    "....SSSSSSs....",
    "....SSmmmSs....",
    ".....sSSSs.....",
    "......sSs......",
    "....RRRsRGG....",
    "...RRRRRGGRr...",
    "..RRRRRGGRRRr..",
    "..RRRRGGPPPPr..",
    "..RRRGGSPLLPS..",
    "..RRGGRSPLLPS..",
    "..RGGRRRPLLPr..",
    "..GGRRRRPPPPr..",
    "..GRRRRRRRRRr..",
  ],
  check: ["......G", ".....GG", "G...GG.", "GG.GG..", ".GGG...", "..G...."],
  cross: ["T.....T", "TT...TT", ".TT.TT.", "..TTT..", ".TT.TT.", "TT...TT", "T.....T"],
  robot: [
    ".......A.......",
    ".......k.......",
    ".kkkkkkkkkkkkk.",
    ".kbbbbbbbbbbbk.",
    ".kbsssssssssbk.",
    ".kbsYYsssYYsbk.",
    ".kbsssssssssbk.",
    ".kbssssYssssbk.",
    ".kbbbbbbbbbbbk.",
    ".kkkkkkkkkkkkk.",
    ".....kkkkk.....",
    "...kkkkkkkkk...",
  ],
};
SPR.ammaSmile = SPR.amma.map((r, y) => (y === 8 ? "...ycSSsSScy..." : y === 9 ? "....SmSSSms...." : r));
// the orb: a shaded pixel disc, lit from the top left
SPR.orb = Array.from({ length: 15 }, (_, y) => Array.from({ length: 15 }, (_, x) => {
  const d = Math.hypot(x - 7, y - 7), e = Math.hypot(x - 5, y - 5);
  return d > 7.3 ? "." : d > 6.4 ? "r" : e < 1.6 ? "w" : e < 3.4 ? "l" : e < 6 ? "m" : "d";
}).join(""));
// two pixel rings around the orb, for speaking
SPR.rings = Array.from({ length: 55 }, (_, y) => Array.from({ length: 55 }, (_, x) => {
  const d = Math.hypot(x - 27, y - 27);
  return Math.abs(d - 19) < 0.5 ? "a" : Math.abs(d - 25) < 0.5 ? "b" : ".";
}).join(""));
const PAL = {
  h: "#d3d6d0", H: "#a2a7a0", d: "#717870", S: "#b98058", s: "#94623e", m: "#8a4636", c: "#c9766a", E: "#1f1a16", B: "#e5533d", g: "#cdb97a",
  R: "#8b3a4f", r: "#662a3a", G: "#7CC242", P: "#1d231f", L: "#a6e36a",
  T: "#E5533D", y: "#d9b45a",
};
const SPRPAL = {
  orb: { w: "#f1fbe4", l: "#b9ea88", m: "#7CC242", d: "#5d9b33", r: "#3f7224" },
  rings: { a: "#7CC242", b: "#7CC242" },
  check: { G: "#7CC242" },
  robot: { k: "#2f3831", b: "#1c221e", s: "#141d12", Y: "#c98a2c", A: "#F2A93B" },
};
const CLS = { E: "eyes", a: "ra", b: "rb", A: "aled" };

function spriteSVG(name, scale) {
  const rows = SPR[name], pal = SPRPAL[name] ?? PAL, runs = {};
  rows.forEach((row, y) => {
    for (let x = 0; x < row.length;) {
      const c = row[x]; let n = 1;
      while (row[x + n] === c) n++;
      if (c !== ".") (runs[c] ??= []).push(`M${x} ${y}h${n}v1h-${n}z`);
      x += n;
    }
  });
  const w = rows[0].length, h = rows.length, cls = name === "rings" || name === "robot" || name.startsWith("amma") ? CLS : {};
  return `<svg width="${w * scale}" height="${h * scale}" viewBox="0 0 ${w} ${h}" shape-rendering="crispEdges">` +
    Object.entries(runs).map(([c, d]) => `<path d="${d.join("")}" fill="${pal[c]}"${cls[c] ? ` class="${cls[c]}"` : ""}/>`).join("") + "</svg>";
}

// the file cabinet: an open top drawer of index cards (one colour per kind of row), two closed drawers, a LED
const KIND = { person: "var(--person)", medicine: "var(--medicine)", dose: "var(--dose)", place: "var(--place)", conversation: "var(--conv)" };
const CARDS = {
  amma: ["person", "medicine", "medicine", "dose", "dose", "place", "conversation"],
  appa: ["person", "medicine", "place", "conversation", "conversation"],
  household: ["person", "person", "place", "place", "conversation", "conversation"],
};
function cabinetSVG(cards, s = 5) {
  const r = (x, y, w, h, f, c = "") => `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="${f}"${c ? ` class="${c}"` : ""}/>`;
  let o = "";
  cards.forEach((k, i) => { const h = [5, 4, 6, 4, 5, 6, 4][i]; o += r(4 + 4 * i, 8 - h, 3, h + 1, KIND[k]); });
  o += r(0, 7, 34, 7, "#3a433b") + r(0, 7, 34, 1, "#4d584e", "lip") + r(1, 9, 32, 5, "#323a33") + r(14, 11, 6, 1, "#7d877e");
  o += r(1, 14, 32, 30, "#242a25") + r(1, 14, 1, 30, "#313932") + r(2, 14, 30, 1, "#161a17");
  for (const y of [16, 30]) {
    o += r(3, y, 28, 12, "#2c332d") + r(3, y, 28, 1, "#3a433b") + r(3, y + 11, 28, 1, "#1a1f1b");
    o += r(12, y + 3, 10, 2, "#59625a") + r(14, y + 8, 6, 1, "#6b756c") + r(27, y + 3, 2, 1, "#2d352f", y === 16 ? "cled" : "cled b");
  }
  o += r(2, 44, 30, 2, "#161a17");
  return `<svg width="${34 * s}" height="${46 * s}" viewBox="0 0 34 46" shape-rendering="crispEdges">${o}</svg>`;
}

// a speech-bubble tail: a pixel staircase slanting down to the left (.flip mirrors it). 1 unit = the 2 px border;
// its first row lies on the bubble's bottom border and opens it.
function tailSVG() {
  const r = (x, y, w, f) => `<rect x="${x}" y="${y}" width="${w}" height="1" fill="${f}"/>`;
  let o = "", pr = 29;
  for (let y = 0; y <= 14; y++) {
    const L = 14 - y, Rt = 28 - 2 * y;
    if (Rt <= L) { o += r(L, y, pr - L, "var(--edge)"); break; }
    o += r(L, y, 1, "var(--edge)") + r(L + 1, y, Rt - L - 1, "var(--panel)") + r(Rt, y, pr - Rt, "var(--edge)");
    pr = Rt;
  }
  return `<svg width="58" height="30" viewBox="0 0 29 15" shape-rendering="crispEdges">${o}</svg>`;
}

function pixelMount(root) {
  for (const el of root.querySelectorAll("[data-sprite]")) el.innerHTML = spriteSVG(el.dataset.sprite, +el.dataset.scale);
  for (const el of root.querySelectorAll("[data-cab]")) el.innerHTML = cabinetSVG(CARDS[el.dataset.cab]);
  for (const el of root.querySelectorAll(".tail")) { el.innerHTML = tailSVG(); if (el.classList.contains("flip")) el.style.transform = "scaleX(-1)"; }
}
