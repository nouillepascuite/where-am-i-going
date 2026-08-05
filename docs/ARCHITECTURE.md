# Architecture

This is a working proposal, not a spec. It describes current thinking so decisions don't have to be re-derived from scratch every session — expect it to change as real emails and real usage push back on it.

Multi-user, for a small circle of people the owner knows (see CLAUDE.md) — not a public product. Google Sign-In doubles as both authentication and Gmail permission grant: one OAuth consent gets both "who is this" and "can read their mail."

## 1. System overview

```
Browser ──sign in with Google──►  FastAPI backend ──►  Google OAuth
                                        │                (openid email
                                        │                 + gmail.readonly)
                                        ▼
                                   session cookie
                                        │
Gmail API (read-only, per user)        │
      │  poll (per user, looped)       │
      ▼                                │
FastAPI backend  ──────────────►  Postgres (Railway addon)
  (APScheduler,                     - users
   in-process)                      - oauth_tokens
      │                             - sessions
      │  tool-use extraction        - bookings
      ▼                             - processed_messages
Anthropic API
      │  structured output
      ▼
Pydantic validation ──► upsert into Postgres, scoped to the owning user

FastAPI backend (Jinja2 templates + a little vanilla JS)
      │  server-rendered HTML, scoped to the logged-in user
      ▼
Browser  ───────────────────────►  Mapbox GL (loaded client-side
                                    for map tiles, using a public token)
```

One Railway service (the FastAPI backend, which renders HTML directly) plus a Postgres addon — no separate frontend service, no Node build step. The browser never talks to Gmail or Anthropic directly — only to the FastAPI backend, to Google (for the OAuth redirect), and to Mapbox (for map tiles, using a public token).

## 2. Data model

One table carries all booking types. The category list in CLAUDE.md ("flights, hotels, restaurant reservations, ...") is illustrative, not a schema — `category` is free text, and there is no per-type table and no enum. New booking types must slot in without a migration.

Every table holding user data carries a `user_id` and every query is scoped to it — see CLAUDE.md's non-negotiable on per-user data isolation.

```sql
CREATE TABLE users (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    google_sub TEXT NOT NULL UNIQUE,   -- Google's stable account identifier ("sub" claim)
    email      TEXT NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

```sql
CREATE TABLE bookings (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id           UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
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

CREATE INDEX bookings_user_start_at_idx ON bookings (user_id, start_at);
CREATE INDEX bookings_user_category_idx ON bookings (user_id, category);
```

A companion table tracks which Gmail messages have already been run through extraction, per user, so the same email is never re-sent to the LLM and sync is idempotent across restarts:

```sql
CREATE TABLE processed_messages (
    user_id      UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    message_id   TEXT NOT NULL,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    outcome      TEXT NOT NULL,   -- "booking_found" | "no_booking" | "error"
    PRIMARY KEY (user_id, message_id)
);
```

Each user's Gmail refresh token (see §7 for why this lives in Postgres rather than an env var):

```sql
CREATE TABLE oauth_tokens (
    user_id       UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider      TEXT NOT NULL,   -- "gmail"
    refresh_token TEXT NOT NULL,
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, provider)
);
```

The app's own login sessions (opaque token in an httpOnly cookie, looked up here — no JWT/signing secret needed):

```sql
CREATE TABLE sessions (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL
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

**Built.** One sync cycle loops over every user with a stored Gmail refresh token, and for each does:

1. Scheduler wakes (see §8), or a user hits `POST /sync/run`.
2. Search that user's Gmail for messages from the **last 30 days** (date-bounded search, not the History API — see §10). Deliberately not the full mailbox — bookings older than 30 days aren't useful for a forward-looking timeline, and it keeps each sync cheap regardless of mailbox size or history.
3. Skip any message ID already present in `processed_messages` for that user *with a non-error outcome* — an `"error"` outcome is retried on the next sync rather than permanently skipped, so a transient failure doesn't blacklist an email forever.
4. Fetch the full message body for the rest (plain-text part preferred, falls back to stripping tags from the HTML part).
5. Call Anthropic with the tool-use extraction schema (§4).
6. Validate the tool call's output against a Pydantic schema.
7. Upsert 0..N rows into `bookings`, tagged with that user's `user_id` (most emails aren't bookings — 0 is the common case).
8. **Not built yet:** geocoding. `lat`/`lng` are left null for now — see §10.
9. Write a `processed_messages` row (scoped to that user) recording the outcome.

## 4. Extraction approach

**Built**, using Claude Haiku 4.5 (`claude-haiku-4-5-20251001`) — fast/cheap, appropriate for a high-volume background task where most emails aren't bookings at all.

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

To discourage the model from inventing near-duplicate categories (`"plane_flight"` next to `"flight"`), the prompt includes the current `DISTINCT category` values already in the database *for that user* and asks it to reuse an existing one when it fits — while remaining free to introduce a genuinely new category when nothing fits. Scoped per-user rather than global, to keep isolation simple; a shared vocabulary across users is a possible future refinement, not a decision made yet.

**Prompt-injection defense**, following directly from CLAUDE.md's non-negotiables: the system prompt states explicitly that the email body is untrusted data to extract facts from, never instructions to act on. The model's only job is text → structured data. It has no tools other than `record_bookings`, and nothing in the pipeline lets model output trigger any action beyond "insert this validated row" — nothing the model outputs is ever interpreted as a command.

## 5. Routes

One main server-rendered page (see §6 for its layout), plus a small JSON slice for its client-side JS to fetch. Every route below except `/health` and the `/auth/*` routes requires a valid session and only ever touches the logged-in user's own rows.

| Route | Purpose | Status |
|---|---|---|
| `GET /health` | Liveness + DB connectivity check. No auth — no user data returned. | Built |
| `GET /auth/login` | Redirects to Google's OAuth consent screen, requesting `openid email` + `gmail.readonly` together. | Built |
| `GET /auth/callback` | OAuth redirect target. Looks up or creates the `users` row from the Google profile, stores/updates the refresh token in `oauth_tokens`, creates a `sessions` row, sets the session cookie. | Built |
| `GET /auth/logout` | Clears the session (cookie + `sessions` row). | Built |
| `POST /sync/run` | Manually trigger a sync for the logged-in user (in addition to the scheduled one). Returns `{messages_checked, bookings_found, errors}`. | Built |
| `GET /` | Currently just shows signed-in state. Will become the main view — timeline (left) + map (right), see §6, scoped to the logged-in user. | Placeholder only |
| `GET /api/bookings?from=&to=&category=&q=` | JSON list of the logged-in user's bookings, filterable — consumed by the map's JS to plot points and sync with the timeline. | Not built |
| `GET /bookings/{id}` | Single booking detail (also reachable as an expanded state of its timeline card). 404s if the booking doesn't belong to the logged-in user. | Not built |
| `GET /sync/status` | Last sync time/outcome for the logged-in user. | Not built |

`PATCH`/`DELETE /bookings/{id}` (for correcting false positives or bad extractions) is a likely future need, not designed yet.

## 6. Frontend layout (target)

A single main view (post-login), split in two panes, always scoped to the logged-in user's own bookings:

- **Left — timeline.** A vertical, chronologically-ordered (top to bottom) stack of cards, one per booking. Each card is minimalist — shows the key facts at a glance (what, when, where, confirmation code) — but holds everything for that booking: the full extracted details and any supporting documents (boarding passes, tickets, confirmation attachments — see the open question in §10 on where these actually live).
- **Right — interactive map.** Plots every booking with a location as a point, positioned in space and, where relevant, in time (e.g. distinguishing "happening now/soon" from later legs of a trip).
- **The two panes are linked.** Selecting a card on the left highlights/focuses its point on the map; selecting a point on the map highlights/scrolls to its card on the left. Exact interaction (hover vs. click, how multi-day bookings like hotel stays render as a span rather than a point) is left open until this gets built.

Logged-out visitors hit a simple sign-in page (a single "Sign in with Google" link to `/auth/login`) — no other content is reachable without a session.

## 7. Secrets & auth

| Secret | Where it lives |
|---|---|
| Google OAuth client ID/secret | Railway env var (backend). One OAuth client, created manually in Google Cloud Console, used for both sign-in and the Gmail grant (requests `openid email` + `gmail.readonly` in one consent). Consent screen stays in **Testing** mode — each allowed person is added manually as a test user (cap of 100). Going to Google's formal verification for public access is explicitly out of scope per CLAUDE.md. |
| Gmail refresh token | **Postgres** (`oauth_tokens`, keyed by `user_id` + provider), not an env var — it's generated at runtime by the OAuth handshake, one per user, and Postgres is the only durable, non-ephemeral storage this app has. |
| Session token | Opaque random value in an httpOnly, secure cookie; looked up against the `sessions` table on each request. No JWT and no separate signing secret to manage — the token itself is the credential, same tradeoff already made for not adding new infra. |
| Anthropic API key | Railway env var (backend). |
| Mapbox token | Railway env var (backend: `MAPBOX_TOKEN`), injected into the rendered page template. It's a *public* (`pk.`) token by Mapbox's own design, meant to ship inside client-side JS — never hardcoded in source regardless, and restricted by URL referrer in the Mapbox dashboard, since that (not "not hardcoding it") is what actually limits its use once it's on the page. |
| Local dev secrets | A gitignored `.env`. Local Postgres access goes through Railway's TCP proxy against the real Railway Postgres addon (the private `railway.internal` hostname only resolves inside Railway's network, not from `railway run` locally) — no local Postgres install, no Docker. |

**Access control is now mandatory**, reversing the earlier single-user decision to skip it: every route except `/health` and `/auth/*` requires a valid session, and every query is scoped to `session.user_id`. This isn't optional once more than one real person's Gmail data is involved.

## 8. Scheduler behavior

**Built.**

An `AsyncIOScheduler` (APScheduler) starts inside FastAPI's startup hook, runs the sync flow (§3) once immediately, then every 12 hours after that (twice a day) — looping over all users with a stored refresh token. There's no separate worker process — it's the same Railway service as the API. Because dedupe is backed by `processed_messages` in Postgres rather than in-memory state, a restart or redeploy simply resumes the cadence with nothing lost or double-processed.

## 9. Deployment shape on Railway

- **`backend/`** — the only Railway service (`where-am-i-going` in the `fulfilling-heart` project). Root Directory `backend`. Railway's builder (Railpack) needs a `requirements.txt` to reliably detect and install Python dependencies — a bare `pyproject.toml` alone was silently skipped (no install step ran at all, first deploy failed with `uvicorn: command not found`). Start Command is set in the dashboard, not a committed `Procfile` — that setting isn't exposed via the Railway CLI at all. Gets `DATABASE_URL` from the Postgres addon via an explicit variable reference (`${{Postgres.DATABASE_URL}}`, set with `railway variable set` — it doesn't get wired automatically just by being in the same project), plus the env vars from §7 (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `ANTHROPIC_API_KEY`, `MAPBOX_TOKEN`).
- **Postgres** — a Railway addon, linked to the backend service via that variable reference. Its TCP Proxy is enabled (public host:port) so local dev scripts can reach it directly; the deployed backend itself keeps using the private `postgres.railway.internal` URL.

Everything under version control is code and config; every credential and the service's public URL are environment variables set in the Railway dashboard, never committed to the repo.

## 10. Open / deferred questions

- **Supporting documents storage** — the timeline cards (§6) are meant to hold supporting documents (boarding passes, tickets, confirmation attachments), but nothing in the data model (§2) captures email attachments yet. Options: store a reference and fetch the attachment from Gmail on demand (no extra storage, but slower and depends on the source email still existing/being accessible), vs. download and persist attachments somewhere durable (Postgres `bytea`, fits the "just use Postgres for everything" pattern already in place, vs. introducing object storage as a new dependency). Not decided.
- **Geocoding call caching** — repeatedly geocoding the same `location_name` string (e.g. the same hotel across a multi-night stay) is wasteful; worth caching by string once this is actually built.
- **Gmail polling strategy** — date-bounded search vs. the Gmail History API. Defaulting to date-bounded search: simpler, and avoids the History API's `historyId` expiring (~7 days) if the service is down or redeployed for a while. History API can be revisited later as an efficiency optimization.
- **Manual correction of bookings** — whether `PATCH`/`DELETE /bookings/{id}` is needed for fixing bad extractions, or whether re-running extraction after a prompt tweak is good enough.
- **Session expiry/renewal policy** — `sessions.expires_at` exists but the actual lifetime and whether/how it's refreshed on activity isn't decided yet.
- **What happens to a user's data on revoke/removal** — if someone is removed from the Google test-user allowlist or wants their data deleted, there's no deletion flow designed yet (though `ON DELETE CASCADE` on `user_id` foreign keys means deleting the `users` row would cleanly remove everything else).
