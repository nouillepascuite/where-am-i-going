from datetime import UTC, datetime, timedelta
from uuid import UUID

import psycopg
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
from google_auth_oauthlib.flow import Flow

from app.config import settings
from app.models import User

SESSION_COOKIE_NAME = "session_id"
SESSION_LIFETIME = timedelta(days=30)

SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/gmail.readonly",
]


def build_flow(code_verifier: str | None = None) -> Flow:
    return Flow.from_client_config(
        {
            "web": {
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
            }
        },
        scopes=SCOPES,
        redirect_uri=f"{settings.app_base_url}/auth/callback",
        code_verifier=code_verifier,
    )


def verify_id_token(raw_id_token: str) -> dict:
    return google_id_token.verify_oauth2_token(
        raw_id_token, google_requests.Request(), settings.google_client_id
    )


def upsert_user(google_sub: str, email: str) -> UUID:
    with psycopg.connect(settings.database_url) as conn:
        row = conn.execute(
            """
            INSERT INTO users (google_sub, email)
            VALUES (%s, %s)
            ON CONFLICT (google_sub) DO UPDATE SET email = EXCLUDED.email
            RETURNING id
            """,
            (google_sub, email),
        ).fetchone()
        conn.commit()
        return row[0]


def store_refresh_token(user_id: UUID, refresh_token: str) -> None:
    # A fresh token is presumed valid until a sync proves otherwise, so any
    # previously recorded sync error is cleared here too.
    with psycopg.connect(settings.database_url) as conn:
        conn.execute(
            """
            INSERT INTO oauth_tokens (user_id, provider, refresh_token)
            VALUES (%s, 'gmail', %s)
            ON CONFLICT (user_id, provider)
            DO UPDATE SET
                refresh_token = EXCLUDED.refresh_token,
                updated_at = now(),
                last_sync_error = NULL,
                last_sync_error_at = NULL
            """,
            (user_id, refresh_token),
        )
        conn.commit()


def create_session(user_id: UUID) -> UUID:
    expires_at = datetime.now(UTC) + SESSION_LIFETIME
    with psycopg.connect(settings.database_url) as conn:
        row = conn.execute(
            "INSERT INTO sessions (user_id, expires_at) VALUES (%s, %s) RETURNING id",
            (user_id, expires_at),
        ).fetchone()
        conn.commit()
        return row[0]


def get_user_by_session(session_id: str | None) -> User | None:
    if not session_id:
        return None
    try:
        UUID(session_id)
    except ValueError:
        return None

    with psycopg.connect(settings.database_url) as conn:
        row = conn.execute(
            """
            SELECT users.id, users.google_sub, users.email, users.created_at
            FROM sessions
            JOIN users ON users.id = sessions.user_id
            WHERE sessions.id = %s AND sessions.expires_at > now()
            """,
            (session_id,),
        ).fetchone()
        if row is None:
            return None
        return User(id=row[0], google_sub=row[1], email=row[2], created_at=row[3])


def delete_session(session_id: str) -> None:
    try:
        UUID(session_id)
    except ValueError:
        return
    with psycopg.connect(settings.database_url) as conn:
        conn.execute("DELETE FROM sessions WHERE id = %s", (session_id,))
        conn.commit()
