# Setup

Full setup, run and use instructions are in **[AGENTS.md](AGENTS.md)**: prerequisites and versions, every env var and key (with [.env.example](.env.example) and a no-key mock mode), the exact install / seed / start commands with ports (backend http://127.0.0.1:8700, web app http://127.0.0.1:3100), test users, end-to-end journeys from each touch point, and what is simulated or unfinished.

Quick start (no keys, mock mode):

```bash
cp .env.example .env
cd server && uv sync && uv run uvicorn api.app:app --host 127.0.0.1 --port 8700 --env-file ../.env   # terminal 1
cd web && bun install && bun run build && MAGA_WEB_OPEN=1 bun run start -H 127.0.0.1 -p 3100         # terminal 2
cd server && uv run python ../tools/talk.py                                                         # terminal 3: talk as Amma
```

Demo video: [VIDEO.md](VIDEO.md). Slides: [submission/maga-slides.pdf](submission/maga-slides.pdf).
