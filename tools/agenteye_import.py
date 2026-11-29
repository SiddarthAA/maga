#!/usr/bin/env python3
"""Import Maga's past agent activity into the local AgentEye stack (idempotent; re-run any time).

Sources:
  transcripts  Claude Code transcripts of the build agents (main sessions + subagents), via
               POST /events/import. Subagents are named after their meta description
               (attributionAgent -> agent_id claude-<slug>). Secrets from .env are scrubbed;
               files over 24 MiB get long strings trimmed. Sessions already stored are skipped
               by the server, so a transcript imported while still running stays a snapshot.
  screen       server/data/auto_runs/*.jsonl -> agent_id screen-agent, one session per file
  context      server/data/context/{maga,e2e}/*.db trace table -> context-engine, user/day
  tests        bench/demo/pixel-r*.jsonl (pixel-tester), medicine*.jsonl (e2e-tester)
  backend      server/data/maga.db activity + alerts, tenant maga -> agent_id maga, user/day
Converted sources are written to --out, dry-run through /events/import, then sent to
/events in batches of 500. All data files are opened read-only.

  python3 -I tools/agenteye_import.py --dry-run --out /tmp/agenteye-import
  python3 -I tools/agenteye_import.py --only screen,context
"""

import argparse
import gzip
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROJECTS = Path.home() / ".claude" / "projects"
MAX_IMPORT = 24 * 1024 * 1024  # server limit is 32 MiB uncompressed; stay well under (it holds ~9x in RAM)


def load_env():
    env = {}
    for line in (ROOT / ".env").read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip().removeprefix("export ").strip()] = v.strip().strip("'\"")
    return env


ENV = load_env()
URL, KEY = ENV["AGENTEYE_URL"].rstrip("/"), ENV["AGENTEYE_KEY"]
ENVIRONMENT = ENV.get("AGENTEYE_ENV", "dev")
SECRETS = sorted({v for k, v in ENV.items() if re.search(r"KEY|SECRET|TOKEN|PASSWORD", k) and len(v) >= 8}, key=len, reverse=True)


def scrub(text):
    for s in SECRETS:
        text = text.replace(s, "[redacted:env]")
    return text


def iso(ts):
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def day(ts):
    return datetime.fromtimestamp(ts).astimezone().strftime("%Y-%m-%d")  # local (IST) day


def clip(o, n=1000):
    if isinstance(o, str):
        return o if len(o) <= n else o[:n] + f"...[{len(o) - n} more chars]"
    if isinstance(o, list):
        return [clip(x, n) for x in o]
    if isinstance(o, dict):
        return {k: clip(v, n) for k, v in o.items()}
    return o


def ev(sid, agent, typ, ts, **fields):
    return {
        "session_id": sid,
        "agent_id": agent,
        "type": typ,
        "timestamp": iso(ts),
        "environment": ENVIRONMENT,
        **{k: v for k, v in fields.items() if v is not None},
    }


def http(path, body, ctype, timeout=600):
    req = urllib.request.Request(URL + path, data=body, method="POST", headers={"Authorization": f"Bearer {KEY}", "Content-Type": ctype})
    for attempt in range(6):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and attempt < 5:
                time.sleep(int(e.headers.get("Retry-After") or 2 ** (attempt + 1)))
                continue
            try:
                return e.code, json.loads(e.read() or b"{}")
            except ValueError:
                return e.code, {}
        except urllib.error.URLError:
            if attempt == 5:
                raise
            time.sleep(2 ** (attempt + 1))


def import_file(rel, data, dry, fmt=None):
    q = {"path": rel, "environment": ENVIRONMENT}
    if fmt:
        q["format"] = fmt
    if dry:
        q["dry_run"] = "true"
    return http("/events/import?" + urllib.parse.urlencode(q), gzip.compress(data), "application/gzip")


# ---------- 1. Claude Code transcripts ----------


def slug(desc):
    s = re.sub(r"[^a-z0-9]+", "-", desc.split(":")[0].lower()).strip("-")
    return s[:40].rstrip("-") or "subagent"


def trim_transcript(data, n):
    out = []
    for line in data.splitlines():
        try:
            o = json.loads(line)
        except ValueError:
            continue

        def walk(x):
            if isinstance(x, dict):
                if x.get("type") == "image":
                    return {"type": "text", "text": "[image omitted on import]"}
                return {k: walk(v) for k, v in x.items()}
            if isinstance(x, list):
                return [walk(v) for v in x]
            return clip(x, n)

        out.append(json.dumps(walk(o), ensure_ascii=False))
    return "\n".join(out)


def transcripts(dry):
    files = []
    for d in sorted(PROJECTS.glob(str(ROOT).replace("/", "-") + "*")):
        files += sorted(d.glob("*.jsonl")) + sorted(d.glob("*/subagents/agent-*.jsonl"))
    results = []
    for f in files:
        rel = str(f.relative_to(PROJECTS))
        text = scrub(f.read_text(errors="replace"))
        name = None
        meta = f.with_suffix(".meta.json")
        if meta.exists():
            desc = json.loads(meta.read_text()).get("description") or ""
            if desc:
                name = slug(desc)
                text = re.sub(r'"attributionAgent":"[^"]*"', f'"attributionAgent":"{name}"', text)
                if text.startswith("{"):
                    text = '{"attributionAgent":"%s",' % name + text[1:]
        n, trimmed = 20000, False
        while len(text.encode()) > MAX_IMPORT and n >= 500:
            text, n, trimmed = trim_transcript(text, n), n // 2, True
        code, res = import_file(rel, text.encode(), dry)
        if code == 422 and res.get("error") == "event_too_large":
            text, trimmed = trim_transcript(text, 4000), True
            code, res = import_file(rel, text.encode(), dry)
        sess = res.get("sessions") or [{}]
        row = {
            "file": rel,
            "status": code,
            "agent_id": sess[0].get("agent_id"),
            "trimmed": trimmed,
            **{k: res.get(k) for k in ("events", "accepted", "skipped", "invalid", "existing_sessions", "redacted", "error", "message")},
        }
        print(json.dumps(row), flush=True)
        results.append(row)
    return results


# ---------- 2. screen-agent runs ----------


def screen(r):
    if not r:
        return None
    return clip(f"{r.get('app') or '?'}: " + " | ".join(t[:80] for t in (r.get("texts") or [])[:10]), 1200)


def screen_events():
    out = []
    for f in sorted((ROOT / "server/data/auto_runs").glob("*.jsonl")):
        if time.time() - f.stat().st_mtime < 300:  # a run still being written; the next re-run picks it up
            continue
        rows = [json.loads(l) for l in f.read_text().splitlines() if l.strip()]
        if not rows:
            continue
        sid, A = f.stem, "screen-agent"
        first = next((r for r in rows if r.get("app")), rows[0])
        out.append(ev(sid, A, "agent_start", rows[0]["ts"], goal=rows[0].get("goal") or f"auto mode in {first.get('app') or '?'}"))
        seen, pending = Counter(), None
        for r in rows:
            if "did" in r:
                k = seen[r["step"]]
                seen[r["step"]] += 1
                cid = f"{sid}-{r['step']}" + (f"-{k}" if k else "")
                a = pending if pending and pending.get("step") == r["step"] else None
                t0 = a["ts"] if a else r["ts"]
                out.append(
                    ev(
                        sid,
                        A,
                        "tool_use",
                        t0,
                        tool_name="ui_action",
                        tool_call_id=cid,
                        input=clip(r["did"], 300),
                        step=r["step"],
                        reason=((a or {}).get("action") or {}).get("reason"),
                        screen=screen(a),
                        retry=r.get("retry"),
                    )
                )
                res = r.get("result") or {}
                out.append(
                    ev(
                        sid,
                        A,
                        "tool_result",
                        r["ts"],
                        tool_name="ui_action",
                        tool_call_id=cid,
                        output=clip(res, 500),
                        error=None if r.get("result_ok") else (res.get("error") or "failed"),
                        duration_ms=round((r["ts"] - t0) * 1000, 1),
                    )
                )
                pending = None
            elif r.get("stuck") or (r.get("blocker") and not r.get("action")):
                out.append(
                    ev(
                        sid,
                        A,
                        "error",
                        r["ts"],
                        error_type="stuck" if r.get("stuck") else "blocker",
                        message=f"{r.get('stuck') or r.get('blocker')} (step {r['step']}, recovery {r.get('recovery')})",
                        screen=screen(r),
                    )
                )
            elif r.get("action"):
                pending = r
        last = rows[-1]
        act = last.get("action") or {}
        if "did" in last:
            ok = bool(last.get("result_ok"))
            res = last.get("result") or {}
            summary = (
                res.get("error") or f"{last['did'].get('action')} {(last['did'].get('target') or {}).get('label') or ''}".strip() + " ok"
            )
        elif act:
            ok, summary = act.get("action") in ("done", "ask_user"), f"{act.get('action')}: {act.get('reason') or ''}".strip(": ")
        else:
            ok, summary = False, f"{last.get('stuck') or last.get('blocker') or 'ended'} at step {last.get('step')}"
        out.append(ev(sid, A, "agent_end", last["ts"], outcome="success" if ok else "failure", summary=clip(summary, 500)))
    return out


# ---------- 3. context-engine lookups ----------


def context_events():
    out = []
    for tenant in ("maga", "e2e"):
        for db in sorted((ROOT / "server/data/context" / tenant).glob("*.db")):
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                rows = con.execute("select id, ts, data from trace order by ts").fetchall()
            except sqlite3.Error:
                rows = []
            con.close()
            byday = defaultdict(list)
            for rid, ts, data in rows:
                byday[day(ts)].append((rid, ts, json.loads(data)))
            for d, items in byday.items():
                sid, A = f"ctx-{tenant}-{db.stem}-{d}", "context-engine"
                out.append(ev(sid, A, "agent_start", items[0][1], goal=f"context lookups for {tenant}/{db.stem} on {d}"))
                for rid, ts, x in items:
                    cid = f"{sid}-{rid}"
                    its = x.get("items") or []
                    lat = x.get("latency_ms")
                    out.append(
                        ev(
                            sid,
                            A,
                            "tool_use",
                            ts,
                            tool_name="context.retrieve",
                            tool_call_id=cid,
                            input={"query": clip(x.get("query") or "", 500)},
                        )
                    )
                    out.append(
                        ev(
                            sid,
                            A,
                            "tool_result",
                            ts + (lat or 0) / 1000,
                            tool_name="context.retrieve",
                            tool_call_id=cid,
                            duration_ms=lat,
                            output={
                                "intent": x.get("intent"),
                                "items": {
                                    "count": len(its) if isinstance(its, list) else its,
                                    "top": [clip(i.get("text", ""), 200) for i in its[:5]] if isinstance(its, list) else [],
                                },
                                "used_tokens": x.get("used_tokens"),
                                "budget": x.get("budget"),
                                "latency_ms": lat,
                                "known_facts": x.get("known_facts"),
                                "skipped": x.get("skipped"),
                            },
                        )
                    )
                end = items[-1][1] + (items[-1][2].get("latency_ms") or 0) / 1000
                out.append(ev(sid, A, "agent_end", end, outcome="success", summary=f"{len(items)} lookups"))
    return out


# ---------- 4. test runs ----------


def r1_verdicts():
    md = ROOT / "bench/demo/pixel-r1.md"
    v = {}
    for line in md.read_text().splitlines() if md.exists() else []:
        m = re.match(r"\| (\w+) \|(?:[^|]*\|){2} \*\*(PASS|FAIL|PARTIAL)", line)
        if m:
            v["r" + m[1]] = {"PASS": "success", "FAIL": "failure", "PARTIAL": "partial"}[m[2]]
    return v


def tool_pair(sid, A, cid, ts, name, args, result=None):
    return [
        ev(sid, A, "tool_use", ts, tool_name=name, tool_call_id=cid, input=clip(args, 500)),
        ev(sid, A, "tool_result", ts, tool_name=name, tool_call_id=cid, output=clip(result, 800)),
    ]


def test_events():
    out, verdicts = [], r1_verdicts()
    for f in sorted((ROOT / "bench/demo").glob("pixel-r*.jsonl")):
        rows = [json.loads(l) for l in f.read_text().splitlines() if l.strip()]
        for i, r in enumerate(rows):
            sid, A, tag = f"{f.stem}-{i:02d}-{r.get('tag')}", "pixel-tester", r.get("tag")
            blob = json.dumps(r, ensure_ascii=False)
            outcome = verdicts.get(tag) if f.stem == "pixel-r1" else None
            outcome = outcome or ("failure" if ("अटक" in blob or "Stuck" in blob) else "unknown")
            if "task" in r:  # son's task from the family app
                t = r["task"]
                out.append(ev(sid, A, "agent_start", t["created"], goal=f"{tag} family task: {t.get('request')}", asker=t.get("asker")))
                out.append(
                    ev(
                        sid,
                        A,
                        "agent_end",
                        t["updated"],
                        outcome=outcome,
                        summary=clip(" > ".join(r.get("steps") or []), 1500),
                        task_state=t.get("state"),
                        screens=r.get("screens"),
                    )
                )
                continue
            t0 = r["t0"]
            heard = r.get("heard") or []
            out.append(
                ev(
                    sid,
                    A,
                    "agent_start",
                    t0,
                    goal=clip(f"{tag} {r.get('clip')}: {heard[0] if heard else ''} (start: {r.get('start')})", 500),
                )
            )
            for j, h in enumerate(heard):
                out.append(ev(sid, A, "human_input", t0, input_id=f"{sid}-heard-{j}", response=clip(h, 500)))
            for j, tl in enumerate(r.get("tools") or []):
                out += tool_pair(sid, A, f"{sid}-{j}", t0 + (tl.get("t") or 0), tl.get("name") or "tool", tl.get("args"))
            for j, a in enumerate(r.get("alerts") or []):
                if a.get("severity") == "critical":
                    out.append(ev(sid, A, "error", t0, error_type="critical_alert", message=clip(a.get("text") or "", 500)))
            said = r.get("said") or []
            out.append(
                ev(
                    sid,
                    A,
                    "agent_end",
                    t0 + (r.get("dur") or 0),
                    outcome=outcome,
                    summary=clip(said[-1] if said else "(nothing said)", 800),
                    alerts=clip(r.get("alerts"), 300),
                    blocked=r.get("blocked") or None,
                    end_screen=r.get("end"),
                    ttfa_ms=r.get("ttfa_ms"),
                    auto_run=r.get("auto_run"),
                )
            )
    for f in sorted((ROOT / "bench/demo").glob("medicine*.jsonl")):
        mt = datetime.fromtimestamp(f.stat().st_mtime).astimezone()
        rows = [json.loads(l) for l in f.read_text().splitlines() if l.strip()]
        for i, r in enumerate(rows):
            sid, A = f"{f.stem}-{i:02d}", "e2e-tester"
            hh, mm, ss = map(int, r["at"].split(":"))
            at = mt.replace(hour=hh, minute=mm, second=ss, microsecond=0)
            if at > mt:  # logged before midnight, file written after
                at = at.fromtimestamp(at.timestamp() - 86400).astimezone()
            t0 = at.timestamp()
            out.append(ev(sid, A, "agent_start", t0, goal=clip(r.get("beat") or "", 500), reminder=clip(r.get("reminder"), 500)))
            if r.get("heard"):
                out.append(ev(sid, A, "human_input", t0, input_id=f"{sid}-heard", response=clip(r["heard"], 500)))
            for j, tl in enumerate(r.get("tools") or []):
                tl = tl if isinstance(tl, dict) else {"name": str(tl)}
                out += tool_pair(sid, A, f"{sid}-{j}", t0, tl.get("name") or "tool", tl.get("args") or tl, tl.get("result"))
            tr = r.get("trace")
            if isinstance(tr, dict):
                out += tool_pair(
                    sid,
                    A,
                    f"{sid}-ctx",
                    t0,
                    "context.retrieve",
                    {"query": tr.get("query")},
                    {k: tr.get(k) for k in ("intent", "items", "kinds", "used_tokens", "budget", "ms")}
                    | {"top": [clip(x, 200) for x in (tr.get("texts") or [])[:5]]},
                )
            out.append(
                ev(
                    sid,
                    A,
                    "agent_end",
                    t0 + (r.get("turn_ms") or 0) / 1000,
                    outcome="success" if r.get("ok") else "failure",
                    summary=clip(r.get("why") or r.get("said") or r.get("reply") or r.get("reminder") or "", 800),
                    turn_ms=r.get("turn_ms"),
                    ttfa=r.get("ttfa"),
                )
            )
    return out


# ---------- 5. backend activity ----------


def backend_events():
    con = sqlite3.connect(f"file:{ROOT / 'server/data/maga.db'}?mode=ro", uri=True)
    rows = [("act", *r) for r in con.execute("select id, user, kind, text, ts from activity where tenant='maga'")]
    rows += [
        ("alert", *r) for r in con.execute("select id, user, severity, text, ts from alerts where tenant='maga' and severity='critical'")
    ]
    con.close()
    groups = defaultdict(list)
    for r in rows:
        groups[(r[2], day(r[5]))].append(r)
    out = []
    for (user, d), items in sorted(groups.items()):
        items.sort(key=lambda r: r[5])
        sid, A = f"maga-maga-{user}-{d}", "maga"
        out.append(ev(sid, A, "agent_start", items[0][5], goal=f"Maga with {user} on {d}"))
        kinds = Counter()
        for src, rid, _, kind, text, ts in items:
            kinds[kind] += 1
            cid = f"{src}-{rid}"
            if src == "alert":
                out.append(ev(sid, A, "error", ts, error_type="critical_alert", message=clip(text, 800)))
            elif kind == "turn":
                out.append(ev(sid, A, "human_input", ts, input_id=cid, response=clip(text, 800)))
            else:
                out += tool_pair(sid, A, cid, ts, f"maga.{kind}", {"text": clip(text, 300)}, clip(text, 800))
        out.append(ev(sid, A, "agent_end", items[-1][5], outcome="success", summary=", ".join(f"{n} {k}" for k, n in kinds.most_common())))
    return out


def send_converted(name, events, out_dir, dry):
    path = out_dir / f"{name}.jsonl"
    body = scrub("\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n")
    path.write_text(body)
    code, res = import_file(path.name, body.encode(), True, fmt="agenteye")
    row = {
        "source": name,
        "file": str(path),
        "events": len(events),
        "sessions": res.get("session_count"),
        "dry_status": code,
        "dry_invalid": res.get("invalid"),
        "dry_skipped": res.get("skipped"),
        "agents": sorted({e["agent_id"] for e in events}),
    }
    if not dry:
        lines = body.splitlines()
        acc = skp = 0
        for i in range(0, len(lines), 500):
            code, res = http("/events", "\n".join(lines[i : i + 500]).encode(), "application/x-ndjson", timeout=120)
            if code != 200:
                print(f"  {name} batch {i // 500}: HTTP {code} {res}", file=sys.stderr)
            acc += res.get("accepted", 0)
            skp += res.get("skipped", 0)
        row.update(accepted=acc, skipped=skp)
    print(json.dumps(row), flush=True)
    return row


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="convert and preview; store nothing")
    ap.add_argument("--only", default="screen,context,tests,backend,transcripts")
    ap.add_argument(
        "--out", default=os.path.join(tempfile.gettempdir(), "agenteye-import"), help="where converted JSONL goes (keep it out of the repo)"
    )
    a = ap.parse_args()
    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    conv = {"screen": screen_events, "context": context_events, "tests": test_events, "backend": backend_events}
    for name in a.only.split(","):
        if name == "transcripts":
            transcripts(a.dry_run)
        else:
            send_converted(name, conv[name](), out_dir, a.dry_run)


if __name__ == "__main__":
    main()
