from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class User(BaseModel):
    id: UUID
    google_sub: str
    email: str
    created_at: datetime
