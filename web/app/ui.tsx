"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { hindiName, type Parent } from "@/lib/maga";

const PAGES = [
  ["/", "Letters"], ["/setup", "Set up a parent"], ["/care", "Care settings"],
  ["/experts", "Experts"], ["/memory", "What Maga knows"], ["/history", "History"],
] as const;

export function Nav() {
  const path = usePathname();
  return (
    <nav className="nav" aria-label="Pages">
      {PAGES.map(([href, label]) => (
        <Link key={href} href={href} aria-current={path === href ? "page" : undefined}>{label}</Link>
      ))}
    </nav>
  );
}

export function Stamp({ parent, big }: { parent: Parent; big?: boolean }) {
  return <span className={`stamp${big ? " big" : ""}`} aria-hidden><i lang="hi">{hindiName(parent)}</i></span>;
}

/** A round postmark: place and date, with wavy cancellation lines. */
export function Postmark({ place, date }: { place: string; date: string }) {
  return (
    <svg className="postmark" viewBox="0 0 220 120" aria-hidden>
      <g fill="none" stroke="var(--ink)" strokeWidth="2.2">
        <circle cx="60" cy="60" r="50" />
        <circle cx="60" cy="60" r="38" />
        {[34, 50, 66, 82].map((y) => (
          <path key={y} d={`M118 ${y} q12 -8 24 0 t24 0 t24 0 t24 0`} />
        ))}
      </g>
      <defs><path id="pm-arc" d="M22 60 a38 38 0 0 1 76 0" /><path id="pm-arc2" d="M18 64 a42 42 0 0 0 84 0" /></defs>
      <text fontSize="11" fill="var(--ink)" letterSpacing="2" fontFamily="var(--font-literata)">
        <textPath href="#pm-arc" startOffset="50%" textAnchor="middle">{place.toUpperCase()}</textPath>
      </text>
      <text fontSize="10" fill="var(--ink)" letterSpacing="2" fontFamily="var(--font-literata)">
        <textPath href="#pm-arc2" startOffset="50%" textAnchor="middle">MAGA POST</textPath>
      </text>
      <text x="60" y="65" fontSize="13" fill="var(--ink)" textAnchor="middle" fontFamily="var(--font-literata)" fontWeight="600">{date}</text>
    </svg>
  );
}

/** One envelope per parent; picking one opens their page. */
export function Envelopes({ parents, current, onPick, notes }: {
  parents: Parent[]; current?: string; onPick: (id: string) => void; notes?: Record<string, { text: string; warn?: boolean }>;
}) {
  return (
    <div className="envelopes" role="tablist" aria-label="Parent">
      {parents.map((p) => (
        <button key={p.id} role="tab" type="button" className="env" aria-selected={p.id === current} onClick={() => onPick(p.id)}>
          <Stamp parent={p} />
          <span className="to">
            <b>To {p.name}</b>
            <span>{notes?.[p.id] ? <><i className={`dot${notes[p.id].warn ? " warn" : ""}`} aria-hidden />{notes[p.id].text}</> : "at home"}</span>
          </span>
        </button>
      ))}
    </div>
  );
}
