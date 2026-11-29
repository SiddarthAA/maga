"""Ingest an expert card's sources into the context engine (tenant `expert-<name>`, user `kb`, kind `doc`).

Sources: wikipedia (page titles, via the API), web (URLs, main text), youtube (video ids, transcripts).
Each chunk is written with src `doc:<url>#c<i>` and text `[<title>] <section>: <body>`, so a retrieved item
carries its own citation. The chunk list is also saved to bench/experts/<name>/corpus.jsonl (gitignored;
the eval generator reads it). user_files are not ingested here: they are personal and read at ask time.
"""

from __future__ import annotations

import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser

import httpx

from .runtime import KB_USER, load_card, out_dir

UA = {"User-Agent": "maga-experts/0.1 (hackathon research bot)"}
CHUNK = 900  # chars, ~225 tokens
SKIP = re.compile(
    r"references|external links|see also|further reading|notes|bibliography|sources|history|"
    r"etymology|society and culture|chemistry|synthesis|research|veterinary|names|cost|economics|"
    r"legal status|brand names|manufacturing|marketing|footnotes|citations",
    re.I,
)


_WIKI = threading.Lock()  # the API answers 429 to parallel bursts, so pages go one at a time


def wikipedia(title: str, tries: int = 4) -> tuple[str, str, str]:
    for i in range(tries):
        with _WIKI:
            r = httpx.get(
                "https://en.wikipedia.org/w/api.php",
                headers=UA,
                timeout=30,
                params=dict(action="query", prop="extracts", explaintext=1, redirects=1, titles=title, format="json"),
            )
            if r.status_code == 200:
                break
            time.sleep(float(r.headers.get("retry-after") or 2 * (i + 1)))
    r.raise_for_status()
    page = next(iter(r.json()["query"]["pages"].values()))
    t = page["title"]
    return f"https://en.wikipedia.org/wiki/{t.replace(' ', '_')}", f"{t} (Wikipedia)", page.get("extract", "")


class _Text(HTMLParser):
    """Visible text of <main> (or the whole page), one block per line; headings become '== h =='."""

    BLOCK = {"p", "li", "div", "section", "br", "tr", "dd", "dt", "h1", "h2", "h3", "h4", "h5", "h6"}
    DROP = {"script", "style", "nav", "header", "footer", "noscript", "svg", "form", "button", "aside"}

    def __init__(self):
        super().__init__()
        self.out, self.main, self.drop, self.title, self._t, self.head = [], [], 0, "", False, False

    def handle_starttag(self, tag, attrs):
        self.drop += tag in self.DROP
        self._t = tag == "title"
        if tag == "main":
            self.main.append(len(self.out))
        if tag in self.BLOCK:
            self.out.append("\n")
        if re.fullmatch(r"h[1-4]", tag):
            self.head = True
            self.out.append("== ")

    def handle_endtag(self, tag):
        self.drop -= tag in self.DROP and self.drop > 0
        if re.fullmatch(r"h[1-4]", tag) and self.head:
            self.head = False
            self.out.append(" ==\n")
        if tag == "main" and self.main:
            self.main.append(len(self.out))

    def handle_data(self, data):
        if self._t and not self.drop:  # an <svg><title> inside the logo isn't the page title
            self.title += data
        elif not self.drop:
            self.out.append(data)

    def text(self) -> str:
        out = self.out[self.main[0] : self.main[1]] if len(self.main) >= 2 else self.out
        return re.sub(r"[ \t\r\f\v]+", " ", "".join(out))


def web(url: str) -> tuple[str, str, str]:
    r = httpx.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30, follow_redirects=True)
    r.raise_for_status()
    p = _Text()
    p.feed(r.text)
    return url, " ".join(p.title.split()).split(" | ")[0], p.text()


def youtube(vid: str) -> tuple[str, str, str]:
    from youtube_transcript_api import YouTubeTranscriptApi

    url = f"https://www.youtube.com/watch?v={vid}"
    try:
        title = httpx.get("https://www.youtube.com/oembed", params={"url": url, "format": "json"}, timeout=15).json()["title"]
    except Exception:
        title = vid
    t = YouTubeTranscriptApi().fetch(vid, languages=["en", "en-IN", "hi"])
    return url, f"{title} (YouTube)", " ".join(s.text.replace("\n", " ") for s in t)


def chunk(url: str, title: str, text: str) -> list[dict]:
    """Paragraphs packed into ~CHUNK chars under their section heading; boilerplate sections skipped."""
    out, head, buf = [], "", ""

    def flush():
        nonlocal buf
        if len(buf.strip()) > 80:
            out.append(
                {"id": f"{url}#c{len(out)}", "url": url, "title": title, "text": f"[{title}] {head + ': ' if head else ''}{buf.strip()}"}
            )
        buf = ""

    for para in re.split(r"\n+", text):
        para = para.strip()
        if m := re.fullmatch(r"=+\s*(.*?)\s*=+", para):
            flush()
            head = m.group(1)
            continue
        if not para or SKIP.search(head):
            continue
        # long paragraphs (transcripts) split at sentence ends
        for piece in re.findall(rf".{{1,{CHUNK}}}(?:[.!?](?=\s)|\s|$)", para) if len(para) > CHUNK else [para]:
            if len(buf) + len(piece) > CHUNK:
                flush()
            buf += " " + piece
    flush()
    return out


LABEL = {"wikipedia": "Wikipedia", "web": "web page", "youtube": "YouTube"}


def fetch_all(card: dict, cap: int | None = None, on_source=None) -> list[dict]:
    """All sources in parallel. cap = max passages per source (the first ones: a page's lead and main sections).
    on_source(kind, title, n_chunks, error) after each source."""
    src = card.get("sources") or {}
    jobs = (
        [(wikipedia, t) for t in src.get("wikipedia") or []]
        + [(web, u) for u in src.get("web") or []]
        + [(youtube, v) for v in src.get("youtube") or []]
    )

    def run(job):
        fn, arg = job
        try:
            url, title, text = fn(arg)
            chunks = chunk(url, title, text)[:cap]
            print(f"  {fn.__name__:9} {len(chunks):3} chunks  {title}", file=sys.stderr)
            if on_source:
                on_source(fn.__name__, title, len(chunks), None)
            return chunks
        except Exception as e:  # one blocked source (YouTube rate limit, a 403) shouldn't sink the build
            print(f"  {fn.__name__:9} SKIP {arg}: {type(e).__name__} {str(e)[:120]}", file=sys.stderr)
            if on_source:
                on_source(fn.__name__, str(arg), 0, f"{type(e).__name__}: {str(e)[:80]}")
            return []

    with ThreadPoolExecutor(8) as ex:
        return [c for cs in ex.map(run, jobs) for c in cs]


def ingest(card_ref: str | dict, engine=None, cap: int | None = None, on_source=None) -> list[dict]:
    card = card_ref if isinstance(card_ref, dict) else load_card(card_ref)
    tenant = f"expert-{card['name']}"
    print(f"building {tenant} from {card['_path']}", file=sys.stderr)
    chunks = fetch_all(card, cap, on_source)
    if not chunks:
        raise RuntimeError("none of the sources could be read")
    out = out_dir(card)
    out.mkdir(parents=True, exist_ok=True)
    (out / "corpus.jsonl").write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in chunks))

    from context import make_engine

    engine = engine or make_engine()
    # fresh namespace each build. ponytail: a running backend keeps the old file open; restart it after a rebuild
    with engine.lock:
        old = engine.cache.pop((tenant, KB_USER), None)
    if old:
        old.db.close()
    for f in (engine.root / tenant).glob(f"{KB_USER}.db*"):
        f.unlink()
    for c in chunks:
        engine.write_sync(tenant, KB_USER, c["text"], "doc", {"id": c["id"]})  # src = doc:<url>#c<i>
    print(f"wrote {len(chunks)} chunks to {engine.root / tenant / (KB_USER + '.db')}", file=sys.stderr)
    return chunks
