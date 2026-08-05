# Where am I going?

Personal tool that reads my Gmail, extracts anything I've booked from confirmation emails, and serves it as a timeline and map.

See [CLAUDE.md](CLAUDE.md) for project rules and constraints, and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the current (proposal-stage) architecture.

One FastAPI service, server-rendered — no separate frontend build.

## Local dev

Requires Python 3.11+. This machine's default `python3` is older than 3.11 — use `python3.11` explicitly when creating the virtualenv.

Local Postgres access goes through the Railway CLI against the real Railway Postgres addon (no local Postgres install, no Docker):

```
railway login
railway link   # link to this project
```

```
cd backend
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e .
cp .env.example .env   # fill in DATABASE_URL, or use `railway run` instead
railway run uvicorn app.main:app --reload
```

Visit http://localhost:8000.
