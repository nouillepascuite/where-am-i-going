from fastapi import FastAPI

from app.routes import health, home

app = FastAPI(title="Where am I going?")

app.include_router(health.router)
app.include_router(home.router)
