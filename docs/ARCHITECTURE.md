# Architecture

This is a working proposal, not a spec. It describes current thinking so decisions don't have to be re-derived from scratch every session — expect it to change as real emails and real usage push back on it.

## 1. System overview

```
Gmail API (read-only)
      │  poll
      ▼
FastAPI backend  ──────────────►  Postgres (Railway addon)
  (APScheduler,                     - bookings
   in-process)                      - processed_messages
      │                             - oauth_tokens
      │  tool-use extraction
      ▼
Anthropic API
      │  structured output
      ▼
Pydantic validation ──► upsert into Postgres

FastAPI backend (Jinja2 templates + a little vanilla JS)
      │  server-rendered HTML
      ▼
Browser  ───────────────────────►  Mapbox GL (loaded client-side
                                    for map tiles, using a public token)
```

One Railway service (the FastAPI backend, which renders HTML directly) plus a Postgres addon — no separate frontend service, no Node build step. The browser never talks to Gmail or Anthropic directly — only to the FastAPI backend and to Mapbox (for map tiles, using a public token).

## 2. Data model

One table carries all booking types. The category list in CLAUDE.md ("flights, hotels, restaurant reservations, ...") is illustrative, not a schema — `category` is free text, and there is no per-type table and no enum. New booking types must slot in without a migration.

```sql
CREATE TABLE bookings (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    category          TEXT NOT NULL,        -- free text, e.g. "flight", "hotel" — never an enum
    title             TEXT NOT NULL,        -- short human-readable label
    start_at          TIMESTAMPTZ NOT NULL,
    end_at            TIMESTAMPTZ,           -- null for point-in-time bookings
    location_name     TEXT,
    lat               DOUBLE PRECISION,
    lng               DOUBLE PRECISION,
    confirmation_code TEXT,
    source_email_id   TEXT NOT NULL,
    source_thread_id  TEXT,
    raw_payload       JSONB NOT NULL,        -- full type-specific extraction, see examples below
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX bookings_start_at_idx ON bookings (start_at);
CREATE INDEX bookings_category_idx ON bookings (category);
```

A companion table tracks which Gmail messages have already been run through extraction, so the same email is never re-sent to the LLM and sync is idempotent across restarts:

```sql
CREATE TABLE processed_messages (
    message_id   TEXT PRIMARY KEY,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    outcome      TEXT NOT NULL   -- "booking_found" | "no_booking" | "error"
);
```

And a single-row table persisting the Gmail OAuth refresh token (see §7 for why this lives in Postgres rather than an env var):

```sql
CREATE TABLE oauth_tokens (
    provider      TEXT PRIMARY KEY,   -- "gmail"
    refresh_token TEXT NOT NULL,
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

GIN indexing on `raw_payload` and any PostGIS-style geo querying are explicitly *not now* — add them if/when a real query pattern needs them.

### Example `raw_payload` bodies

These are fake data, illustrating that three very different booking types share one table shape.

**Flight:**
```json
{
  "airline": "Example Air",
  "flight_number": "EX123",
  "departure_airport": "CDG",
  "arrival_airport": "JFK",
  "departure_time": "2026-09-01T10:15:00Z",
  "arrival_time": "2026-09-01T13:05:00Z",
  "seat": "14C",
  "passenger_name": "Example Passenger"
}
```

**Hotel:**
```json
{
  "hotel_name": "Example Hotel Downtown",
  "check_in": "2026-09-01T15:00:00",
  "check_out": "2026-09-04T11:00:00",
  "room_type": "Queen, city view",
  "address": "123 Example St, New York, NY",
  "num_guests": 2
}
```

**Restaurant reservation:**
```json
{
  "restaurant_name": "Example Bistro",
  "reservation_time": "2026-09-02T19:30:00",
  "party_size": 4,
  "notes": "window table requested"
}
```

## 3. Ingestion flow

One "sync" run does the following:

1. Scheduler wakes (see §8).
2. Search Gmail for messages in a bounded recent window (see §10 — date-bounded search, not the History API).
3. Skip any message ID already present in `processed_messages`.
4. Fetch the full message body for the rest.
5. Call Anthropic with the tool-use extraction schema (§4).
6. Validate the tool call's output against a Pydantic schema.
7. Upsert 0..N rows into `bookings` (most emails aren't bookings — 0 is the common case).
8. If `location_name` was extracted but `lat`/`lng` weren't, geocode via the Mapbox Geocoding API and fill them in.
9. Write a `processed_messages` row recording the outcome, so this message is never processed again.

## 4. Extraction approach

The Anthropic call uses a forced tool call — not a "please respond in JSON" prompt — so the output is always structured and never free text to parse:

```
tool: record_bookings
  bookings: [
    {
      category: string,       // free text — "flight", "hotel", or anything new
      title: string,
      start_at: string,       // ISO 8601
      end_at: string | null,
      location_name: string | null,
      confirmation_code: string | null,
      details: object         // whatever fields make sense for this category
    },
    ...                        // empty array is valid and expected most of the time
  ]
```

To discourage the model from inventing near-duplicate categories (`"plane_flight"` next to `"flight"`), the prompt includes the current `DISTINCT category` values already in the database and asks it to reuse an existing one when it fits — while remaining free to introduce a genuinely new category when nothing fits.

**Prompt-injection defense**, following directly from CLAUDE.md's non-negotiables: the system prompt states explicitly that the email body is untrusted data to extract facts from, never instructions to act on. The model's only job is text → structured data. It has no tools other than `record_bookings`, and nothing in the pipeline lets model output trigger any action beyond "insert this validated row" — nothing the model outputs is ever interpreted as a command.

## 5. Routes (target — not built in the scaffolding milestone)

One main server-rendered page (see §6 for its layout), plus a small JSON slice for its client-side JS to fetch:

| Route | Purpose |
|---|---|
| `GET /health` | Liveness + DB connectivity check |
| `GET /` | Main view — timeline (left) + map (right), see §6 |
| `GET /api/bookings?from=&to=&category=&q=` | JSON list of bookings, filterable — consumed by the map's JS to plot points and sync with the timeline |
| `GET /bookings/{id}` | Single booking detail (also reachable as an expanded state of its timeline card) |
| `POST /sync/run` | Manually trigger a sync (in addition to the scheduled one) |
| `GET /sync/status` | Last sync time/outcome |
| `GET /auth/gmail/status` | Whether Gmail OAuth is connected |
| `GET /auth/gmail/start` | Kick off the OAuth grant |
| `GET /auth/gmail/callback` | OAuth redirect target |

`PATCH`/`DELETE /bookings/{id}` (for correcting false positives or bad extractions) is a likely future need, not designed yet.

## 6. Frontend layout (target)

A single main view, split in two panes:

- **Left — timeline.** A vertical, chronologically-ordered (top to bottom) stack of cards, one per booking. Each card is minimalist — shows the key facts at a glance (what, when, where, confirmation code) — but holds everything for that booking: the full extracted details and any supporting documents (boarding passes, tickets, confirmation attachments — see the open question in §10 on where these actually live).
- **Right — interactive map.** Plots every booking with a location as a point, positioned in space and, where relevant, in time (e.g. distinguishing "happening now/soon" from later legs of a trip).
- **The two panes are linked.** Selecting a card on the left highlights/focuses its point on the map; selecting a point on the map highlights/scrolls to its card on the left. Exact interaction (hover vs. click, how multi-day bookings like hotel stays render as a span rather than a point) is left open until this gets built.

## 7. Secrets & auth

| Secret | Where it lives |
|---|---|
| Gmail OAuth client ID/secret | Railway env var (backend). Created manually in Google Cloud Console — outside this app's code. |
| Gmail refresh token | **Postgres** (`oauth_tokens` table), not an env var — it's generated at runtime by the OAuth handshake, not a value anyone types in, and Postgres is the only durable, non-ephemeral storage this app has. |
| Anthropic API key | Railway env var (backend). |
| Mapbox token | Railway env var (backend: `MAPBOX_TOKEN`), injected into the rendered page template. It's a *public* (`pk.`) token by Mapbox's own design, meant to ship inside client-side JS — never hardcoded in source regardless, and restricted by URL referrer in the Mapbox dashboard, since that (not "not hardcoding it") is what actually limits its use once it's on the page. |
| Local dev secrets | A gitignored `.env`. Local Postgres access goes through `railway run` / `railway connect` against the real Railway Postgres addon — no local Postgres install, no Docker. |

The deployed backend has **no access control** right now, by explicit choice — it's a personal tool and the URL isn't advertised. This is worth revisiting given the data involved is real travel details (dates, locations, confirmation codes), but it's not being built in this milestone.

## 8. Scheduler behavior (target — not built in the scaffolding milestone)

An `AsyncIOScheduler` (APScheduler) starts inside FastAPI's startup hook and runs the sync flow (§3) on an interval controlled by a `SYNC_INTERVAL_MINUTES` env var. There's no separate worker process — it's the same Railway service as the API. Because dedupe is backed by `processed_messages` in Postgres rather than in-memory state, a restart or redeploy simply resumes on the next tick with nothing lost.

## 9. Deployment shape on Railway

- **`backend/`** — the only Railway service (`where-am-i-going` in the `fulfilling-heart` project). Root Directory `backend`. Railway's builder (Railpack) needs a `requirements.txt` to reliably detect and install Python dependencies — a bare `pyproject.toml` alone was silently skipped (no install step ran at all, first deploy failed with `uvicorn: command not found`). Start Command is set in the dashboard, not a committed `Procfile` — that setting isn't exposed via the Railway CLI at all. Gets `DATABASE_URL` from the Postgres addon via an explicit variable reference (`${{Postgres.DATABASE_URL}}`, set with `railway variable set` — it doesn't get wired automatically just by being in the same project), plus the env vars from §7 (including `MAPBOX_TOKEN`).
- **Postgres** — a Railway addon, linked to the backend service via that variable reference.

Everything under version control is code and config; every credential and the service's public URL are environment variables set in the Railway dashboard, never committed to the repo.

## 10. Open / deferred questions

- **Supporting documents storage** — the timeline cards (§6) are meant to hold supporting documents (boarding passes, tickets, confirmation attachments), but nothing in the data model (§2) captures email attachments yet. Options: store a reference and fetch the attachment from Gmail on demand (no extra storage, but slower and depends on the source email still existing/being accessible), vs. download and persist attachments somewhere durable (Postgres `bytea`, fits the "just use Postgres for everything" pattern already in place, vs. introducing object storage as a new dependency). Not decided.
- **Geocoding call caching** — repeatedly geocoding the same `location_name` string (e.g. the same hotel across a multi-night stay) is wasteful; worth caching by string once this is actually built.
- **Gmail polling strategy** — date-bounded search vs. the Gmail History API. Defaulting to date-bounded search: simpler, and avoids the History API's `historyId` expiring (~7 days) if the service is down or redeployed for a while. History API can be revisited later as an efficiency optimization.
- **Manual correction of bookings** — whether `PATCH`/`DELETE /bookings/{id}` is needed for fixing bad extractions, or whether re-running extraction after a prompt tweak is good enough.
