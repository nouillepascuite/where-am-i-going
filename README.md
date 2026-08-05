# Where am I going?

A tool that reads Gmail, extracts anything a user has booked from confirmation emails, and serves it as a timeline and map. Multi-user for a small circle of people (see [CLAUDE.md](CLAUDE.md)) — Google Sign-In doubles as both login and the Gmail permission grant.

See [CLAUDE.md](CLAUDE.md) for project rules and constraints, and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the current (proposal-stage) architecture.

One FastAPI service, server-rendered — no separate frontend build.

## Local dev

Requires Python 3.11+. This machine's default `python3` is older than 3.11 — use `python3.11` explicitly when creating the virtualenv.

Local Postgres access uses the Railway Postgres addon's **public** connection string — the private `postgres.railway.internal` hostname only resolves from inside Railway's network, `railway run` does not tunnel into it:

```
railway login
railway link   # link to this project
railway variables --service Postgres --kv   # copy DATABASE_PUBLIC_URL from here
```

```
cd backend
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e .
cp .env.example .env   # paste DATABASE_PUBLIC_URL in as DATABASE_URL
python migrate.py      # applies backend/migrations/*.sql
uvicorn app.main:app --reload
```

Visit http://localhost:8000.
