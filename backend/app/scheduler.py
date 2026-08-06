from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.sync import sync_all_users

scheduler = AsyncIOScheduler()


def start() -> None:
    # TEMPORARY: no next_run_time, so the first sync waits a full 12h
    # instead of firing immediately on startup - deliberately skips
    # triggering a sync on this deploy. Revert to next_run_time=now (see
    # git history) next time an immediate startup sync is wanted again.
    scheduler.add_job(sync_all_users, "interval", hours=12)
    scheduler.start()


def stop() -> None:
    scheduler.shutdown(wait=False)
