from datetime import UTC, datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.sync import sync_all_users

scheduler = AsyncIOScheduler()


def start() -> None:
    scheduler.add_job(sync_all_users, "interval", hours=12, next_run_time=datetime.now(UTC))
    scheduler.start()


def stop() -> None:
    scheduler.shutdown(wait=False)
