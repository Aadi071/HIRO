"""Built-in daily learning scheduler (runs inside the worker loop).

A cron-like trigger: once per day, at or after LEARN_AT_HOUR:LEARN_AT_MINUTE
(local time), exactly ONE worker wins a short Redis lock and enqueues a curiosity
cycle per user. A last-fired-date key in Redis ensures it runs once per calendar
day, and the lock ensures a single worker fires it even when many are running.

Every worker calls maybe_run_learning() on each poll; it's cheap (one Redis read).
Requires a worker to be up at the scheduled time. If the worker starts later that
day and hasn't fired yet, it catches up (runs when it can) — like doing your
reading when you finally wake up. For machine-level scheduling that runs even when
the worker is down, cron `python -m scripts.learn` instead.
"""
from datetime import datetime

from sqlalchemy import select

from . import bus, config
from .db.base import get_session
from .db.models import User

LAST_DAY_KEY = "hiro:sched:learn:last_day"
LOCK_KEY = "hiro:sched:learn:lock"


def _all_user_ids() -> list[str]:
    with get_session() as s:
        return [str(uid) for uid in s.scalars(select(User.id))]


def maybe_run_learning(r, user_ids_fn=_all_user_ids, now: datetime | None = None) -> int:
    """If today's scheduled time has passed and we haven't run today, enqueue cycles."""
    if not config.LEARN_AUTO:
        return 0
    now = now or datetime.now()
    today = now.strftime("%Y-%m-%d")

    if r.get(LAST_DAY_KEY) == today:
        return 0  # already learned today

    scheduled = now.replace(
        hour=config.LEARN_AT_HOUR, minute=config.LEARN_AT_MINUTE, second=0, microsecond=0
    )
    if now < scheduled:
        return 0  # not time yet today

    # Past the trigger and not yet run today — one worker claims it.
    if not r.set(LOCK_KEY, "1", nx=True, ex=300):
        return 0
    r.set(LAST_DAY_KEY, today)

    ids = user_ids_fn()
    for uid in ids:
        bus.enqueue_curiosity(r, {"user_id": uid, "n": config.LEARN_TOPICS_PER_CYCLE})
    if ids:
        print(f"  [scheduler] {today}: enqueued daily learning for {len(ids)} user(s)")
    return len(ids)
