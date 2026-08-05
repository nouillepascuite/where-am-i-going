from datetime import UTC, datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.sync import sync_all_users

scheduler = AsyncIOScheduler()


def start() -> None:
    # next_run_time=now makes the first sync run immediately at startup;
    # the interval trigger then runs it every 12 hours after that.
    scheduler.add_job(sync_all_users, "interval", hours=12, next_run_time=datetime.now(UTC))
    scheduler.start()


def stop() -> None:
    scheduler.shutdown(wait=False)
