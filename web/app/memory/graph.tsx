"use client";
// The memory graph canvas (react-force-graph-2d). Loaded with next/dynamic, ssr:false: it needs window.
import { useEffect, useMemo, useRef, useState } from "react";
import ForceGraph2D, { type ForceGraphMethods, type LinkObject, type NodeObject } from "react-force-graph-2d";
import { KINDS, kindOf, type GNode, type Graph } from "./kinds";

const ORDER = Object.keys(KINDS);

type N = NodeObject<GNode>;
type L = LinkObject<GNode, { rel: string }>;
const idOf = (v: unknown) => (typeof v === "object" && v ? (v as N).id : v) as string;
const radius = (n: GNode, center: string) => (n.id === center ? 10 : 4 + Math.min(6, Math.sqrt(n.facts.length) * 1.7));

export default function MemoryGraph({ g, lit, onPick, height = 560 }: { g: Graph; lit: Set<string> | null; onPick: (n: GNode) => void; height?: number }) {
  const wrap = useRef<HTMLDivElement>(null);
  const fg = useRef<ForceGraphMethods<N, L> | undefined>(undefined);
  const fitted = useRef(false);
  const [w, setW] = useState(0);
  const [hover, setHover] = useState<string | null>(null);
  // canvas can't read Tailwind classes, so it reads the same tokens off :root
  const css = useMemo(() => {
    const s = getComputedStyle(document.documentElement);
    const v = (k: string, d: string) => s.getPropertyValue(k).trim() || d;
    return { primary: v("--primary", "#7CC242"), ink: v("--foreground", "#1E3A2B"), muted: v("--muted-foreground", "#6B7B70"), font: getComputedStyle(document.body).fontFamily };
  }, []);
  const still = useMemo(() => matchMedia("(prefers-reduced-motion: reduce)").matches, []);
  const data = useMemo(() => {
    // one link per pair, edges to her turned outward (replay particles flow from her), none to unknown nodes
    const ids = new Set(g.nodes.map((n) => n.id)), seen = new Set<string>();
    const links = g.edges.flatMap((e) => {
      const [s, t] = e.dst === g.center ? [e.dst, e.src] : [e.src, e.dst];
      const k = [s, t].sort().join("|");
      if (s === t || seen.has(k) || !ids.has(s) || !ids.has(t)) return [];
      seen.add(k);
      return [{ source: s, target: t, rel: e.rel }];
    });
    return { nodes: g.nodes.map((n) => (n.id === g.center ? { ...n, fx: 0, fy: 0 } : { ...n })) as N[], links: links as L[] };
  }, [g]);

  useEffect(() => {
    const ro = new ResizeObserver(([e]) => setW(e.contentRect.width));
    ro.observe(wrap.current!);
    return () => ro.disconnect();
  }, []);
  useEffect(() => {
    const f = fg.current;
    if (!f) return;
    // each kind pulls toward its own angle around her, so the kinds read as clusters
    const cluster = (alpha: number) => {
      for (const n of data.nodes) {
        if (n.id === g.center) continue;
        const a = (ORDER.indexOf(kindOf(n.kind)) / ORDER.length) * 2 * Math.PI;
        n.vx = (n.vx ?? 0) + (Math.cos(a) * 190 - (n.x ?? 0)) * 0.05 * alpha;
        n.vy = (n.vy ?? 0) + (Math.sin(a) * 190 - (n.y ?? 0)) * 0.05 * alpha;
      }
    };
    // ponytail: O(n^2) collision with room for the label; fine for the ~20-60 nodes one person has
    const collide = () => {
      const ns = data.nodes;
      for (let i = 0; i < ns.length; i++) for (let j = i + 1; j < ns.length; j++) {
        const a = ns[i], b = ns[j];
        const dx = (b.x ?? 0) - (a.x ?? 0), dy = (b.y ?? 0) - (a.y ?? 0), d = Math.hypot(dx, dy) || 1;
        const min = radius(a, g.center) + radius(b, g.center) + 56;
        if (d >= min) continue;
        const k = ((min - d) / d) * 0.5;
        a.vx = (a.vx ?? 0) - dx * k; a.vy = (a.vy ?? 0) - dy * k;
        b.vx = (b.vx ?? 0) + dx * k; b.vy = (b.vy ?? 0) + dy * k;
      }
    };
    f.d3Force("cluster", cluster as never);
    f.d3Force("collide", collide as never);
    (f.d3Force("charge") as unknown as { strength: (v: number) => void } | undefined)?.strength(-240);
    (f.d3Force("link") as unknown as { distance: (v: number) => void } | undefined)?.distance(105);
    fitted.current = false;
    f.d3ReheatSimulation();
  }, [data, g.center, w]);

  const hot = (l: L) => !!lit && lit.has(idOf(l.source)) && lit.has(idOf(l.target));

  return (
    <div ref={wrap} className="w-full" style={{ height }}>
      {w > 0 && (
        <ForceGraph2D<GNode, { rel: string }>
          ref={fg}
          width={w}
          height={height}
          graphData={data}
          cooldownTicks={140}
          onEngineStop={() => { if (!fitted.current) { fitted.current = true; fg.current?.zoomToFit(500, 72); } }}
          nodeLabel={(n) => `${n.label}: ${n.facts.length} ${n.facts.length === 1 ? "fact" : "facts"}${n.scope === "household" ? ", shared with the household" : ""}`}
          onNodeHover={(n) => setHover(n ? n.id : null)}
          onNodeClick={(n) => onPick(n)}
          nodeCanvasObject={(n, ctx, scale) => {
            const c = n.id === g.center, on = !lit || lit.has(n.id), r = radius(n, g.center);
            const color = c ? css.primary : KINDS[kindOf(n.kind)]?.[1] ?? css.muted;
            const x = n.x ?? 0, y = n.y ?? 0;
            ctx.save();
            ctx.globalAlpha = on ? 1 : 0.14;
            ctx.shadowColor = color;
            ctx.shadowBlur = lit && on ? 28 : c ? 22 : 12;
            ctx.beginPath(); ctx.arc(x, y, r, 0, 2 * Math.PI); ctx.fillStyle = color; ctx.fill();
            ctx.shadowBlur = 0;
            if (c) { ctx.beginPath(); ctx.arc(x, y, r * 0.42, 0, 2 * Math.PI); ctx.fillStyle = "#fff"; ctx.fill(); }
            if (n.scope === "household") { ctx.beginPath(); ctx.arc(x, y, r + 3, 0, 2 * Math.PI); ctx.strokeStyle = color; ctx.lineWidth = 1.4; ctx.stroke(); }
            const fs = (c ? 13 : hover === n.id ? 12.5 : 11) / Math.max(scale, 0.6);
            ctx.font = `${c || hover === n.id ? 600 : 500} ${fs}px ${css.font}`;
            ctx.textAlign = "center"; ctx.textBaseline = "top";
            // during a replay, dimmed nodes keep their label only while hovered
            if (on || hover === n.id) {
              ctx.globalAlpha = 1;
              ctx.fillStyle = on ? css.ink : css.muted;
              ctx.fillText(n.label, x, y + r + 4 + (n.scope === "household" ? 2 : 0));
            }
            ctx.restore();
          }}
          nodePointerAreaPaint={(n, color, ctx) => { ctx.fillStyle = color; ctx.beginPath(); ctx.arc(n.x ?? 0, n.y ?? 0, radius(n, g.center) + 4, 0, 2 * Math.PI); ctx.fill(); }}
          linkCanvasObjectMode={() => "replace"}
          linkCanvasObject={(l, ctx, scale) => {
            const s = l.source as N, t = l.target as N, on = hot(l);
            ctx.save();
            ctx.globalAlpha = lit ? (on ? 0.95 : 0.05) : 0.4;
            ctx.strokeStyle = css.primary; ctx.shadowColor = css.primary; ctx.shadowBlur = on ? 12 : 5;
            ctx.lineWidth = (on ? 2.2 : 1) / Math.max(scale, 0.6);
            ctx.beginPath(); ctx.moveTo(s.x ?? 0, s.y ?? 0); ctx.lineTo(t.x ?? 0, t.y ?? 0); ctx.stroke();
            ctx.restore();
          }}
          linkDirectionalParticles={(l) => (!still && hot(l) ? 4 : 0)}
          linkDirectionalParticleWidth={3.5}
          linkDirectionalParticleSpeed={0.011}
          linkDirectionalParticleColor={() => css.primary}
          autoPauseRedraw={!lit}
        />
      )}
    </div>
  );
}
