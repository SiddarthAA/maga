// Pixel sprites for teaser.html: one character per pixel, "." is empty (from the deck's slide 16 and ../experts).
const SPR = {
  amma: ["......hHh......", ".....hHHHd.....", "......HHd......", "....hHHdHHd....", "...hHHHdHHHd...", "...HHSSSSSHd...", "...HSSSBSSSd...", "...HSESSSESd...",
    "...ySSSsSSSy...", "....SSSSSSs....", "....SSmmmSs....", ".....sSSSs.....", "......sSs......", "....RRRsRGG....", "...RRRRRGGRr...", "..RRRRRGGRRRr..",
    "..RRRRGGPPPPr..", "..RRRGGSPLLPS..", "..RRGGRSPLLPS..", "..RGGRRRPLLPr..", "..GGRRRRPPPPr..", "..GRRRRRRRRRr.."],
  check: ["......G", ".....GG", "G...GG.", "GG.GG..", ".GGG...", "..G...."],
  mic: ["....GGG....", "...GGGGG...", "...GGGGG...", "...GGGGG...", "...GGGGG...", ".G.GGGGG.G.", ".G..GGG..G.", "..G.....G..", "...GGGGG...", ".....G.....", "...GGGGG..."],
  shield: [".GGGGGGGGG.", ".GGGGGGGGG.", ".GGGGGGG.G.", ".GGGGGG.GG.", ".G.GGG.GGG.", ".GG.G.GGGG.", "..GG.GGGG..", "..GGGGGGG..", "...GGGGG...", "....GGG....", ".....G....."],
  db: ["..GGGGGGG..", ".GGGGGGGGG.", ".GGGGGGGGG.", "..GGGGGGG..", "...........", ".GGGGGGGGG.", ".GGGGGGGGG.", "...........", ".GGGGGGGGG.", ".GGGGGGGGG.", "..GGGGGGG.."],
  chip: ["..G.G.G.G..", ".GGGGGGGGG.", "GG.......GG", ".G.GGGGG.G.", "GG.G...G.GG", ".G.G.G.G.G.", "GG.G...G.GG", ".G.GGGGG.G.", "GG.......GG", ".GGGGGGGGG.", "..G.G.G.G.."],
  apps: ["GGGG...GGGG", "GGGG...GGGG", "GGGG...GGGG", "GGGG...GGGG", "...........", "...........", "...........", "GGGG...GGGG", "GGGG...GGGG", "GGGG...GGGG", "GGGG...GGGG"],
  wave: [".....G.....", ".....G.....", "...G.G.....", "...G.G...G.", ".G.G.G.G.G.", ".G.G.G.G.G.", ".G.G.G.G.G.", "...G.G...G.", "...G.G.....", ".....G.....", ".....G....."],
  lock: ["...........", "...AAAAA...", "..AA...AA..", "..A.....A..", "..A.....A..", ".AAAAAAAAA.", ".AAAAAAAAA.", ".AAAA.AAAA.", ".AAAA.AAAA.", ".AAAAAAAAA.", ".AAAAAAAAA."],
  unlock: ["...GGGGG...", "..GG...GG..", "..G.....G..", "..G........", "..G........", ".GGGGGGGGG.", ".GGGGGGGGG.", ".GGGG.GGGG.", ".GGGG.GGGG.", ".GGGGGGGGG.", ".GGGGGGGGG."],
  arrow: ["G..", "GG.", "GGG", "GG.", "G.."],
  arrowd: ["D..", "DD.", "DDD", "DD.", "D.."],
  trophy: ["..YYYYYYYYY..", "YYYwYYYYYYYYY", "Y.YwYYYYYYY.Y", "Y.YwYYYYYYY.Y", ".YYYYYYYYYYY.", "...YYYYYYY...", "....YYYYY....", ".....YYY.....",
    ".....YYY.....", "....yyyyy....", "...YYYYYYY...", "...YYYYYYY..."],
};
// the orb: a shaded pixel disc lit from the top left; the phone: a handset with the orb on screen; rings around a speaker
SPR.orb = Array.from({ length: 15 }, (_, y) => Array.from({ length: 15 }, (_, x) => {
  const d = Math.hypot(x - 7, y - 7), e = Math.hypot(x - 5, y - 5);
  return d > 7.3 ? "." : d > 6.4 ? "r" : e < 1.6 ? "w" : e < 3.4 ? "l" : e < 6 ? "m" : "d";
}).join(""));
SPR.phone = Array.from({ length: 24 }, (_, y) => Array.from({ length: 14 }, (_, x) => {
  if ((x === 0 || x === 13) && (y === 0 || y === 23)) return ".";
  if (x === 0 || x === 13 || y === 0 || y === 23) return "k";
  if (y < 3 || y > 19 || x < 2 || x > 11) return (y === 21 && (x === 6 || x === 7)) || (y === 1 && x >= 5 && x <= 8) ? "m" : "b";
  const d = Math.hypot(x - 6.5, y - 9.5), e = Math.hypot(x - 5.5, y - 8.5);
  if (d < 3.6) return d > 2.9 ? "r" : e < 1 ? "w" : e < 2 ? "l" : "G";
  return (y === 15 && x >= 3 && x <= 10) || (y === 17 && x >= 4 && x <= 9) ? "t" : "s";
}).join(""));
SPR.rings = Array.from({ length: 27 }, (_, y) => Array.from({ length: 27 }, (_, x) => {
  const d = Math.hypot(x - 13, y - 13);
  return Math.abs(d - 9.6) < 0.5 ? "a" : Math.abs(d - 12.6) < 0.5 ? "b" : ".";
}).join(""));
// generic app icons for the hook: a coloured tile with an 8x8 white glyph (no real logos)
const GLYPH = {
  play: ["..W.....", "..WW....", "..WWW...", "..WWWW..", "..WWWW..", "..WWW...", "..WW....", "..W....."],
  ride: ["........", "..WWWW..", ".WW..WW.", "WWWWWWWW", "W.WWWW.W", "WWWWWWWW", ".W....W.", "........"],
  chat: [".WWWWWW.", "WWWWWWWW", "WW.W.W.W", "WWWWWWWW", ".WWWWWW.", ".WW.....", ".W......", "........"],
  pin: ["..WWWW..", ".WW..WW.", ".WW..WW.", ".WWWWWW.", "..WWWW..", "..WWWW..", "...WW...", "...WW..."],
  pay: ["WWWWWWW.", "...W....", "WWWWWWW.", "...W....", "WWWW....", "..WW....", "...WW...", "....WW.."],
  cam: ["........", "..WWW...", "WWWWWWWW", "WWW..WWW", "WW....WW", "WWW..WWW", "WWWWWWWW", "........"],
};
const TILE = { play: "#e5533d", ride: "#F2A93B", chat: "#7CC242", pin: "#6f9ed6", pay: "#55b9a3", cam: "#a68ad8" };
const PAL = { h: "#d3d6d0", H: "#a2a7a0", d: "#717870", S: "#b98058", s: "#94623e", m: "#8a4636", E: "#1f1a16", B: "#e5533d", R: "#8b3a4f", r: "#662a3a",
  G: "#7CC242", P: "#1d231f", L: "#a6e36a", y: "#d9b45a", A: "#F2A93B", D: "#5b655d" };
const SPRPAL = {
  orb: { w: "#f1fbe4", l: "#b9ea88", m: "#7CC242", d: "#5d9b33", r: "#3f7224" },
  phone: { k: "#4d584e", b: "#262d27", m: "#5b655d", s: "#0d130e", G: "#7CC242", w: "#f1fbe4", l: "#b9ea88", r: "#3f7224", t: "#3c6224" },
  rings: { a: "#7CC242", b: "#7CC242" },
  trophy: { Y: "#F2C14E", y: "#b9862a", w: "#fff3c4" },
};
for (const [k, g] of Object.entries(GLYPH)) {
  SPR["i_" + k] = Array.from({ length: 12 }, (_, y) => Array.from({ length: 12 }, (_, x) =>
    (x === 0 || x === 11) && (y === 0 || y === 11) ? "." : g[y - 2]?.[x - 2] === "W" ? "W" : "T").join(""));
  SPRPAL["i_" + k] = { T: TILE[k], W: k === "ride" ? "#1a1408" : "#ffffff" };
}
const CLS = { amma: { E: "eyes" }, rings: { a: "ra", b: "rb" } };
function spriteSVG(name, k) {
  const rows = SPR[name], pal = { ...PAL, ...SPRPAL[name] }, cls = CLS[name] ?? {}, runs = {};
  rows.forEach((row, y) => { for (let x = 0; x < row.length;) { const c = row[x]; let n = 1; while (row[x + n] === c) n++; if (c !== ".") (runs[c] ??= []).push(`M${x} ${y}h${n}v1h-${n}z`); x += n; } });
  const w = rows[0].length, h = rows.length;
  return `<svg width="${w * k}" height="${h * k}" viewBox="0 0 ${w} ${h}" shape-rendering="crispEdges">` +
    Object.entries(runs).map(([c, d]) => `<path d="${d.join("")}" fill="${pal[c]}"${cls[c] ? ` class="${cls[c]}"` : ""}/>`).join("") + "</svg>";
}
// the file cabinet: an open drawer of index cards (one colour per kind of fact), two closed drawers, a LED each
const KIND = { person: "var(--person)", medicine: "var(--medicine)", dose: "var(--dose)", place: "var(--place)", conversation: "var(--conv)" };
const CARDS = { amma: ["person", "medicine", "medicine", "dose", "dose", "place", "conversation"], appa: ["person", "medicine", "place", "conversation", "conversation"],
  household: ["person", "person", "place", "place", "conversation", "conversation"] };
function cabinetSVG(cards, s) {
  const r = (x, y, w, h, f, c = "") => `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="${f}"${c ? ` class="${c}"` : ""}/>`;
  let o = "";
  cards.forEach((k, i) => { const h = [5, 4, 6, 4, 5, 6, 4][i]; o += r(4 + 4 * i, 8 - h, 3, h + 1, KIND[k]); });
  o += r(0, 7, 34, 7, "#3a433b") + r(0, 7, 34, 1, "#4d584e", "lip") + r(1, 9, 32, 5, "#323a33") + r(14, 11, 6, 1, "#7d877e");
  o += r(1, 14, 32, 30, "#242a25") + r(1, 14, 1, 30, "#313932") + r(2, 14, 30, 1, "#161a17");
  for (const y of [16, 30]) o += r(3, y, 28, 12, "#2c332d") + r(3, y, 28, 1, "#3a433b") + r(3, y + 11, 28, 1, "#1a1f1b") + r(12, y + 3, 10, 2, "#59625a") + r(14, y + 8, 6, 1, "#6b756c") + r(27, y + 3, 2, 1, "#2d352f", y === 16 ? "cled" : "cled b2");
  o += r(2, 44, 30, 2, "#161a17");
  return `<svg width="${34 * s}" height="${46 * s}" viewBox="0 0 34 46" shape-rendering="crispEdges">${o}</svg>`;
}
// a speech-bubble tail: a pixel staircase slanting down to the left; its first row opens the bubble's bottom border
function tailSVG() {
  const r = (x, y, w, f) => `<rect x="${x}" y="${y}" width="${w}" height="1" fill="${f}"/>`;
  let o = "", pr = 29;
  for (let y = 0; y <= 14; y++) {
    const L = 14 - y, Rt = 28 - 2 * y;
    if (Rt <= L) { o += r(L, y, pr - L, "#2b342d"); break; }
    o += r(L, y, 1, "#2b342d") + r(L + 1, y, Rt - L - 1, "#1b211c") + r(Rt, y, pr - Rt, "#2b342d"); pr = Rt;
  }
  return `<svg width="58" height="30" viewBox="0 0 29 15" shape-rendering="crispEdges">${o}</svg>`;
}

// story additions: a diya (the bhajan player), a table lamp for her room
SPR.diya = ["......F......", ".....FfF.....", ".....FfF.....", "....FfwfF....", ".....FfF.....", "......k......", ".BBBBBBBBBBB.", "..BbbbbbbbB..", "...BBBBBBB...", ".....BBB.....", "....BBBBB...."];
SPRPAL.diya = { F: "#F2A93B", f: "#F2C14E", w: "#fff3c4", k: "#3a2a1a", B: "#b9862a", b: "#d9a441" };
CLS.diya = { F: "flame", f: "flame", w: "flame" };
SPR.lamp = ["...LLLLL...", "..LLLLLLL..", ".LLLLLLLLL.", "LLLLLLLLLLL", "....sss....", ".....s.....", ".....s.....", ".....s.....", ".....s.....", "....sss....", "..sssssss.."];
SPRPAL.lamp = { L: "#e6d3a3", s: "#6b5a3e" };
