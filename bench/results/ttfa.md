# Time to first audio (ttfa), full real stack

Measured 2026-11-21 ~5 PM IST on the dev laptop, backend commit 2eb6a12 + the context warm-up fix (this commit).
Stack: Sarvam saaras:v4 realtime STT (two sockets, server VAD, `STT_SILENCE_MS=1000`), context engine (local, e5-small),
brain on OpenAI (gpt-5.4-mini fast, gpt-5.5 speculative), Sarvam bulbul:v4-flash TTS, backend `/v1/session`.

**ttfa** = her last voiced mic frame (peak >= 800) to the first byte of Maga's reply audio, logged server-side by
`api/session.py`. **ack** = the cached "हाँ माँ" the backend plays if the brain has produced no text 800 ms after the
final. **first audio** = whichever she hears first. All numbers in ms.

## Headline

| | before (2092342) | now |
|---|---:|---:|
| first turn after server start | 4,391 | **1,672 / 1,718 / 1,855** (3 fresh starts; first audio 1,672-1,731) |
| first turn after 100 s with no session open | n/a | **1,579** |
| warm turn, p50 / p95 (n=15) | 1,919 (n=1) | **1,711 / 1,882** (first audio 1,701 / 1,808) |

## Method

Three clips synthesized with Sarvam TTS (16 kHz mono, 0.5 s silence each side), streamed in real time (20 ms frames)
by `server/api/probe.py`, which then sends `end_of_speech` and answers any device tool at once:
"रवि को फ़ोन लगाओ" (ravi), "भजन लगा दो" (bhajan), "रात को कौन सी दवाई लेनी है?" (medicine).
One fresh server on a private port; a new WebSocket per turn (like tap-to-talk), 3 s between turns:
cold ravi, then 5 rounds of ravi/bhajan/medicine, then 100 s idle, then medicine.

    cd server && LATENCY_LOG=/tmp/lat.jsonl uv run uvicorn api.app:app --port 8711 --env-file ../.env &
    uv run python -m api.probe ws://localhost:8711 ravi.pcm     # x17 per the protocol above
    uv run python -m api.ttfa_table /tmp/lat.jsonl

## Per turn (run of 17)

This run predates the context warm-up fix, so its cold row still pays the 632 ms graph load; the headline cold
numbers are from 3 fresh starts after the fix.

| turn | endpoint | stt_final | context | llm first token | brain first text/tool | tts first byte | ack | ttfa (reply) | first audio |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| cold: first turn after startup (ravi) | 584 | 1103 | 632 | 626 | 762 | 0 | 1966 | 2564 | 1966 |
| warm ravi | 578 | 846 | 1 | 597 | 706 | 0 | - | 1616 | 1616 |
| warm bhajan | 630 | 878 | 13 | 798 | 798 | - | 1701 | - | 1701 |
| warm medicine | 527 | 778 | 4 | 640 | 710 | 0 | - | 1576 | 1576 |
| warm ravi | 639 | 884 | 1 | 748 | 912 | 0 | 1746 | 1861 | 1746 |
| warm bhajan | 626 | 881 | 2 | 747 | 747 | - | - | - | - |
| warm medicine | 518 | 823 | 5 | 625 | 674 | 0 | - | 1588 | 1588 |
| warm ravi | 588 | 879 | 1 | 655 | 774 | 0 | - | 1717 | 1717 |
| warm bhajan | 627 | 879 | 1 | 705 | 705 | - | - | - | - |
| warm medicine | 518 | 778 | 1 | 705 | 778 | 0 | - | 1640 | 1640 |
| warm ravi | 584 | 873 | 8 | 651 | 763 | 0 | - | 1711 | 1711 |
| warm bhajan | 615 | 868 | 7 | 853 | 853 | - | 1690 | - | 1690 |
| warm medicine | 734 | 1020 | 1 | 708 | 799 | 0 | 1901 | 1903 | 1901 |
| warm ravi | 595 | 846 | 1 | 669 | 818 | 0 | 1708 | 1738 | 1708 |
| warm bhajan | 634 | 888 | 4 | 702 | 852 | 0 | 1710 | 1769 | 1710 |
| warm medicine | 521 | 1170 | 4 | 837 | 964 | 0 | - | 972 | 972 |
| cold: after 100 s idle, no session open (medicine) | 518 | 768 | 2 | 656 | 727 | 0 | - | 1579 | 1579 |

| warm, n=15 (ms) | p50 | p95 | n |
|---|---:|---:|---:|
| endpoint | 595 | 667 | 15 |
| stt_final | 878 | 1065 | 15 |
| context | 2 | 9 | 15 |
| llm first token | 705 | 842 | 15 |
| brain first text/tool | 778 | 928 | 15 |
| tts first byte | 0 | 0 | 11 |
| ack | 1709 | 1862 | 6 |
| ttfa (reply) | 1711 | 1882 | 11 |
| first audio (ack or reply) | 1701 | 1808 | 13 |
| ravi: ttfa | 1717 | 1836 | 5 |
| ravi: first audio | 1711 | 1740 | 5 |
| bhajan: ttfa | 1769 | 1769 | 1 |
| bhajan: first audio | 1701 | 1710 | 3 |
| medicine: ttfa | 1588 | 1850 | 5 |
| medicine: first audio | 1588 | 1849 | 5 |

## Notes

- **The first clause of each reply came from voice's TTS disk cache** (tts first byte 0 ms): replies repeat
  ("रवि को फ़ोन लगा रहा हूँ, अम्मा।"), which is also what happens in the demo. For new phrasing add the uncached
  first byte: 243 / 249 / 342 ms measured in our first run (voice measured 215-325 ms), so ~1.95-2.0 s p50.
- **Endpointing is now the biggest stage:** stt_final p50 878 ms after her last voiced frame. The probe sends
  `end_of_speech` only after the clip's 0.5 s trailing silence (Sarvam's VAD fires at ~600 ms anyway). A button
  release right as she stops lands the final 381-431 ms after her last word (voice's measurement), which would put
  ttfa at ~1.25 s.
- **Brain** (first text or tool) p50 778 ms; gpt-5.4-mini first token p50 705 ms. Context p50 2 ms.
- **Tool-only turns:** "भजन लगा दो" is sometimes answered with just `play_youtube` and no words (2 of 5 warm bhajan
  turns had no audio at all because the tool came before the 800 ms ack timer; YouTube starting is the answer).
- **Cold start, what fixed it:** a throwaway brain turn at startup (OpenAI TLS + prompt cache for the persona prefix,
  both models), Sarvam TLS + cached acks, and a context query that links a person (the engine's graph channel loads
  lazily: the first such query took 632-841 ms in the turn, now paid at startup). The same warm-up re-runs when a
  session connects after >60 s without one, and every 60 s while sessions are open.
- The first run of this protocol (port 8700) was discarded: the emulator app connected to the same server mid-run.
