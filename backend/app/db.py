import psycopg

from app.config import settings


def check_connection() -> bool:
    with psycopg.connect(settings.database_url) as conn:
        conn.execute("SELECT 1")
    return True
