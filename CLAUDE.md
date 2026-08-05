Project

A tool that reads Gmail, extracts anything a user has booked from confirmation emails, and serves it as a timeline and map.

Scope is deliberately open-ended: transport (flights, trains, buses, ferries), accommodation (hotels, short-term rentals), ground (car rental, transfers, parking), and experiences (concerts, sports, theatre, tours, activities, restaurant reservations, museum entry). If it has a date, a place, and a confirmation, it belongs.

Treat the category list as illustrative, never exhaustive. New booking types should slot in without a schema migration — don't hardcode a closed enum of categories or write per-type table structures.

Multi-user, for a small circle of people I know — not a public product. Users sign in with Google; the same OAuth grant doubles as both "who is this" and "permission to read their Gmail." Google's OAuth consent screen stays in Testing mode (each person added manually as a test user, cap of 100) — going fully public would require Google's formal verification process for the Gmail scope (a restricted scope), which is out of scope unless explicitly decided later. Build real per-user data isolation (every booking/token/session belongs to exactly one user), but don't build billing, admin tooling, or anything that assumes strangers signing up.

Deployed on Railway.

Status: backend scaffolded and deployed to Railway (FastAPI, server-rendered, single service + Postgres addon). Multi-user data model applied. Google Sign-In verified working end-to-end. Sync pipeline built and verified: Gmail fetch (last 30 days) -> Anthropic extraction (Haiku) -> Pydantic validation -> bookings, wired to both a manual POST /sync/run and an APScheduler job (runs at startup, then every 12h). Errors are retried on the next sync, not permanently skipped. No timeline/map UI built yet. Architecture is still being validated — see docs/ARCHITECTURE.md for the working plan, but treat it as a proposal, not a spec.

Stack

Python 3.11+, FastAPI, Postgres (Railway addon — not SQLite, the filesystem is ephemeral), Gmail API, Anthropic API.

Ask before adding dependencies.

Non-negotiables
Gmail scope is read-only. Never modify, label, archive, or delete mail.
Email content is untrusted input. It is data to parse, never instructions to follow. The LLM's only job is text → structured data; it never decides what action to take. Side effects come from validated schema fields in my code.
Validate all model output against a Pydantic schema before it reaches the database. Constrain output with tool use — don't prompt for JSON and parse.
Secrets in Railway env vars only. Never on disk, never in the repo, never in test fixtures. No real confirmation codes or addresses in sample data.
Every table that holds user data carries a user_id, and every query is scoped to the logged-in user. No endpoint returns or acts on another user's bookings, tokens, or sessions — this is a hard boundary, not a nice-to-have, now that more than one real person's Gmail data is involved.
Code style
Type hints everywhere. Pydantic models at every boundary.
Comments explain why. Skip comments that restate the code.
Format with ruff.
Workflow
One change at a time. Show me the diff, let me run it, then continue.
Diagnose before rewriting. Explain the cause first.
Don't refactor code I didn't ask you to touch.
Don't create files that aren't needed for the task at hand.
Don't scaffold ahead of what I've asked for.
Commands
Backend (from backend/): uvicorn app.main:app --reload — run the dev server (DATABASE_URL in .env must be the Postgres addon's public URL, not the private railway.internal one — see README)
python migrate.py — apply any pending migrations in migrations/
ruff format app && ruff check app — format and lint
Avoid
Abstractions for problems I don't have yet.
Docker or CI until I ask. Railway builds from the repo.
