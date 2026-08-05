from datetime import datetime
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
    confirmation_code: str | None
