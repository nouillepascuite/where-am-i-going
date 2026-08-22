import json

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.auth import SESSION_COOKIE_NAME, get_user_by_session
from app.sync import get_refresh_token, sync_user_events

router = APIRouter(prefix="/sync")


@router.post("/run")
def run_sync(request: Request):
    user = get_user_by_session(request.cookies.get(SESSION_COOKIE_NAME))
    if user is None:
        raise HTTPException(401, "Not signed in")

    refresh_token = get_refresh_token(user.id)
    if refresh_token is None:
        raise HTTPException(400, "No Gmail connection for this user")

    def stream():
        for event in sync_user_events(user.id, refresh_token):
            yield json.dumps(event) + "\n"

    # Newline-delimited JSON, not a single response body - the frontend reads
    # this incrementally to show live progress instead of waiting for the
    # whole sync (which can take a while) with no feedback.
    return StreamingResponse(stream(), media_type="application/x-ndjson")
