import secrets

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from app.auth import (
    SESSION_COOKIE_NAME,
    build_flow,
    create_session,
    delete_session,
    store_refresh_token,
    upsert_user,
    verify_id_token,
)

router = APIRouter(prefix="/auth")

STATE_COOKIE_NAME = "oauth_state"


@router.get("/login")
def login(request: Request):
    flow = build_flow()
    state = secrets.token_urlsafe(32)
    auth_url, _ = flow.authorization_url(
        access_type="offline",
        prompt="consent",
        include_granted_scopes="true",
        state=state,
    )
    response = RedirectResponse(auth_url)
    response.set_cookie(
        STATE_COOKIE_NAME,
        state,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        max_age=600,
    )
    return response


@router.get("/callback")
def callback(request: Request, code: str, state: str):
    expected_state = request.cookies.get(STATE_COOKIE_NAME)
    if not expected_state or expected_state != state:
        raise HTTPException(400, "Invalid OAuth state")

    flow = build_flow()
    flow.fetch_token(code=code)
    credentials = flow.credentials

    claims = verify_id_token(credentials.id_token)
    user_id = upsert_user(google_sub=claims["sub"], email=claims["email"])

    if credentials.refresh_token:
        store_refresh_token(user_id, credentials.refresh_token)

    session_id = create_session(user_id)

    response = RedirectResponse("/")
    response.delete_cookie(STATE_COOKIE_NAME)
    response.set_cookie(
        SESSION_COOKIE_NAME,
        str(session_id),
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        max_age=60 * 60 * 24 * 30,
    )
    return response


@router.get("/logout")
def logout(request: Request):
    session_id = request.cookies.get(SESSION_COOKIE_NAME)
    if session_id:
        delete_session(session_id)
    response = RedirectResponse("/")
    response.delete_cookie(SESSION_COOKIE_NAME)
    return response
