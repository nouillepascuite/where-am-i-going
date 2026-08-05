from fastapi import FastAPI

from app.routes import auth, health, home

app = FastAPI(title="Where am I going?")

app.include_router(health.router)
app.include_router(home.router)
app.include_router(auth.router)
