from fastapi import APIRouter, HTTPException, Request

from app.auth import SESSION_COOKIE_NAME, get_user_by_session
from app.sync import get_refresh_token, sync_user

router = APIRouter(prefix="/sync")


@router.post("/run")
def run_sync(request: Request):
    user = get_user_by_session(request.cookies.get(SESSION_COOKIE_NAME))
    if user is None:
        raise HTTPException(401, "Not signed in")

    refresh_token = get_refresh_token(user.id)
    if refresh_token is None:
        raise HTTPException(400, "No Gmail connection for this user")

    return sync_user(user.id, refresh_token)
