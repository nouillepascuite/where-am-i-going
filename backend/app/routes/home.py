from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.auth import SESSION_COOKIE_NAME, get_user_by_session

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


@router.get("/", response_class=HTMLResponse)
def index(request: Request):
    user = get_user_by_session(request.cookies.get(SESSION_COOKIE_NAME))
    return templates.TemplateResponse(request, "index.html", {"user": user})
