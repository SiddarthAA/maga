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
  const data = useMemo(() => ({
    nodes: g.nodes.map((n) => (n.id === g.center ? { ...n, fx: 0, fy: 0 } : { ...n })) as N[],
    links: g.edges.map((e) => ({ source: e.src, target: e.dst, rel: e.rel })) as L[],
  }), [g]);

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
        n.vx = (n.vx ?? 0) + (Math.cos(a) * 150 - (n.x ?? 0)) * 0.06 * alpha;
        n.vy = (n.vy ?? 0) + (Math.sin(a) * 150 - (n.y ?? 0)) * 0.06 * alpha;
      }
    };
    f.d3Force("cluster", cluster as never);
    (f.d3Force("charge") as unknown as { strength: (v: number) => void } | undefined)?.strength(-90);
    (f.d3Force("link") as unknown as { distance: (v: number) => void } | undefined)?.distance(70);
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
          onEngineStop={() => { if (!fitted.current) { fitted.current = true; fg.current?.zoomToFit(500, 48); } }}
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
            ctx.fillStyle = on ? css.ink : css.muted;
            ctx.fillText(n.label, x, y + r + 4 + (n.scope === "household" ? 2 : 0));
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
