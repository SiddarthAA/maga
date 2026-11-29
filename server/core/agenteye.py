"""AgentEye telemetry: fire-and-forget NDJSON events to $AGENTEYE_URL/events (docs/research/agenteye.md).

    from core import agenteye
    agenteye.emit(session_id, agent_id, "tool_use", tool_name="x", tool_call_id="1", input={...})

A no-op unless AGENTEYE_URL and AGENTEYE_KEY are set. Never blocks or raises into the caller: events go on a bounded
queue (dropped when full) and a daemon thread posts them in batches (every ~1 s or 50 events, 3 s timeout, one retry
on a 500). Big fields are trimmed to ~4 KB, screens become {screen, nodes, labels}, secrets are redacted.

The run a piece of code belongs to rides in the RUN ContextVar ({sid, agent, failed}): the turn/task hooks set it,
model/tool/guard/context events read it via here(). Outside any run: session bg-<date>, agent 'background'.
"""

from __future__ import annotations

import asyncio
import atexit
import contextvars
import functools
import json
import logging
import os
import queue
import re
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
import uuid
from contextlib import aclosing, contextmanager
from datetime import UTC, datetime

log = logging.getLogger("core.agenteye")

MAX_CHARS, MAX_ITEMS, MAX_EVENT = 4000, 50, 100_000
BATCH, EVERY_S, TIMEOUT_S = 50, 1.0, 3.0
RUN: contextvars.ContextVar[dict | None] = contextvars.ContextVar("agenteye_run", default=None)
LAST: dict = {}  # the last {accepted, skipped} response (smoke tests read it)

_q: queue.Queue = queue.Queue(maxsize=5000)
_lock = threading.Lock()
_thread: threading.Thread | None = None
_bg: set[str] = set()
SECRET = re.compile(r"sk-[A-Za-z0-9_\-]{16,}|AKIA[0-9A-Z]{16}|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]+|Bearer\s+\S+|\b[0-9a-fA-F]{32,}\b")
SECRET_KEY = re.compile(
    r"(?i)(^|_)(api_?key|access_?key|secret(_key)?|password|authorization|cookie|headers|env|"
    r"(access_|refresh_|auth_|api_)?token)$"
)


def enabled() -> bool:
    return bool(os.environ.get("AGENTEYE_URL") and os.environ.get("AGENTEYE_KEY"))


def now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


# --- trimming and redaction ------------------------------------------------------------------------------------


@functools.cache
def _secret_values() -> tuple[str, ...]:
    return tuple(v for k, v in os.environ.items() if len(v) >= 8 and re.search(r"KEY|TOKEN|SECRET|PASSWORD", k, re.I))


def _str(s: str) -> str:
    for v in _secret_values():
        if v in s:
            s = s.replace(v, "[redacted]")
    s = SECRET.sub("[redacted]", s)
    if len(s) <= MAX_CHARS:
        return s
    if " " not in s[:300]:  # base64 (a screenshot, audio): no use in a dashboard
        return f"[blob {len(s)} chars]"
    return s[:MAX_CHARS] + f"... [+{len(s) - MAX_CHARS} chars]"


def _screen(d: dict) -> dict:
    """A screen (read_screen data, the auto loop's view): app, node count, the first labels."""
    nodes = [n for n in d.get("nodes") or [] if isinstance(n, dict)]
    labels = [lb for n in nodes if (lb := str(n.get("text") or n.get("desc") or n.get("label") or "").strip())]
    return {
        "screen": d.get("app") or d.get("package"),
        "nodes": len(nodes),
        "labels": [_str(lb[:40]) for lb in labels[:12]],
        **{k: clean(d[k]) for k in ("ok", "error", "via") if k in d},
    }


def clean(v, depth: int = 0):
    """JSON-safe, trimmed, redacted copy of v."""
    if v is None or isinstance(v, (bool, int, float)):
        return v
    if isinstance(v, str):
        return _str(v)
    if depth > 6:
        return _str(repr(v))
    if isinstance(v, dict):
        if isinstance(v.get("nodes"), list):
            return _screen(v)
        return {str(k): clean(x, depth + 1) for k, x in list(v.items())[:MAX_ITEMS] if not SECRET_KEY.search(str(k))}
    if isinstance(v, (list, tuple, set)):
        v = list(v)
        return [clean(x, depth + 1) for x in v[:MAX_ITEMS]] + ([f"... +{len(v) - MAX_ITEMS} more"] if len(v) > MAX_ITEMS else [])
    if hasattr(v, "__dict__"):  # ToolCall, ToolResult, Verdict
        return clean(vars(v), depth + 1)
    return _str(repr(v))


def messages(msgs) -> list[dict]:
    """llm.py's provider-neutral messages as [{role, content}] (last 12; images and tool parts as short markers)."""
    out = []
    for m in (msgs or [])[-12:]:
        parts = m.get("content") if isinstance(m, dict) else m
        if isinstance(parts, str):
            parts = [{"text": parts}]
        txt = []
        for p in parts or []:
            if "text" in p:
                txt.append(p["text"])
            elif "image" in p:
                txt.append("[image]")
            elif "tool_call" in p:
                c = p["tool_call"]
                txt.append(f"[tool_call {c.name} {json.dumps(c.args, ensure_ascii=False, default=str)[:300]}]")
            elif "tool_result" in p:
                txt.append(f"[tool_result {str(p['tool_result'][1])[:1000]}]")
        out.append({"role": m.get("role", "user") if isinstance(m, dict) else "user", "content": "\n".join(txt)})
    return out


# --- the emitter -----------------------------------------------------------------------------------------------


def emit(session_id: str, agent_id: str, type: str, **fields) -> None:  # noqa: A002 (AgentEye's field name)
    if not enabled():
        return
    try:
        ev = {k: clean(v) for k, v in fields.items() if v is not None}
        ev |= {
            "session_id": str(session_id)[:512],
            "agent_id": str(agent_id),
            "type": type,
            "timestamp": now(),
            "environment": (os.environ.get("AGENTEYE_ENV") or "dev").replace(",", "-"),
        }
        _ensure_thread()
        _q.put_nowait(ev)
    except queue.Full:
        pass  # ponytail: drop on overflow; a counter if drops ever matter
    except Exception as e:  # telemetry never breaks the caller
        log.debug("agenteye emit failed: %r", e)


def _ensure_thread():
    global _thread
    if _thread and _thread.is_alive():
        return
    with _lock:
        if not (_thread and _thread.is_alive()):
            _thread = threading.Thread(target=_worker, name="agenteye", daemon=True)
            _thread.start()


def _line(ev: dict) -> str:
    s = json.dumps(ev, ensure_ascii=False, default=str)
    if len(s) > MAX_EVENT:  # one huge event would 422 the whole batch
        s = json.dumps(
            {k: ev[k] for k in ("session_id", "agent_id", "type", "timestamp", "environment")}
            | {"truncated": True, "note": f"event was {len(s)} chars"}
        )
    return s


def _worker():
    while True:
        batch = [_q.get()]
        deadline = time.monotonic() + EVERY_S
        while len(batch) < BATCH and (left := deadline - time.monotonic()) > 0:
            try:
                batch.append(_q.get(timeout=left))
            except queue.Empty:
                break
        try:
            _post(batch)
        finally:
            for _ in batch:
                _q.task_done()


def _post(batch: list[dict]) -> dict | None:
    body = "\n".join(_line(e) for e in batch).encode()
    req = urllib.request.Request(
        os.environ.get("AGENTEYE_URL", "").rstrip("/") + "/events",
        data=body,
        method="POST",
        headers={"Authorization": f"Bearer {os.environ.get('AGENTEYE_KEY', '')}", "Content-Type": "application/x-ndjson"},
    )
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
                res = json.load(r)
            LAST.clear()
            LAST.update(res)
            log.debug(
                "agenteye accepted=%s skipped=%s%s",
                res.get("accepted"),
                res.get("skipped"),
                "" if not res.get("skipped") else "  <- skipped != 0: a line lacks a required field",
            )
            return res
        except urllib.error.HTTPError as e:
            if e.code >= 500 and attempt == 1:
                continue  # storage hiccup: ingest is idempotent, so the same batch again
            log.debug("agenteye post failed: HTTP %s", e.code)
        except Exception as e:
            log.debug("agenteye post failed: %r", e)
        return None


def flush(timeout: float = 5.0) -> bool:
    """Wait (up to timeout) until every queued event is posted. For scripts and tests; never in a request path."""
    end = time.monotonic() + timeout
    while _q.unfinished_tasks and time.monotonic() < end:
        time.sleep(0.05)
    return not _q.unfinished_tasks


atexit.register(flush, 2.0)


# --- runs and pairs --------------------------------------------------------------------------------------------


def here() -> tuple[str, str]:
    """(session_id, agent_id) of the run this code is in; outside any: bg-<date> / 'background'."""
    if r := RUN.get():
        return r["sid"], r["agent"]
    sid = f"bg-{time.strftime('%Y-%m-%d')}"
    if sid not in _bg and enabled():
        _bg.add(sid)
        start(sid, "background", "background work outside a turn: extraction, briefs, notifications")
    return sid, "background"


def enter(sid: str, agent: str) -> dict:
    """Make the current task part of run (sid, agent). Its child tasks inherit it."""
    run = {"sid": sid, "agent": agent, "failed": False}
    RUN.set(run)
    return run


def start(sid: str, agent: str, goal: str = "", **fields):
    emit(sid, agent, "agent_start", goal=goal, **fields)


def end(sid: str, agent: str, outcome: str = "success", summary="", **fields):
    if not isinstance(summary, str):  # a plan or a task result dict
        summary = json.dumps(clean(summary), ensure_ascii=False)
    emit(sid, agent, "agent_end", outcome=outcome, summary=summary, **fields)


def error(e: BaseException | None = None, **fields):
    """An error event in the current run (default: the exception being handled); the run ends as a failure."""
    if not enabled():
        return
    e = e or sys.exc_info()[1]
    if r := RUN.get():
        r["failed"] = True
    emit(
        *here(),
        "error",
        error_type=type(e).__name__ if e else "Error",
        message=str(e)[:1000] if e else "",
        traceback="".join(traceback.format_exception(e))[-MAX_CHARS:] if e else None,
        **fields,
    )


@contextmanager
def pair(open_type: str, close_type: str, id_key: str, **fields):
    """open_type now, close_type on exit (with duration_ms) in the current run. Yields a dict for the closing fields;
    an exception becomes its error. Both events carry id_key (a fresh id if fields lacks one), tool_name and hook_name."""
    sid, agent = here()
    fields[id_key] = str(fields.get(id_key) or uuid.uuid4().hex[:12])
    same = {k: fields[k] for k in (id_key, "tool_name", "hook_name") if k in fields}
    emit(sid, agent, open_type, **fields)
    out, t0 = {}, time.perf_counter()
    try:
        yield out
    except BaseException as e:
        out.setdefault("error", "cancelled" if isinstance(e, asyncio.CancelledError) else f"{type(e).__name__}: {e}")
        raise
    finally:
        emit(sid, agent, close_type, **same, duration_ms=round((time.perf_counter() - t0) * 1000, 1), **out)


# --- hooks (one line each at the boundaries) -------------------------------------------------------------------


async def model_stream(model: str, system: str, msgs: list, tools: list | None, gen):
    """llm.stream's wrapper: model_request now, model_response when the stream ends or is dropped. Swallows the
    provider's last {input_tokens, output_tokens, stop_reason} dict (always, so callers never see it)."""
    on = enabled()
    sid, agent = here() if on else ("", "")
    if on:
        emit(
            sid,
            agent,
            "model_request",
            model=model,
            system=system,
            messages=messages(msgs),
            tools=[t.get("name") for t in tools or []] or None,
        )
    text, calls, meta, err, t0 = [], [], {}, None, time.perf_counter()
    try:
        async for ev in gen:
            if isinstance(ev, dict):
                meta = ev
                continue
            if isinstance(ev, str):
                text.append(ev)
            else:
                calls.append({"name": getattr(ev, "name", ""), "args": getattr(ev, "args", None)})
            yield ev
    except GeneratorExit:
        raise
    except BaseException as e:
        err = "cancelled" if isinstance(e, asyncio.CancelledError) else f"{type(e).__name__}: {e}"
        raise
    finally:
        if on:
            emit(
                sid,
                agent,
                "model_response",
                model=model,
                role="assistant",
                content="".join(text),
                tool_calls=calls or None,
                input_tokens=meta.get("input_tokens"),
                output_tokens=meta.get("output_tokens"),
                stop_reason=meta.get("stop_reason") or ("error" if err else None),
                error=err,
                duration_ms=round((time.perf_counter() - t0) * 1000, 1),
            )


def traced_turn(fn):
    """Session.turn(tr): one AgentEye session per turn, agent 'maga': her words in, Maga's spoken reply out."""

    @functools.wraps(fn)
    async def wrap(s, tr, *a, **k):
        if not enabled():
            return await fn(s, tr, *a, **k)
        n = s.__dict__["_ae_turns"] = s.__dict__.get("_ae_turns", 0) + 1
        sid = f"turn-{s.tenant}-{s.user}-{s.id}-{n}"
        run = {"sid": sid, "agent": "maga", "failed": False}
        tok = RUN.set(run)
        en = getattr(tr, "english", None)
        start(
            sid,
            "maga",
            tr.text if not en or en == tr.text else f"{tr.text} (English: {en})",
            user=s.user,
            lang=getattr(tr, "lang", None) or getattr(s, "speak_lang", None),
            mode=getattr(s, "mode", None),
        )
        outcome = "failure"
        try:
            r = await fn(s, tr, *a, **k)
            outcome = "failure" if run["failed"] else "success"
            return r
        except asyncio.CancelledError:
            outcome = "cancelled"  # she spoke again, or the session closed
            raise
        except Exception as e:
            error(e)
            raise
        finally:
            end(sid, "maga", outcome, getattr(s, "said", "") or "")
            RUN.reset(tok)

    return wrap


def traced_tool(fn):
    """Session.tool(call): tool_use/tool_result; a 'confirm' is human_wait/human_input."""

    @functools.wraps(fn)
    async def wrap(s, call, *a, **k):
        if not enabled():
            return await fn(s, call, *a, **k)
        if call.name == "confirm":
            with pair(
                "human_wait", "human_input", "input_id", input_id=call.id, prompt=(call.args or {}).get("question"), options=["yes", "no"]
            ) as out:
                r = await fn(s, call, *a, **k)
                d = r.data or {}
                out.update(
                    response=d["heard"] if "heard" in d else ("yes" if d.get("confirmed") else "no"), via=d.get("via"), error=d.get("error")
                )
                return r
        with pair("tool_use", "tool_result", "tool_call_id", tool_call_id=call.id, tool_name=call.name, input=call.args) as out:
            r = await fn(s, call, *a, **k)
            out.update(output=r.data, ok=r.ok, error=None if r.ok else (r.data or {}).get("error") or "failed")
            return r

    return wrap


GUARD_OUTCOME = {"safe": "allow", "suspicious": "modify", "emergency": "modify"}


def traced_guard(fn):
    """Session.check(text, source): hook_triggered/hook_completed, hook 'guard', outcome allow|modify|deny."""

    @functools.wraps(fn)
    async def wrap(s, text, source, *a, **k):
        if not enabled():
            return await fn(s, text, source, *a, **k)
        with pair("hook_triggered", "hook_completed", "hook_id", hook_name="guard", trigger_event=source, input=text) as out:
            v = await fn(s, text, source, *a, **k)
            out.update(
                outcome=GUARD_OUTCOME.get(v.risk, "deny"),
                verdict={"risk": v.risk, "reason": v.reason, "confidence": getattr(v, "confidence", None)},
            )
            return v

    return wrap


def traced_retrieve(budget: int | None = None):
    """Session.retrieve(query): one tool 'context.retrieve', output read from the pack's trace dict."""

    def deco(fn):
        @functools.wraps(fn)
        async def wrap(s, query, *a, **k):
            if not enabled():
                return await fn(s, query, *a, **k)
            with pair("tool_use", "tool_result", "tool_call_id", tool_name="context.retrieve", input=query) as out:
                pack = await fn(s, query, *a, **k)
                tr = getattr(pack, "trace", None) or {}
                out["output"] = {
                    "intent": tr.get("intent"),
                    "items": len(pack.items),
                    "used_tokens": pack.tokens,
                    "budget": budget,
                    "latency_ms": round(pack.ms, 1),
                    "memo": tr.get("memo"),
                    "entities": tr.get("entities"),
                    "known_facts": getattr(pack, "known_facts", None),
                    "top": [f"{i.kind}: {i.text[:120]}" for i in pack.items[:5]],
                }
                return pack

        return wrap

    return deco


def traced_expert(fn):
    """experts.ask(name, question, ...): a sub-agent 'expert:<name>' in the caller's session."""

    @functools.wraps(fn)
    async def wrap(name, question, *a, **k):
        if not enabled():
            return await fn(name, question, *a, **k)
        sid, parent = here()
        agent = f"expert:{name}"
        tok = RUN.set({"sid": sid, "agent": agent, "failed": False})
        start(sid, agent, question, parent_id=parent, origin=k.get("origin"))
        outcome, summary, risk = "failure", "", None
        try:
            r = await fn(name, question, *a, **k)
            if isinstance(r, dict):
                summary, risk = r.get("answer") or r.get("plan") or r.get("spoken") or "", r.get("risk")
            outcome = "success"
            return r
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        except Exception as e:
            summary = f"{type(e).__name__}: {e}"
            raise
        finally:
            end(sid, agent, outcome, summary, risk=risk)
            RUN.reset(tok)

    return wrap


def traced_auto(fn):
    """Brain._auto(turn, goal, p, out, ...): the screen agent, a sub-agent of the run it's in. Its device steps
    (session.tool) land under 'screen-agent' because this sets RUN in the consumer's context while it iterates."""

    @functools.wraps(fn)
    def wrap(self, turn, goal, p, out, *a, **k):
        g = fn(self, turn, goal, p, out, *a, **k)
        return _sub_agent(g, "screen-agent", goal, out) if enabled() else g

    return wrap


async def _sub_agent(g, agent: str, goal: str, out: dict):
    sid, parent = here()
    prev = RUN.get()
    RUN.set({"sid": sid, "agent": agent, "failed": False})  # set, not reset: a generator may finish in another context
    start(sid, agent, goal, parent_id=parent)
    outcome = "failure"
    try:
        async with aclosing(g):
            async for x in g:
                yield x
        outcome = "success" if out.get("ok") or out.get("confirmed") else "failure"
    except (GeneratorExit, asyncio.CancelledError):
        outcome = "cancelled"
        raise
    finally:
        RUN.set(prev)
        end(sid, agent, outcome, "booked" if out.get("confirmed") else str(out.get("why") or ("done" if out.get("ok") else "stopped")))


_tasks: dict[str, dict] = {}
TASK_END = {"done": "success", "failed": "failure", "declined": "declined", "cancelled": "cancelled"}


def task_state(t: dict | None):
    """api/tasks.update(): a family task's state change. Session task-<id>, agent 'family-task'; needs_approval is
    human_wait for the son, the next state his human_input; a final state is agent_end."""
    if not t or not enabled():
        return
    sid, st, mem = f"task-{t['id']}", t.get("state"), _tasks.setdefault(t["id"], {})
    if not mem.get("started"):
        mem["started"] = True
        start(sid, "family-task", t.get("request") or "", expert=t.get("expert"), user=t.get("user"), asker=t.get("asker"))
    if (wait := mem.pop("wait", None)) and st != "needs_approval":
        emit(sid, "family-task", "human_input", input_id=wait, response="approved" if st == "running" else st)
    if st == "needs_approval":
        ap = t.get("approval")
        ap = json.loads(ap) if isinstance(ap, str) and ap.startswith("{") else ap
        mem["wait"] = uuid.uuid4().hex[:12]
        emit(
            sid,
            "family-task",
            "human_wait",
            input_id=mem["wait"],
            prompt=(ap or {}).get("question") if isinstance(ap, dict) else ap,
            options=["approve", "decline"],
        )
    if st in TASK_END:
        _tasks.pop(t["id"], None)
        end(sid, "family-task", TASK_END[st], t.get("result") or t.get("error") or st)
