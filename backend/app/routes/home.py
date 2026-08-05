from uuid import UUID

import psycopg
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.auth import SESSION_COOKIE_NAME, get_user_by_session
from app.config import settings
from app.models import Booking

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


def get_bookings(user_id: UUID) -> list[Booking]:
    with psycopg.connect(settings.database_url) as conn:
        rows = conn.execute(
            """
            SELECT id, category, title, start_at, end_at, location_name, confirmation_code
            FROM bookings
            WHERE user_id = %s
            ORDER BY start_at
            """,
            (user_id,),
        )
        return [
            Booking(
                id=row[0],
                category=row[1],
                title=row[2],
                start_at=row[3],
                end_at=row[4],
                location_name=row[5],
                confirmation_code=row[6],
            )
            for row in rows
        ]


@router.get("/", response_class=HTMLResponse)
def index(request: Request):
    user = get_user_by_session(request.cookies.get(SESSION_COOKIE_NAME))
    bookings = get_bookings(user.id) if user else []
    return templates.TemplateResponse(request, "index.html", {"user": user, "bookings": bookings})
