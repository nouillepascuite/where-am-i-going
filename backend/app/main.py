from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import scheduler
from app.routes import auth, bookings_api, health, home, sync


@asynccontextmanager
async def lifespan(app: FastAPI):
    scheduler.start()
    yield
    scheduler.stop()


app = FastAPI(title="Where am I going?", lifespan=lifespan)

app.mount("/static", StaticFiles(directory="app/static"), name="static")

app.include_router(health.router)
app.include_router(home.router)
app.include_router(auth.router)
app.include_router(sync.router)
app.include_router(bookings_api.router)
