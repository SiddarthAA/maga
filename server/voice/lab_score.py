"""Score the voice-lab samples so the shortlist isn't a guess (Sid's ear still decides).

    cd server && uv run --env-file ../.env python -m voice.lab_score [acoustics] [stt] [judge] [rank]

- acoustics (local, free): median pitch, a breathiness proxy (harmonics-to-noise ratio from autocorrelation;
  breathy/whispery voices score low), and pace (Devanagari characters per second of speech).
- stt: round trip of s2 through OpenAI gpt-transcribe; similarity to the script = how clearly it's spoken.
- judge: gpt-audio-1.5 listens to s1 and s5 and rates warmth, calm, clarity, breathiness, Hindi naturalness,
  and fit as a caring son/daughter talking to an elderly mother.
Results go into each manifest entry's "metrics"; `rank` prints a per-voice table.
"""

from __future__ import annotations

import asyncio
import base64
import difflib
import json
import re
import statistics
import subprocess
import sys

import numpy as np

from .lab import LAB, load, save

SR = 16000


def decode(path) -> np.ndarray:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"], capture_output=True, check=True
    ).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768


def acoustics(x: np.ndarray, text: str) -> dict:
    n, hop = 640, 160  # 40 ms frames, 10 ms hop
    frames = np.lib.stride_tricks.sliding_window_view(x, n)[::hop]
    rms = np.sqrt((frames**2).mean(1))
    voiced = rms > 0.1 * rms.max()
    f0s, hnrs = [], []
    lo, hi = SR // 400, SR // 60  # 60-400 Hz
    for f in frames[voiced]:
        f = f - f.mean()
        spec = np.fft.rfft(f, 2 * n)
        r = np.fft.irfft(np.abs(spec) ** 2)[:n]
        if r[0] <= 0:
            continue
        r = r / r[0]
        lag = lo + int(np.argmax(r[lo:hi]))
        p = float(r[lag])
        if p > 0.3:
            f0s.append(SR / lag)
            hnrs.append(10 * np.log10(p / max(1 - p, 1e-4)))
    idx = np.flatnonzero(voiced)
    span = (idx[-1] - idx[0]) * hop / SR if len(idx) > 1 else len(x) / SR
    letters = len(re.findall(r"[ऀ-ॣ०-ॿa-zA-Z]", text))
    return {
        "f0_hz": round(statistics.median(f0s), 1) if f0s else None,
        "hnr_db": round(statistics.median(hnrs), 1) if hnrs else None,
        "chars_per_s": round(letters / span, 1),
        "dur_s": round(len(x) / SR, 2),
    }


def norm(s: str) -> str:
    return " ".join(re.sub(r"[^\wऀ-ॣ०-ॿ]", " ", s.lower()).split())


JUDGE = """You are auditioning text-to-speech voices for an assistant that phones an elderly Indian mother in Hindi,
speaking as her caring {who}. Listen to the clip (the script is: "{text}"). Rate 1-10 and answer ONLY with JSON:
{{"gender": "male|female", "age": <estimated years>, "warmth": n, "calm": n, "clarity": n,
"breathy": n (10 = very breathy, whispery, husky or seductive), "hindi_natural": n (native, natural Hindi),
"fit": n (how well it suits a warm, comforting, respectful {who} talking to his/her mother), "note": "<8 words max>"}}"""


async def judge(client, e) -> dict:
    audio = base64.b64encode((LAB / e["file"]).read_bytes()).decode()
    who = "son" if e.get("persona", "son") == "son" else "daughter"
    r = await client.chat.completions.create(
        model="gpt-audio-1.5",
        modalities=["text"],
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": JUDGE.format(who=who, text=e["text"])},
                    {"type": "input_audio", "input_audio": {"data": audio, "format": "mp3"}},
                ],
            }
        ],
    )
    out = r.choices[0].message.content
    return json.loads(out[out.index("{") : out.rindex("}") + 1])


async def main(steps):
    import openai

    entries = load()
    client = openai.AsyncOpenAI()
    gate = asyncio.Semaphore(8)

    async def one(e):
        m = e.setdefault("metrics", {})
        path = LAB / e["file"]
        if not path.exists():
            return
        async with gate:
            try:
                if "acoustics" in steps and "hnr_db" not in m and e["sentence_id"] in ("s1", "s2", "s5"):
                    m.update(await asyncio.to_thread(lambda: acoustics(decode(path), e["text"])))
                if "stt" in steps and "stt_sim" not in m and e["sentence_id"] == "s2":
                    t = await client.audio.transcriptions.create(
                        model="gpt-transcribe", file=(path.name, path.read_bytes(), "audio/mpeg"), language="hi"
                    )
                    m["stt_sim"] = round(difflib.SequenceMatcher(None, norm(e["text"]), norm(t.text)).ratio(), 3)
                if "judge" in steps and "judge" not in m and e["sentence_id"] in ("s1", "s5"):
                    m["judge"] = await judge(client, e)
            except Exception as ex:
                print("FAIL", e["id"], str(ex)[:160], flush=True)

    todo = list(entries.values())
    for i in range(0, len(todo), 40):
        await asyncio.gather(*(one(e) for e in todo[i : i + 40]))
        save(entries)
        print(f"scored {min(i + 40, len(todo))}/{len(todo)}", flush=True)


def rank():
    entries = load()
    cmp = json.loads((LAB / "compare.json").read_text()) if (LAB / "compare.json").exists() else {}
    by: dict[str, list] = {}
    for e in entries.values():
        by.setdefault(e["id"].rsplit("/", 1)[0], []).append(e)
    rows = []
    for k, es in by.items():
        ms = [e.get("metrics", {}) for e in es]
        c = cmp.get(k, {})
        mean = lambda xs: round(statistics.mean(xs), 3) if xs else None  # noqa: E731
        row = {
            "voice": k,
            "provider": es[0]["provider"],
            "model": es[0]["model"],
            "persona": es[0].get("persona"),
            "voice_name": es[0]["voice"],
            "settings": es[0]["settings"],
            "n": len(es),
            "fit": c.get("fit_avg"),
            "breathy": c.get("breathy_avg"),
            "final_fit": mean(c.get("final_fit", [])),
            "stt_sim": next((m["stt_sim"] for m in ms if m.get("stt_sim") is not None), None),
            "hnr_db": mean([m["hnr_db"] for m in ms if m.get("hnr_db") is not None]),
            "f0_hz": mean([m["f0_hz"] for m in ms if m.get("f0_hz") is not None]),
            "cps": mean([m["chars_per_s"] for m in ms if m.get("chars_per_s")]),
            "ttfb_ms": round(statistics.median(t)) if (t := [e["ttfb_ms"] for e in es if e.get("ttfb_ms")]) else None,
            "notes": c.get("notes", [])[:4],
        }
        # judged fit (0-1, relative to its group), minus breathiness, plus the final round, gated by intelligibility
        row["score"] = round(
            10 * (row["fit"] or 0) - 4 * (row["breathy"] or 0) + 5 * (row["final_fit"] or 0) + 10 * ((row["stt_sim"] or 0.8) - 0.8), 2
        )
        rows.append(row)
    rows.sort(key=lambda r: -r["score"])
    (LAB / "ranking.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    for persona in ("son", "daughter"):
        print(f"\n== {persona}")
        for r in [r for r in rows if r["persona"] == persona][:15]:
            print(
                f"{r['score']:6.2f} {r['voice'][:58]:58s} fit {r['fit']} breathy {r['breathy']} final {r['final_fit']} "
                f"stt {r['stt_sim']} hnr {r['hnr_db']} f0 {r['f0_hz']} cps {r['cps']} ttfb {r['ttfb_ms']} {r['notes'][:2]}"
            )


# --- comparative judging: an audio LLM rates single clips ~8/10 across the board, but when it hears six side by
# side its rankings are consistent (it picked shubh_enhi_companion as the most breathy of six, twice; Sid's
# complaint exactly). So: groups of 6, same persona and sentence, each judged twice in different orders.
COMPARE = """{n} text-to-speech voices ({letters}) say the same Hindi line as a {who} talking to an elderly mother.
Compare them carefully against each other. Answer ONLY JSON:
{{"most_breathy_to_least": [letters], "best_fit_to_worst": [letters], "notes": {{letter: "<6 words>"}}}}
Breathy = airy, whispery, husky, intimate or seductive. Best fit = warm, comforting, calm, unhurried, clear,
respectful, natural Hindi, sounds like a real {who} (not an ad, not a call centre)."""


async def compare_group(client, es: list[dict], who: str) -> dict[str, dict]:
    letters = [chr(65 + i) for i in range(len(es))]
    content = [{"type": "text", "text": COMPARE.format(n=len(es), letters=", ".join(letters), who=who)}]
    for L, e in zip(letters, es):
        content += [
            {"type": "text", "text": f"Voice {L}:"},
            {"type": "input_audio", "input_audio": {"data": base64.b64encode((LAB / e["file"]).read_bytes()).decode(), "format": "mp3"}},
        ]
    r = await client.chat.completions.create(model="gpt-audio-1.5", modalities=["text"], messages=[{"role": "user", "content": content}])
    out = r.choices[0].message.content
    d = json.loads(out[out.index("{") : out.rindex("}") + 1])
    k = len(es) - 1 or 1
    res = {}
    for L, e in zip(letters, es):
        b, f = d["most_breathy_to_least"], d["best_fit_to_worst"]
        res[e["id"].rsplit("/", 1)[0]] = {
            "breathy": 1 - b.index(L) / k if L in b else None,
            "fit": 1 - f.index(L) / k if L in f else None,
            "note": d.get("notes", {}).get(L, ""),
        }
    return res


async def compare(rounds=2, final=True):
    import random

    import openai

    client, gate = openai.AsyncOpenAI(), asyncio.Semaphore(6)
    entries = load()
    scores: dict[str, dict] = {}

    async def judged(group, who):
        async with gate:
            for attempt in range(2):
                try:
                    return await compare_group(client, group, who)
                except Exception as ex:
                    print("judge retry", str(ex)[:120], flush=True)
            return {}

    def add(res):
        for v, r in res.items():
            s = scores.setdefault(v, {"breathy": [], "fit": [], "notes": []})
            if r["breathy"] is not None:
                s["breathy"].append(r["breathy"])
            if r["fit"] is not None:
                s["fit"].append(r["fit"])
            if r["note"]:
                s["notes"].append(r["note"])

    rng = random.Random(7)
    for persona, who in (("son", "son"), ("daughter", "daughter")):
        for sid in ("s1", "s5"):
            pool = [e for e in entries.values() if e.get("persona") == persona and e["sentence_id"] == sid]
            jobs = []
            for _ in range(rounds):
                rng.shuffle(pool)
                jobs += [pool[i : i + 6] for i in range(0, len(pool), 6) if len(pool[i : i + 6]) >= 3]
            for res in await asyncio.gather(*(judged(g, who) for g in jobs)):
                add(res)
            print(f"compared {persona} {sid}: {len(jobs)} groups", flush=True)
    for v, s in scores.items():
        s["fit_avg"] = round(statistics.mean(s["fit"]), 3) if s["fit"] else None
        s["breathy_avg"] = round(statistics.mean(s["breathy"]), 3) if s["breathy"] else None
    (LAB / "compare.json").write_text(json.dumps(scores, ensure_ascii=False, indent=1))
    if final:  # the top 6 per persona and sentence, judged together three times
        for persona, who in (("son", "son"), ("daughter", "daughter")):
            top = sorted(
                (v for v in scores if entries.get(f"{v}/s1", {}).get("persona") == persona),
                key=lambda v: -(scores[v]["fit_avg"] or 0) + (scores[v]["breathy_avg"] or 0) * 0.5,
            )[:6]
            for sid in ("s1", "s5"):
                group = [entries[f"{v}/{sid}"] for v in top if f"{v}/{sid}" in entries]
                fin = {}
                for _ in range(3):
                    rng.shuffle(group)
                    for v, r in (await judged(group, who)).items():
                        fin.setdefault(v, []).append(r["fit"])
                for v, fs in fin.items():
                    scores[v].setdefault("final_fit", []).extend(f for f in fs if f is not None)
            print(f"final {persona}: {top}", flush=True)
        (LAB / "compare.json").write_text(json.dumps(scores, ensure_ascii=False, indent=1))
    return scores


async def final_round():
    """Cross-provider final per persona on the same three lines: the top 3 Sarvam, the top 2 ElevenLabs and
    2 Gemini voices, judged together 3 times per line. Then each swept voice against its own variants."""
    import random

    import openai

    client, rng = openai.AsyncOpenAI(), random.Random(11)
    entries, rows = load(), json.loads((LAB / "ranking.json").read_text())
    base = lambda r: "--" not in r["voice"].split("/", 1)[1].split("--", 1)[1]  # noqa: E731
    out = {"final": {}, "sweeps": {}}
    for persona in ("son", "daughter"):
        pick = []
        for prov, n in (("sarvam", 3), ("elevenlabs", 2)):
            names = set()
            for r in rows:
                if (
                    r["provider"] == prov
                    and r["persona"] == persona
                    and base(r)
                    and "library" not in r["voice"]
                    and r["voice_name"] not in names
                    and all(f"{r['voice']}/{x}" in entries for x in ("s1", "s2", "s5"))
                ):
                    names.add(r["voice_name"])
                    pick.append(r["voice"])
                if len(names) == n:
                    break
        pick += sorted({e["id"].rsplit("/", 1)[0] for e in entries.values() if e["provider"] == "gemini" and e.get("persona") == persona})[
            :2
        ]
        tally: dict[str, list] = {v: [] for v in pick}
        for sid in ("s1", "s2", "s5"):
            group = [entries[f"{v}/{sid}"] for v in pick]
            for _ in range(3):
                rng.shuffle(group)
                try:
                    for v, r in (await compare_group(client, group, persona)).items():
                        tally[v].append(r)
                except Exception as ex:
                    print("final retry", str(ex)[:100], flush=True)
        standings = sorted(
            (
                (
                    round(statistics.mean(x["fit"] for x in rs if x["fit"] is not None), 3),
                    round(statistics.mean(x["breathy"] for x in rs if x["breathy"] is not None), 3),
                    v,
                    [x["note"] for x in rs][:3],
                )
                for v, rs in tally.items()
                if rs
            ),
            reverse=True,
        )
        out["final"][persona] = standings
        print(f"\n== final {persona}")
        for fit, br, v, notes in standings:
            print(f"  fit {fit:.2f} breathy {br:.2f} {v} {notes}")
    # sweeps: each swept voice, base vs its variants
    variants: dict[str, list] = {}
    for e in entries.values():
        if e["sentence_id"] != "s1" or e["provider"] not in ("sarvam", "elevenlabs"):
            continue
        slug = e["id"].split("/")[1]
        variants.setdefault(slug.split("--")[0] + "--" + slug.split("--")[1], []).append(e)
    for key, es in variants.items():
        if len(es) < 3:
            continue
        tally = {}
        for sid in ("s1", "s5"):
            group = [entries.get(e["id"][:-2] + sid) for e in es]
            group = [g for g in group if g]
            if len(group) < 3:
                continue
            for _ in range(2):
                rng.shuffle(group)
                try:
                    for v, r in (await compare_group(client, group, es[0].get("persona", "son"))).items():
                        tally.setdefault(v, []).append(r)
                except Exception as ex:
                    print("sweep retry", str(ex)[:100], flush=True)
        best = sorted(
            ((round(statistics.mean(x["fit"] for x in rs if x["fit"] is not None), 3), v) for v, rs in tally.items() if rs), reverse=True
        )
        out["sweeps"][key] = best
        print(f"sweep {key}: " + ", ".join(f"{v.split('--', 2)[-1] if v.count('--') > 1 else 'base'} {f}" for f, v in best))
    (LAB / "final.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    steps = sys.argv[1:] or ["acoustics", "stt", "compare", "rank"]
    if set(steps) & {"acoustics", "stt", "judge"}:
        asyncio.run(main(steps))
    if "compare" in steps:
        asyncio.run(compare())
    if "rank" in steps:
        rank()
    if "final" in steps:
        asyncio.run(final_round())
