from uuid import UUID

import psycopg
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


def sync_user(user_id: UUID, refresh_token: str) -> dict:
    service = build_gmail_service(refresh_token)
    already_processed = get_processed_message_ids(user_id)
    known_categories = get_known_categories(user_id)

    message_ids = list_recent_message_ids(service, days=SYNC_WINDOW_DAYS)
    to_process = [m for m in message_ids if m not in already_processed]

    bookings_found = 0
    errors = 0
    skipped_no_keyword = 0

    for message_id in to_process:
        try:
            thread_id, subject, body_text, received_at = fetch_message(service, message_id)

            if not _mentions_booking(subject, body_text):
                mark_processed(user_id, message_id, "no_booking")
                skipped_no_keyword += 1
                continue

            extraction = extract_bookings(subject, body_text, known_categories, received_at)
        except Exception:  # noqa: BLE001 - one bad email must not abort the whole sync
            mark_processed(user_id, message_id, "error")
            errors += 1
            continue

        if not extraction.bookings:
            mark_processed(user_id, message_id, "no_booking")
            continue

        for booking in extraction.bookings:
            upsert_booking(user_id, message_id, thread_id, booking)
            known_categories.add(booking.category)
            bookings_found += 1
        mark_processed(user_id, message_id, "booking_found")

    return {
        "messages_checked": len(to_process),
        "skipped_no_keyword": skipped_no_keyword,
        "bookings_found": bookings_found,
        "errors": errors,
    }


def sync_all_users() -> None:
    for user_id, refresh_token in get_users_with_gmail_token():
        sync_user(user_id, refresh_token)
