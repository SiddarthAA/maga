"""Voice lab: the same Hindi lines across providers, voices and settings, for Sid to pick by ear.

    cd server && uv run --env-file ../.env python -m voice.lab <batch> [<batch> ...]
Batches are listed in BATCHES. Writes server/data/voice_lab/<provider>/<slug>/<sid>.mp3 and rewrites
server/data/voice_lab/manifest.json after every few samples (the /voices page reads it while we work).
Re-running skips samples that already exist, so no credits are spent twice.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

import httpx

LAB = Path(__file__).resolve().parents[1] / "data/voice_lab"
SENT = {  # fully Devanagari (docs/decisions.md #33), plus one raw mixed-script copy of s2
    "s1": "नमस्ते माँ, मैं मगा हूँ। आज आप कैसी हैं? खाना खाया?",
    "s2": "माँ, आपके फ़ोन पर एक मैसेज आया है जिसमें ओटीपी माँगा गया है। किसी को मत बताइए। मैं रवि भैया को व्हाट्सऐप पर बता देता हूँ।",
    "s3": "चलिए, यूट्यूब पर हनुमान चालीसा का वीडियो लगा देता हूँ।",
    "s4": "आपकी रात वाली दवाई मेटफॉर्मिन पाँच सौ एमजी है, खाने के बाद लीजिए।",
    "s5": "माँ, घबराइए मत। आराम से बैठ जाइए, मैंने रवि को बता दिया है।",
    "s2mix": "माँ, आपके phone पर एक message आया है जिसमें OTP माँगा गया है। किसी को मत बताइए। मैं Ravi भैया को WhatsApp पर बता देता हूँ।",
}
ALL = list(SENT)
# Round 6 demo lines (docs/decisions.md #50): all Devanagari, English words transliterated
DEMO = {
    "d1": "नमस्ते माँ, मैं मगा हूँ। आज आप कैसी हैं? खाना खाया?",
    "d2": "माँ, रात की दवाई का समय हो गया। मेटफॉर्मिन पाँच सौ लीजिए।",
    "d3": "माँ, अभी जो मैसेज आया है वो धोखा लग रहा है। किसी को ओटीपी, पिन या पैसे मत दीजिए। मैं रवि भैया को बता देता हूँ।",
    "d4": "हाँ माँ, डोलो छह सौ पचास बीपी की गोली के साथ ले सकती हैं। दिन में चार से ज़्यादा मत लीजिए, और बुखार तीन दिन रहे तो डॉक्टर को दिखाइए।",
    "d5": "माँ, घबराइए मत, मैं यहीं हूँ। क्या मैं रवि भैया को या एम्बुलेंस को फ़ोन लगा दूँ?",
}
SENT.update(DEMO)
# the daughter set: the same lines with the 'मैं' verbs in the feminine (SENT includes the demo lines)
SENT_F = {k: v.replace("बता देता हूँ", "बता देती हूँ").replace("लगा देता हूँ", "लगा देती हूँ") for k, v in SENT.items()}

# --- Sarvam -------------------------------------------------------------------
# bulbul:v2 (the only one with pitch/loudness) is deprecated by the API, so the knobs are model, voice, pace, temperature.
V3_MALE = "shubh aditya rahul rohan amit dev ratan varun manan sumit kabir aayan ashutosh advait anand tarun sunny mani gokul vijay mohit rehan soham".split()
V3_FEMALE = "ritu priya neha pooja simran kavya ishita shreya roopa tanya shruti suhani kavitha rupali".split()
# every male hi/enhi persona of bulbul:v4-flash except kids/sports/suspense/ads/character styles
V4_MALE = """aayan_hi_conversational amit_hi_conversational ashutosh_hi_conversational kabir_hi_conversational
manan_hi_conversational rahul_hi_conversational sumit_hi_conversational aditya_hi_conversational mani_hi_conversational
mohit_hi_conversational tarun_hi_conversational shubh_hi_customer shubh_hi_recovery shubh_hi_devotional shubh_hi_ecomm
shubh_hi_stories_mixed shubh_enhi_companion shubh_enhi_banking sunny_enhi_customer ratan_hi_latenight_warm
ratan_hi_latenight ratan_hi_recovery ratan_hi_documentary ratan_hi_devotional ratan_hi_social ratan_hi_customer_expressive
mani_hi_devotional nachiket_hi_devotional girish_hi_devotional anand_hi_documentary anand_hi_news mahesh_hi_documentary
rehan_hi_social chirag_hi_social vaibhav_hi_social vipul_hi_social aditya_hi_sales tarun_hi_sales""".split()
# female hi/enhi personas in warm/calm styles (companion, conversational, assistant, customer_warm, medical, narration...)
V4_FEMALE = """kavya_hi_conversational roopa_hi_companion roopa_hi_conversational roopa_hi_narration shalini_hi_companion
sanchita_hi_assistant sarika_hi_conversation shreya_hi_conversational simran_hi_assistant simran_hi_conversation
ritu_hi_customer_warm ritu_hi_conversation ritu_hi_medical ishita_hi_devotional aparna_hi_customer aarti_hi_customer
chaitra_hi_customer tanya_hi_narration shilpa_hi_narration priya_hi_recovery suman_hi_companion ishita_enhi_companion
sanchita_enhi_companion shalini_enhi_companion simran_enhi_companion""".split()
SARVAM_RATE = {"bulbul:v3": 3.0, "bulbul:v4-flash": 2.0}  # ₹ per 1,000 chars

# --- ElevenLabs (free tier: premade voices only; library and designed voices return 402/403) -----------
EL_VOICES = {  # premade, name -> id
    "brian": "nPczCjzI2devNBz1zQrb",
    "eric": "cjVigY5qzO86Huf0OWal",
    "chris": "iP95p4xoKVk53GoZ742B",
    "george": "JBFqnCBsd6RMkjVDRZzb",
    "will": "bIHbv24MWmeRgasZH58o",
    "daniel": "onwK4e9ZLuTAKqWW03F9",
    "bill": "pqHfZKP75CvOlQylNhV4",
    "roger": "CwhRBWXzGAHq8TQ4Fs17",
    "sarah": "EXAVITQu4vr4xnSDxMaL",
    "alice": "Xb7hH8MSUJpSbSDYk0k2",
    "matilda": "XrExE9yKIg1WjnnlVkGX",
    "bella": "hpp4J3VqNfWAUOO0d1Us",
}
EL_VOICES.update({"amit_gupta": "Sxk6njaoa7XLsAFT7WcN", "raju": "zT03pEAEi0VHKciJODfn"})  # Indian library (paid)
EL_FEMALE = {"sarah", "alice", "matilda", "bella"}

# --- Gemini 3.8 Flash TTS through treg.to (worst-case fallback; ~$0.0034 a line, no streaming through the CLI) ----
GEM_SON, GEM_DAUGHTER = ["Achird", "Iapetus", "Umbriel", "Charon"], ["Sulafat", "Vindemiatrix"]
GEM_STYLE = "gentle, warm, calm, unhurried and clear, like a caring {who} talking to an elderly mother; never breathy"
FEMALE = set(V3_FEMALE) | set(V4_FEMALE) | EL_FEMALE | set(GEM_DAUGHTER)


def persona(voice: str) -> str:
    return "daughter" if voice in FEMALE else "son"


def text_for(j) -> str:
    return (SENT_F if persona(j["voice"]) == "daughter" else SENT)[j["sentence_id"]]


EL_MULT = {
    "eleven_v4": 1,
    "eleven_v3": 1,
    "eleven_multilingual_v2": 1,
    "eleven_v4_turbo": 0.5,
    "eleven_flash_v2_5": 0.5,
    "eleven_turbo_v2_5": 0.5,
    "eleven_v3_conversational": 0.5,
}
EL_BASE = {"stability": 0.7, "similarity_boost": 0.75, "style": 0.0, "use_speaker_boost": True}


def job(provider, model, voice, sid, **settings):
    return {"provider": provider, "model": model, "voice": voice, "sentence_id": sid, "settings": settings}


def sarvam_jobs(models_voices, sids, **settings):
    s = {"pace": 0.9, **settings}
    return [job("sarvam", m, v, sid, **s) for m, vs in models_voices for v in vs for sid in sids]


def el_jobs(models, voices, sids, **settings):
    return [job("elevenlabs", m, v, sid, **{**EL_BASE, **settings}) for m in models for v in voices for sid in sids]


BATCHES = {
    # Sarvam: screen every male voice on the greeting and the hard line, then fill the rest
    "sarvam-screen": lambda: sarvam_jobs([("bulbul:v3", V3_MALE + V3_FEMALE), ("bulbul:v4-flash", V4_MALE + V4_FEMALE)], ["s1", "s2"]),
    "sarvam-rest": lambda: sarvam_jobs(
        [("bulbul:v3", V3_MALE + V3_FEMALE), ("bulbul:v4-flash", V4_MALE + V4_FEMALE)], ["s3", "s4", "s5", "s2mix"]
    ),
    "sarvam-female": lambda: sarvam_jobs([("bulbul:v3", V3_FEMALE), ("bulbul:v4-flash", V4_FEMALE)], ALL),
    # ElevenLabs: every premade voice x the Hindi-capable models on the greeting
    "el-screen": lambda: el_jobs(["eleven_v4", "eleven_multilingual_v2", "eleven_v3"], list(EL_VOICES), ["s1"]),
    "el-fast": lambda: el_jobs(["eleven_v4_turbo", "eleven_flash_v2_5"], list(EL_VOICES), ["s1"]),
    "gemini": lambda: [
        job("gemini", "gemini-3.8-flash-tts", v, sid, style="son" if v in GEM_SON else "daughter")
        for v in GEM_SON + GEM_DAUGHTER
        for sid in ("s1", "s2", "s5")
    ],
}


def top(provider: str, persona_: str, n: int, base_only=True) -> list[dict]:
    """Best voices so far from ranking.json (voice.lab_score), skipping sweep variants and library previews."""
    rows = json.loads((LAB / "ranking.json").read_text())
    rows = [
        r
        for r in rows
        if r["provider"] == provider
        and r["persona"] == persona_
        and "library" not in r["voice"]
        and (not base_only or "--" not in r["voice"].split("/", 1)[1].split("--", 1)[1])
    ]
    return rows[:n]


def sweep_sarvam():
    out = []
    for p in ("son", "daughter"):
        for r in top("sarvam", p, 4):
            for s in ({"pace": 0.8}, {"pace": 1.0}, {"pace": 0.9, "temperature": 0.3}, {"pace": 0.9, "temperature": 0.9}):
                out += [job("sarvam", r["model"], r["voice_name"], sid, **s) for sid in ("s1", "s5")]
    return out


def el_full():  # the leading ElevenLabs voices (one model each) on the remaining lines
    out = []
    for p, n in (("son", 3), ("daughter", 2)):
        seen = set()
        for r in top("elevenlabs", p, 12):
            if r["voice_name"] in seen or len(seen) == n:
                continue
            seen.add(r["voice_name"])
            out += [job("elevenlabs", r["model"], r["voice_name"], sid, **r["settings"]) for sid in ("s2", "s3", "s4", "s5", "s2mix")]
    return out


def sweep_el():
    out = []
    for p in ("son", "daughter"):
        for r in top("elevenlabs", p, 1):
            for s in (
                {"stability": 0.4},
                {"stability": 0.55},
                {"stability": 0.85},
                {"similarity_boost": 0.5},
                {"similarity_boost": 0.95},
                {"style": 0.2},
                {"style": 0.4},
                {"use_speaker_boost": False},
                {"speed": 0.9},
            ):
                out.append(job("elevenlabs", r["model"], r["voice_name"], "s1", **{**r["settings"], **s}))
    return out


BATCHES.update({"sarvam-sweep": sweep_sarvam, "el-full": el_full, "el-sweep": sweep_el})
# the sweep winners on every line, so Sid hears the recommended settings everywhere
PICKS = [
    ("bulbul:v4-flash", "rahul_hi_conversational", {"pace": 0.9, "temperature": 0.3}),
    ("bulbul:v4-flash", "kavya_hi_conversational", {"pace": 1.0}),
    ("bulbul:v4-flash", "shubh_hi_customer", {"pace": 1.0}),
]
BATCHES["picks"] = lambda: [job("sarvam", m, v, sid, **st) for m, v, st in PICKS for sid in ALL]

# Round 6: the ElevenLabs demo shortlist (free tier = premade voices; the lab's best on the fast models)
EL_SHORT = {"george": "eleven_flash_v2_5", "eric": "eleven_flash_v2_5", "alice": "eleven_flash_v2_5", "sarah": "eleven_multilingual_v2"}
EL_OTHER = {"eleven_flash_v2_5": "eleven_multilingual_v2", "eleven_multilingual_v2": "eleven_flash_v2_5"}
# the tuned config per shortlisted voice (side-by-side judging of el-demo-tune, el_demo_tune.json)
EL_PICK = {
    "george": ("eleven_flash_v2_5", {"stability": 0.85, "similarity_boost": 0.9, "speed": 0.9}),
    "eric": ("eleven_flash_v2_5", {"speed": 0.9}),
    "alice": ("eleven_flash_v2_5", {"stability": 0.85, "similarity_boost": 0.9, "speed": 0.9}),
    "sarah": ("eleven_multilingual_v2", {"speed": 0.9}),
}
BATCHES["el-demo"] = lambda: [job("elevenlabs", m, v, sid, **{**EL_BASE, **st}) for v, (m, st) in EL_PICK.items() for sid in DEMO]
# Sid's call (round 6): Sarvam stays the TTS, persona is the son; the default voice on the 5 demo lines
BATCHES["sarvam-demo"] = lambda: [
    job("sarvam", "bulbul:v4-flash", "rahul_hi_conversational", sid, pace=0.9, temperature=0.3) for sid in DEMO
]
BATCHES["el-demo-tune"] = lambda: [
    job("elevenlabs", m, v, "d1", **{**EL_BASE, **st})
    for v, m0 in EL_SHORT.items()
    for m, st in ((m0, {"speed": 0.9}), (EL_OTHER[m0], {"speed": 0.9}), (m0, {"speed": 0.9, "stability": 0.85, "similarity_boost": 0.9}))
]


def slug(j) -> str:
    s = j["settings"]
    extra = "-".join(
        f"{k[:4]}{v}"
        for k, v in sorted(s.items())
        if (j["provider"], k, v) not in (("sarvam", "pace", 0.9), *(("elevenlabs", k2, v2) for k2, v2 in EL_BASE.items()))
    )
    return f"{j['model'].replace(':', '-')}--{j['voice']}" + (f"--{extra}" if extra else "")


def load() -> dict:
    try:
        return {e["id"]: e for e in json.loads((LAB / "manifest.json").read_text())}
    except FileNotFoundError:
        return {}


def save(entries: dict):
    merged = {**load(), **entries}  # merge with the file: another lab process (generator or scorer) may be writing too
    tmp = LAB / f"manifest.json.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(sorted(merged.values(), key=lambda e: e["id"]), ensure_ascii=False, indent=1))
    tmp.replace(LAB / "manifest.json")  # atomic: the page never reads half a file


async def sarvam(client, j, text):
    from sarvamai import AsyncSarvamAI  # noqa: F401  (client is an AsyncSarvamAI)

    s = j["settings"]
    t0, first, out = time.perf_counter(), None, bytearray()
    async for b in client.text_to_speech.convert_stream(
        text=text, language_code="hi-IN", speaker=j["voice"], model=j["model"], speech_sample_rate=24000, output_audio_codec="mp3", **s
    ):
        first = first or time.perf_counter()
        out += b
    return bytes(out), first - t0, time.perf_counter() - t0, f"₹{len(text) * SARVAM_RATE[j['model']] / 1000:.3f}"


async def eleven(http, j, text):
    t0, first, out = time.perf_counter(), None, bytearray()
    body = {"text": text, "model_id": j["model"], "voice_settings": j["settings"]}
    if j["model"].startswith("eleven_v3"):  # v3 takes only stability (0, 0.5 or 1)
        body["voice_settings"] = {"stability": min((0.0, 0.5, 1.0), key=lambda x: abs(x - j["settings"]["stability"]))}
    async with http.stream(
        "POST",
        f"https://api.elevenlabs.io/v1/text-to-speech/{EL_VOICES[j['voice']]}/stream",
        params={"output_format": "mp3_44100_128"},
        json=body,
    ) as r:
        if r.status_code != 200:
            raise RuntimeError(f"{r.status_code} {(await r.aread())[:200]!r}")
        async for b in r.aiter_bytes():
            first = first or time.perf_counter()
            out += b
    return bytes(out), first - t0, time.perf_counter() - t0, f"{len(text) * EL_MULT[j['model']]:.0f} EL credits"


async def gemini(j, text):
    who = j["settings"]["style"]
    req = {
        "contents": [{"parts": [{"text": text, "speechMetadata": {"style": GEM_STYLE.format(who=who)}}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": j["voice"]}}},
        },
    }
    t0 = time.perf_counter()
    p = await asyncio.create_subprocess_exec(
        "treg",
        "call",
        "google-ai.voice-gen.gemini-3-8-flash-tts",
        "--method",
        "POST",
        "--query",
        "model=gemini-3.8-flash-tts",
        "--data",
        json.dumps(req, ensure_ascii=False),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await p.communicate()
    total = time.perf_counter() - t0
    data = json.loads(out)["candidates"][0]["content"]["parts"][0]["inlineData"]["data"]
    import base64
    import subprocess

    mp3 = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", "-", "-b:a", "96k", "-f", "mp3", "-"], input=base64.b64decode(data), capture_output=True, check=True
    ).stdout
    cost = next((ln.split("charged ")[1].split()[0] for ln in err.decode().splitlines() if "charged" in ln), "?")
    return mp3, total, total, f"{cost} via treg (no streaming through the CLI: ttfb = total)"


async def run(jobs: list[dict]):
    entries = load()
    todo = []
    for j in jobs:
        j["id"] = f"{j['provider']}/{slug(j)}/{j['sentence_id']}"
        if j["id"] not in entries and j["id"] not in {t["id"] for t in todo}:
            todo.append(j)
    print(f"{len(todo)} to make ({len(jobs) - len(todo)} already in the manifest)", flush=True)
    from sarvamai import AsyncSarvamAI

    sv = AsyncSarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"])
    el = httpx.AsyncClient(timeout=60, headers={"xi-api-key": os.environ.get("ELEVENLABS_API_KEY", "")})
    gates = {"sarvam": asyncio.Semaphore(3), "elevenlabs": asyncio.Semaphore(2), "gemini": asyncio.Semaphore(3)}  # EL free: 2
    pace = {"sarvam": 60 / 50}  # stay under Sarvam's 60 requests/min
    last = {"sarvam": 0.0}
    done, made = 0, {}

    async def one(j):
        nonlocal done
        text = text_for(j)
        async with gates[j["provider"]]:
            if j["provider"] in pace:
                wait = last[j["provider"]] + pace[j["provider"]] - time.monotonic()
                last[j["provider"]] = time.monotonic() + max(0, wait)
                await asyncio.sleep(max(0, wait))
            try:
                audio, ttfb, total, cost = await {
                    "sarvam": lambda: sarvam(sv, j, text),
                    "elevenlabs": lambda: eleven(el, j, text),
                    "gemini": lambda: gemini(j, text),
                }[j["provider"]]()
            except Exception as e:
                print(f"FAIL {j['id']}: {str(e)[:160]}", flush=True)
                return
        rel = Path(j["id"] + ".mp3")
        (LAB / rel).parent.mkdir(parents=True, exist_ok=True)
        (LAB / rel).write_bytes(audio)
        entries[j["id"]] = {
            **{k: j[k] for k in ("id", "provider", "model", "voice", "settings", "sentence_id")},
            "persona": persona(j["voice"]),
            "text": text,
            "file": str(rel),
            "ttfb_ms": round(ttfb * 1000),
            "total_ms": round(total * 1000),
            "chars": len(text),
            "cost_note": cost,
        }
        done += 1
        made[j["id"]] = entries[j["id"]]
        if done % 6 == 0:
            save(made)
            print(f"  {done}/{len(todo)}", flush=True)

    await asyncio.gather(*(one(j) for j in todo))
    save(made)
    print(f"done: {done}/{len(todo)}; manifest has {len(load())}", flush=True)


async def el_indian(dry: bool = False):
    """One command once Sid's upgraded ElevenLabs key is in .env: tune the Indian library son voices (Amit Gupta,
    Raju) on the greeting, judge the variants side by side, render the 5 demo lines with each winner, mark them in
    the manifest (shortlist 'elevenlabs-indian') and print the env to switch. Spends nothing until a paid key exists."""
    import random
    import statistics

    from .eleven import api_keys
    from .lab_score import compare_group

    paid = None
    async with httpx.AsyncClient(timeout=20) as h:
        for i, k in enumerate(api_keys()):
            r = await h.get("https://api.elevenlabs.io/v1/user/subscription", headers={"xi-api-key": k})
            tier = r.json().get("tier") if r.status_code == 200 else f"HTTP {r.status_code}"
            print(f"ElevenLabs key #{i + 1}: tier {tier}")
            if r.status_code == 200 and tier != "free" and not paid:
                paid = k
    voices = ("amit_gupta", "raju")
    variants = [
        ("eleven_flash_v2_5", {"speed": 0.9}),
        ("eleven_multilingual_v2", {"speed": 0.9}),
        ("eleven_flash_v2_5", {"speed": 0.9, "stability": 0.85, "similarity_boost": 0.9}),
        ("eleven_turbo_v2_5", {"speed": 0.9}),
    ]
    tune = [job("elevenlabs", m, v, "d1", **{**EL_BASE, **st}) for v in voices for m, st in variants]
    chars = sum(len(DEMO["d1"]) * EL_MULT[j["model"]] for j in tune) + 2 * sum(len(t) for t in DEMO.values())
    print(f"plan: {len(tune)} tuning renders + {2 * len(DEMO)} demo lines, about {chars:.0f} ElevenLabs credits")
    if dry or not paid:
        print("dry run: nothing spent" if dry else "no paid key yet (free tier gets 402 on library voices): nothing spent")
        return
    os.environ["ELEVENLABS_API_KEY"] = paid  # run() reads this
    # a library voice's first use adds it to the account; parallel first uses of one voice get 409 already_running
    await run([next(j for j in tune if j["voice"] == v) for v in voices])
    await run(tune)
    import openai

    client, rng, entries, winners = openai.AsyncOpenAI(), random.Random(3), load(), {}
    for v in voices:
        group = [entries[j["id"]] for j in tune if j["voice"] == v and j["id"] in entries]
        tally: dict[str, list] = {}
        for _ in range(3):
            rng.shuffle(group)
            for k, r in (await compare_group(client, group, "son")).items():
                tally.setdefault(k, []).append(r["fit"])
        best = max(tally, key=lambda k: statistics.mean(f for f in tally[k] if f is not None))
        winners[v] = next(e for e in group if e["id"].rsplit("/", 1)[0] == best)
        print(f"{v}: " + ", ".join(f"{k.split('/')[1]} {statistics.mean(f for f in fs if f is not None):.2f}" for k, fs in tally.items()))
    demo = [job("elevenlabs", w["model"], v, sid, **w["settings"]) for v, w in winners.items() for sid in DEMO]
    await run(demo)
    entries = load()
    save(
        {
            j["id"]: {**entries[j["id"]], "shortlist": "elevenlabs-indian", "pick": f"el-indian-{j['voice']}"}
            for j in demo
            if j["id"] in entries
        }
    )
    for v, w in winners.items():
        st = w["settings"]
        print(
            f"\n{v}: TTS_PROVIDER=elevenlabs ELEVENLABS_VOICE_ID={v} ELEVENLABS_MODEL={w['model']} "
            f"ELEVENLABS_STABILITY={st['stability']} ELEVENLABS_SIMILARITY={st['similarity_boost']} ELEVENLABS_SPEED={st.get('speed', 1.0)}"
        )


def _load_env():
    """So `uv run python -m voice.lab ...` works without --env-file: read the repo .env (never printed)."""
    env = Path(__file__).resolve().parents[2] / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            k, sep, v = line.partition("=")
            if sep and k.strip() and not k.lstrip().startswith("#"):
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


if __name__ == "__main__":
    LAB.mkdir(parents=True, exist_ok=True)
    _load_env()
    if sys.argv[1:2] == ["el-indian"]:
        asyncio.run(el_indian(dry="--dry-run" in sys.argv))
    else:
        jobs = [j for b in sys.argv[1:] for j in BATCHES[b]()]
        asyncio.run(run(jobs))
