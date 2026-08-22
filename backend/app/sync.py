from collections.abc import Iterator
from uuid import UUID

import psycopg
from google.auth.exceptions import RefreshError
from psycopg.types.json import Json

from app.config import settings
from app.extraction import BookingExtraction, extract_bookings
from app.geocoding import geocode
from app.gmail import build_gmail_service, fetch_message, list_recent_message_ids

SYNC_WINDOW_DAYS = 30

# Deliberately blunt, deliberately free: "booking"/"reservation" in the
# handful of languages most likely to show up in this inbox. Anything
# matching none of these skips the LLM call entirely and is marked
# no_booking - a real cost/recall tradeoff, not a nuanced judgment call.
# Expand this list if a real booking type turns out not to say any of
# these words in its subject/body.
BOOKING_KEYWORDS = (
    "booking",
    "reservation",
    "confirmation",  # English
    "réservation",
    "confirmée",
    "confirmé",  # French
    "reserva",
    "confirmación",
    "confirmado",  # Spanish
    "buchung",
    "bestätigung",  # German
    "prenotazione",
    "conferma",  # Italian
    "confirmação",  # Portuguese (reserva already covered above)
    "boeking",
    "bevestiging",  # Dutch
)


def _mentions_booking(subject: str, body_text: str) -> bool:
    haystack = f"{subject}\n{body_text}".lower()
    return any(keyword in haystack for keyword in BOOKING_KEYWORDS)


def get_users_with_gmail_token() -> list[tuple[UUID, str]]:
    with psycopg.connect(settings.database_url) as conn:
        rows = conn.execute(
            "SELECT user_id, refresh_token FROM oauth_tokens WHERE provider = 'gmail'"
        )
        return [(row[0], row[1]) for row in rows]


def get_refresh_token(user_id: UUID) -> str | None:
    with psycopg.connect(settings.database_url) as conn:
        row = conn.execute(
            "SELECT refresh_token FROM oauth_tokens WHERE user_id = %s AND provider = 'gmail'",
            (user_id,),
        ).fetchone()
        return row[0] if row else None


def get_processed_message_ids(user_id: UUID) -> set[str]:
    # Messages that errored are deliberately excluded, so a transient failure
    # (rate limit, network blip, bug) gets retried on the next sync instead
    # of permanently blacklisting that email.
    with psycopg.connect(settings.database_url) as conn:
        rows = conn.execute(
            "SELECT message_id FROM processed_messages WHERE user_id = %s AND outcome != 'error'",
            (user_id,),
        )
        return {row[0] for row in rows}


def get_known_categories(user_id: UUID) -> set[str]:
    with psycopg.connect(settings.database_url) as conn:
        rows = conn.execute("SELECT DISTINCT category FROM bookings WHERE user_id = %s", (user_id,))
        return {row[0] for row in rows}


def mark_sync_error(user_id: UUID, message: str) -> None:
    with psycopg.connect(settings.database_url) as conn:
        conn.execute(
            """
            UPDATE oauth_tokens SET last_sync_error = %s, last_sync_error_at = now()
            WHERE user_id = %s AND provider = 'gmail'
            """,
            (message, user_id),
        )
        conn.commit()


def clear_sync_error(user_id: UUID) -> None:
    with psycopg.connect(settings.database_url) as conn:
        conn.execute(
            """
            UPDATE oauth_tokens SET last_sync_error = NULL, last_sync_error_at = NULL
            WHERE user_id = %s AND provider = 'gmail'
            """,
            (user_id,),
        )
        conn.commit()


def get_sync_error(user_id: UUID) -> str | None:
    with psycopg.connect(settings.database_url) as conn:
        row = conn.execute(
            "SELECT last_sync_error FROM oauth_tokens WHERE user_id = %s AND provider = 'gmail'",
            (user_id,),
        ).fetchone()
        return row[0] if row else None


def mark_processed(user_id: UUID, message_id: str, outcome: str) -> None:
    # DO UPDATE (not DO NOTHING): a retried error needs to overwrite the
    # stale "error" row with whatever the retry actually resulted in.
    with psycopg.connect(settings.database_url) as conn:
        conn.execute(
            """
            INSERT INTO processed_messages (user_id, message_id, outcome)
            VALUES (%s, %s, %s)
            ON CONFLICT (user_id, message_id)
            DO UPDATE SET outcome = EXCLUDED.outcome, processed_at = now()
            """,
            (user_id, message_id, outcome),
        )
        conn.commit()


def upsert_booking(
    user_id: UUID, source_email_id: str, source_thread_id: str, booking: BookingExtraction
) -> None:
    # Geocode before opening the DB connection - it's a network call, no
    # need to hold a connection open for it. A failed/unresolved lookup
    # still lets the booking save with lat/lng left null (see geocode()).
    coordinates = geocode(booking.location_name)
    lat, lng = coordinates if coordinates else (None, None)

    destination_lat, destination_lng = None, None
    if booking.destination_name:
        # Bias toward the origin - see geocode()'s docstring for why this
        # matters (same-named places in different countries).
        destination_coordinates = geocode(booking.destination_name, near=coordinates)
        if destination_coordinates:
            destination_lat, destination_lng = destination_coordinates

    # Same confirmation_code for this user = same underlying booking, even
    # if a different email (confirmation vs. reminder vs. receipt) produced
    # it - update the existing row rather than creating a duplicate. Bookings
    # with no confirmation_code (e.g. webinars) always insert as new, since
    # the partial unique index doesn't cover NULLs.
    with psycopg.connect(settings.database_url) as conn:
        conn.execute(
            """
            INSERT INTO bookings (
                user_id, category, title, start_at, end_at, location_name,
                lat, lng, destination_name, destination_lat, destination_lng,
                confirmation_code, source_email_id, source_thread_id, raw_payload
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (user_id, confirmation_code) WHERE confirmation_code IS NOT NULL
            DO UPDATE SET
                category = EXCLUDED.category,
                title = EXCLUDED.title,
                start_at = EXCLUDED.start_at,
                end_at = EXCLUDED.end_at,
                location_name = EXCLUDED.location_name,
                lat = EXCLUDED.lat,
                lng = EXCLUDED.lng,
                destination_name = EXCLUDED.destination_name,
                destination_lat = EXCLUDED.destination_lat,
                destination_lng = EXCLUDED.destination_lng,
                source_email_id = EXCLUDED.source_email_id,
                source_thread_id = EXCLUDED.source_thread_id,
                raw_payload = EXCLUDED.raw_payload,
                updated_at = now()
            """,
            (
                user_id,
                booking.category,
                booking.title,
                booking.start_at,
                booking.end_at,
                booking.location_name,
                lat,
                lng,
                booking.destination_name,
                destination_lat,
                destination_lng,
                booking.confirmation_code,
                source_email_id,
                source_thread_id,
                Json(booking.details),
            ),
        )
        conn.commit()


def sync_user_events(user_id: UUID, refresh_token: str) -> Iterator[dict]:
    """Runs a sync, yielding progress events as it goes - lets the manual
    /sync/run endpoint stream real-time status to the browser instead of the
    caller only finding out what happened (or that Gmail auth is broken)
    after the fact. See sync_user() for the non-streaming form."""
    try:
        service = build_gmail_service(refresh_token)
        already_processed = get_processed_message_ids(user_id)
        known_categories = get_known_categories(user_id)
        message_ids = list_recent_message_ids(service, days=SYNC_WINDOW_DAYS)
    except RefreshError:
        # Testing-mode Google OAuth consent screens (see CLAUDE.md) issue
        # refresh tokens that expire after 7 days regardless of use - this is
        # the expected way that shows up, not a bug. Recorded on oauth_tokens
        # so it surfaces as a banner next page load even if nobody's watching
        # this sync attempt (e.g. the scheduled job).
        detail = "Gmail access has expired. Sign out and sign back in to reconnect."
        mark_sync_error(user_id, detail)
        yield {"event": "error", "detail": detail}
        return

    # Reaching here proves the token currently works - clear any stale error
    # from a previous failed attempt.
    clear_sync_error(user_id)

    to_process = [m for m in message_ids if m not in already_processed]
    total = len(to_process)
    yield {"event": "start", "total": total}

    bookings_found = 0
    errors = 0
    skipped_no_keyword = 0
    skipped_bulk_mail = 0

    for checked, message_id in enumerate(to_process, start=1):
        try:
            thread_id, subject, body_text, received_at, is_bulk_mail = fetch_message(
                service, message_id
            )

            # Precedence: bulk marks mass-distributed mail (newsletters,
            # announcement lists), not a 1:1 transactional send. Tried feeding
            # this to the model as a judgment signal first - it kept
            # extracting a "conference" booking out of a product newsletter
            # that merely mentioned a real dated event ("join us", no
            # evidence the recipient registered). Across every real booking
            # in this inbox, none carry this header, so it's a hard skip
            # rather than one more thing to hope the model weighs correctly.
            if is_bulk_mail:
                mark_processed(user_id, message_id, "no_booking")
                skipped_bulk_mail += 1
                yield {"event": "progress", "checked": checked, "total": total}
                continue

            if not _mentions_booking(subject, body_text):
                mark_processed(user_id, message_id, "no_booking")
                skipped_no_keyword += 1
                yield {"event": "progress", "checked": checked, "total": total}
                continue

            extraction = extract_bookings(subject, body_text, known_categories, received_at)
        except Exception:  # noqa: BLE001 - one bad email must not abort the whole sync
            mark_processed(user_id, message_id, "error")
            errors += 1
            yield {"event": "progress", "checked": checked, "total": total}
            continue

        if not extraction.bookings:
            mark_processed(user_id, message_id, "no_booking")
        else:
            for booking in extraction.bookings:
                upsert_booking(user_id, message_id, thread_id, booking)
                known_categories.add(booking.category)
                bookings_found += 1
                yield {"event": "booking_found", "title": booking.title}
            mark_processed(user_id, message_id, "booking_found")

        yield {"event": "progress", "checked": checked, "total": total}

    yield {
        "event": "done",
        "summary": {
            "messages_checked": total,
            "skipped_no_keyword": skipped_no_keyword,
            "skipped_bulk_mail": skipped_bulk_mail,
            "bookings_found": bookings_found,
            "errors": errors,
        },
    }


def sync_user(user_id: UUID, refresh_token: str) -> dict:
    """Non-streaming form used by the scheduled job - drains sync_user_events
    and returns its final summary. Still raises on an auth failure, same as
    before, so a broken refresh token shows up in server logs."""
    summary: dict = {}
    for event in sync_user_events(user_id, refresh_token):
        if event["event"] == "error":
            raise RuntimeError(event["detail"])
        if event["event"] == "done":
            summary = event["summary"]
    return summary


def sync_all_users() -> None:
    for user_id, refresh_token in get_users_with_gmail_token():
        try:
            sync_user(user_id, refresh_token)
        except Exception:  # noqa: BLE001, S112 - one user's broken token must not block the rest of the fleet
            continue
