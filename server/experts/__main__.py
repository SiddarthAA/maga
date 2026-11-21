"""uv run python -m experts build cards/health.yaml [--no-eval]   ingest sources (+ eval base vs expert)
uv run python -m experts eval cards/health.yaml [--regen] [-n 40] [--rejudge]   eval an already-built expert
uv run python -m experts ask health "What is Metformin for?" [--tenant maga] [--user amma]
uv run python -m experts list
uv run python -m experts create spec.json          (child of experts.create(): JSON-line progress on stdout)"""
import argparse
import asyncio
import json
import sys


def main():
    ap = argparse.ArgumentParser(prog="experts", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["build", "eval", "ask", "list", "create", "cases"])
    ap.add_argument("card", nargs="?")
    ap.add_argument("question", nargs="?")
    ap.add_argument("--tenant")
    ap.add_argument("--user")
    ap.add_argument("--no-eval", action="store_true")
    ap.add_argument("--regen", action="store_true", help="regenerate the eval questions")
    ap.add_argument("--rejudge", action="store_true", help="eval: re-grade the saved answers only")
    ap.add_argument("--only", help="eval: comma-separated categories, e.g. safety_trap,red_flag,missed_dose")
    ap.add_argument("-n", type=int)
    a = ap.parse_args()
    from . import runtime
    if a.cmd == "cases":
        from .cases import run as cases_run
        print(asyncio.run(cases_run()))
        return 0
    if a.cmd == "create":
        from .create import main as create_main
        return create_main(a.card)
    if a.cmd == "list":
        print(json.dumps(runtime.list_experts(), indent=1, ensure_ascii=False))
    elif a.cmd == "ask":
        async def go():
            async for ev in runtime.stream(a.card, a.question, a.tenant, a.user):
                if isinstance(ev, str):
                    print(ev, end="", flush=True)
                else:
                    ev.pop("_prompt")
                    print("\n" + json.dumps({k: v for k, v in ev.items() if k not in ("answer", "spoken")},
                                            ensure_ascii=False, indent=1))
        asyncio.run(go())
    else:
        if a.cmd == "build":
            from .build import ingest
            ingest(a.card)
        if a.cmd == "eval" and a.rejudge:
            from .evaluate import rejudge
            asyncio.run(rejudge(a.card))
        elif a.cmd == "eval" or not a.no_eval:
            from .evaluate import run
            asyncio.run(run(a.card, regen=a.regen, n=a.n, only=a.only.split(",") if a.only else None))


if __name__ == "__main__":
    sys.exit(main())
