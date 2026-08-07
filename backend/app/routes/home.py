from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import psycopg
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.auth import SESSION_COOKIE_NAME, get_user_by_session
from app.booking_display import color_for, icon_for
from app.config import settings
from app.models import BOOKING_COLUMNS, Booking, booking_from_row

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")
templates.env.globals.update(icon_for=icon_for, color_for=color_for)

# Bookings within this many days of each other chain into the same timeline
# section - there's no stored "trip" concept, this is a display-only heuristic.
TRIP_GAP = timedelta(days=2)


def get_bookings(user_id: UUID) -> list[Booking]:
    with psycopg.connect(settings.database_url) as conn:
        rows = conn.execute(
            f"""
            SELECT {BOOKING_COLUMNS}
            FROM bookings
            WHERE user_id = %s
            ORDER BY start_at
            """,
            (user_id,),
        )
        return [booking_from_row(row) for row in rows]


def get_categories(user_id: UUID) -> list[str]:
    with psycopg.connect(settings.database_url) as conn:
        rows = conn.execute(
            "SELECT DISTINCT category FROM bookings WHERE user_id = %s ORDER BY category",
            (user_id,),
        )
        return [row[0] for row in rows]


def get_last_synced_label(user_id: UUID) -> str:
    with psycopg.connect(settings.database_url) as conn:
        row = conn.execute(
            "SELECT MAX(processed_at) FROM processed_messages WHERE user_id = %s",
            (user_id,),
        ).fetchone()
        last_synced = row[0] if row else None

    if last_synced is None:
        return "Never synced yet"
    return f"Synced {_format_relative(last_synced)}"


def _format_relative(then: datetime) -> str:
    delta = datetime.now(UTC) - then
    minutes = int(delta.total_seconds() // 60)
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return f"{minutes} min ago"
    hours = minutes // 60
    if hours < 24:
        return f"{hours}h ago"
    days = hours // 24
    if days < 7:
        return f"{days}d ago"
    return f"on {then.strftime('%-d %b')}"


@dataclass
class TripSection:
    label: str
    subtitle: str
    tag: str  # "now" | "upcoming" | "past"
    bookings: list[Booking]


def _format_date_range(start: datetime, end: datetime) -> str:
    if start.date() == end.date():
        return start.strftime("%-d %b")
    if (start.year, start.month) == (end.year, end.month):
        return f"{start.day}–{end.strftime('%-d %b')}"
    return f"{start.strftime('%-d %b')} – {end.strftime('%-d %b')}"


def group_into_trips(bookings: list[Booking], now: datetime) -> list[TripSection]:
    # Grouping relies on `bookings` being in ascending start_at order to chain
    # adjacent ones into the same trip - do the chronological pass first,
    # then reorder sections for display (upcoming/now at the top; past
    # trips are reordered but never reshuffled internally).
    groups: list[list[Booking]] = []
    for booking in bookings:
        if groups:
            prev_group = groups[-1]
            prev_end = max(b.end_at or b.start_at for b in prev_group)
            if booking.start_at - prev_end <= TRIP_GAP:
                prev_group.append(booking)
                continue
        groups.append([booking])

    sections = []
    for group in groups:
        start = min(b.start_at for b in group)
        end = max(b.end_at or b.start_at for b in group)

        if end < now:
            tag = "past"
        elif start <= now <= end:
            tag = "now"
        else:
            tag = "upcoming"

        subtitle = next(
            (b.location_name for b in group if b.location_name),
            f"{len(group)} booking{'s' if len(group) != 1 else ''}",
        )

        sections.append(
            TripSection(
                label=_format_date_range(start, end),
                subtitle=subtitle,
                tag=tag,
                bookings=group,
            )
        )

    # Soonest-first for what's ahead, most-recent-first for what's behind -
    # both radiate outward from "now", which sits at the seam between them.
    upcoming = [s for s in sections if s.tag != "past"]
    past = [s for s in sections if s.tag == "past"]
    return upcoming + list(reversed(past))


@router.get("/", response_class=HTMLResponse)
def index(request: Request):
    user = get_user_by_session(request.cookies.get(SESSION_COOKIE_NAME))
    if not user:
        return templates.TemplateResponse(request, "index.html", {"user": None})

    bookings = get_bookings(user.id)
    trips = group_into_trips(bookings, datetime.now(UTC))
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "user": user,
            "trips": trips,
            "bookings_count": len(bookings),
            "categories": get_categories(user.id),
            "last_synced_label": get_last_synced_label(user.id),
            "mapbox_token": settings.mapbox_token,
        },
    )
