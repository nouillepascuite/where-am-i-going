from fastapi import APIRouter

from app.db import check_connection

router = APIRouter()


@router.get("/health")
def health() -> dict:
    db_ok = check_connection()
    return {"status": "ok", "db": db_ok}
