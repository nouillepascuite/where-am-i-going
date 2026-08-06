from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel


class User(BaseModel):
    id: UUID
    google_sub: str
    email: str
    created_at: datetime


class Booking(BaseModel):
    id: UUID
    category: str
    title: str
    start_at: datetime
    end_at: datetime | None
    location_name: str | None
    lat: float | None
    lng: float | None
    destination_name: str | None
    destination_lat: float | None
    destination_lng: float | None
    confirmation_code: str | None
    source_email_id: str


# Column list + row mapping kept together so every query that reads bookings
# stays in sync with the Booking model's field order.
BOOKING_COLUMNS = """
    id, category, title, start_at, end_at, location_name,
    lat, lng, destination_name, destination_lat, destination_lng,
    confirmation_code, source_email_id
"""


def booking_from_row(row: Sequence[Any]) -> Booking:
    return Booking(
        id=row[0],
        category=row[1],
        title=row[2],
        start_at=row[3],
        end_at=row[4],
        location_name=row[5],
        lat=row[6],
        lng=row[7],
        destination_name=row[8],
        destination_lat=row[9],
        destination_lng=row[10],
        confirmation_code=row[11],
        source_email_id=row[12],
    )
