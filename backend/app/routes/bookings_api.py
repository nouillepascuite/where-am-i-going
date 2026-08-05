from datetime import datetime
from typing import Annotated
from uuid import UUID

import psycopg
from fastapi import APIRouter, HTTPException, Query, Request

from app.auth import SESSION_COOKIE_NAME, get_user_by_session
from app.config import settings
from app.models import BOOKING_COLUMNS, Booking, booking_from_row

router = APIRouter(prefix="/api")


def _query_bookings(
    user_id: UUID,
    start_from: datetime | None,
    start_to: datetime | None,
    category: str | None,
    q: str | None,
) -> list[Booking]:
    clauses = ["user_id = %s"]
    params: list = [user_id]

    if start_from is not None:
        clauses.append("start_at >= %s")
        params.append(start_from)
    if start_to is not None:
        clauses.append("start_at <= %s")
        params.append(start_to)
    if category is not None:
        clauses.append("category = %s")
        params.append(category)
    if q is not None:
        clauses.append("(title ILIKE %s OR location_name ILIKE %s)")
        params.extend([f"%{q}%", f"%{q}%"])

    with psycopg.connect(settings.database_url) as conn:
        rows = conn.execute(
            f"""
            SELECT {BOOKING_COLUMNS}
            FROM bookings
            WHERE {" AND ".join(clauses)}
            ORDER BY start_at
            """,
            params,
        )
        return [booking_from_row(row) for row in rows]


@router.get("/bookings", response_model=list[Booking])
def list_bookings(
    request: Request,
    from_: Annotated[datetime | None, Query(alias="from")] = None,
    to: Annotated[datetime | None, Query()] = None,
    category: Annotated[str | None, Query()] = None,
    q: Annotated[str | None, Query()] = None,
):
    user = get_user_by_session(request.cookies.get(SESSION_COOKIE_NAME))
    if user is None:
        raise HTTPException(401, "Not signed in")

    return _query_bookings(user.id, from_, to, category, q)
