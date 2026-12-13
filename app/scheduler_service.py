"""5-minute proactive scheduler for Bingo AI (Phase 6).

Handles:
- Optional quiet hours (default None per owner decision; IST +05:30).
- Deadline ladder (7d, 3d, 1d, morning of, 1h before) + missed-deadline flagging.
- Custom item pings (`ping_at`).
- 3 daily briefs (09:00, 14:00, 20:00 IST by default).
- 6-hour low-Today check (< 3 primary tasks).
- 3-day cyclic Dump/Research resurfacing.
"""

import asyncio
from datetime import datetime, timedelta
from app.config import get_settings
from app.db import get_connection
from app.lifecycle_service import _log_job
from app.notifier import MessageSender, get_sender
from app.planning_service import IST, get_today_snapshot

DEFAULT_BRIEF_HOURS = (9, 14, 20)

_SCHEDULER_LOOP: asyncio.AbstractEventLoop | None = None
_WAKE_EVENT: asyncio.Event | None = None


def trigger_schedule_refresh() -> None:
    """Wake the in-process scheduler loop safely after any schedule-affecting write."""
    if _SCHEDULER_LOOP is None or _WAKE_EVENT is None or _SCHEDULER_LOOP.is_closed():
        return
    try:
        _SCHEDULER_LOOP.call_soon_threadsafe(_WAKE_EVENT.set)
    except RuntimeError:
        pass


def _is_quiet_hours(cur, user_id: str, now_ist: datetime) -> bool:
    """Check configurable quiet_hours setting; defaults to None (always allowed)."""
    cur.execute(
        "SELECT value FROM settings WHERE user_id = %s AND key = 'quiet_hours'",
        (user_id,),
    )
    row = cur.fetchone()
    if not row or not isinstance(row["value"], dict):
        return False
    cfg = row["value"]
    if not cfg.get("enabled"):
        return False
    start_h = int(cfg.get("start_hour", 22))
    end_h = int(cfg.get("end_hour", 8))
    h = now_ist.hour
    if start_h > end_h:
        return h >= start_h or h < end_h
    return start_h <= h < end_h


def _already_sent(cur, dedup_key: str) -> bool:
    cur.execute("SELECT 1 FROM sent_notifications WHERE dedup_key = %s", (dedup_key,))
    return cur.fetchone() is not None


def _record_sent(cur, user_id: str, dedup_key: str, channel: str, text: str) -> None:
    cur.execute(
        """
        INSERT INTO sent_notifications (user_id, dedup_key, channel, message_preview)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (dedup_key) DO NOTHING
        """,
        (user_id, dedup_key, channel, text[:300]),
    )


def _send_once(
    cur,
    sender: MessageSender,
    user_id: str,
    recipient: str,
    dedup_key: str,
    text: str,
) -> bool:
    if _already_sent(cur, dedup_key):
        return False
    if sender.send(recipient, text):
        _record_sent(cur, user_id, dedup_key, sender.channel_name, text)
        return True
    return False


def _deadline_stage(due_ist: datetime, now_ist: datetime) -> str | None:
    """Determine which deadline ladder stage applies right now."""
    delta = due_ist - now_ist
    if delta.total_seconds() <= 0:
        return None
    if delta <= timedelta(hours=1):
        return "1h"
    if due_ist.date() == now_ist.date() and now_ist.hour >= 9:
        return "morning"
    if delta <= timedelta(days=1):
        return "1d"
    if delta <= timedelta(days=3):
        return "3d"
    if delta <= timedelta(days=7):
        return "7d"
    return None


def run_scheduler_tick(
    now_ist: datetime | None = None,
    sender: MessageSender | None = None,
) -> dict:
    """Run one 5-minute scheduler pass."""
    s = get_settings()
    user_id = s.owner_user_id
    recipient = s.telegram_owner_chat_id.strip()
    if not recipient:
        return {"status": "skipped", "reason": "TELEGRAM_OWNER_CHAT_ID not configured."}

    now = (now_ist or datetime.now(IST)).astimezone(IST)
    active_sender = sender or get_sender()
    sent_count = 0

    with get_connection() as conn:
        with conn.cursor() as cur:
            if _is_quiet_hours(cur, user_id, now):
                _log_job(cur, user_id, "scheduler_tick", "skipped", "Quiet hours active.")
                conn.commit()
                return {"status": "skipped", "reason": "quiet_hours", "sent": 0}

            # 1. Deadline ladder + newly missed deadlines
            cur.execute(
                """
                SELECT i.id, i.title, d.due_at, d.status, d.importance
                FROM deadlines d
                JOIN items i ON i.id = d.item_id
                WHERE d.user_id = %s AND d.status = 'open'
                """,
                (user_id,),
            )
            for d in cur.fetchall():
                due_ist = d["due_at"].astimezone(IST)
                if due_ist < now:
                    cur.execute("UPDATE deadlines SET status = 'missed' WHERE item_id = %s", (d["id"],))
                    msg = (
                        f"Missed deadline: {d['title']} (was due {due_ist.strftime('%b %d, %I:%M %p')}).\n"
                        "Reply here or tell Gemini whether to move it, mark it done, or drop it."
                    )
                    if _send_once(cur, active_sender, user_id, recipient, f"missed:{d['id']}", msg):
                        sent_count += 1
                else:
                    stage = _deadline_stage(due_ist, now)
                    if stage:
                        msg = (
                            f"Deadline ({stage} left): {d['title']}\n"
                            f"Due: {due_ist.strftime('%b %d, %I:%M %p IST')}"
                        )
                        if _send_once(
                            cur, active_sender, user_id, recipient, f"deadline:{d['id']}:{stage}", msg
                        ):
                            sent_count += 1

            # 2. Custom pings (`ping_at`) on tasks & deadlines
            cur.execute(
                """
                SELECT i.id, i.title, t.ping_at, 'task' AS src
                FROM tasks t JOIN items i ON i.id = t.item_id
                WHERE t.user_id = %s AND t.status = 'open' AND t.ping_at IS NOT NULL AND t.ping_at <= %s
                UNION ALL
                SELECT i.id, i.title, d.ping_at, 'deadline' AS src
                FROM deadlines d JOIN items i ON i.id = d.item_id
                WHERE d.user_id = %s AND d.status IN ('open', 'missed') AND d.ping_at IS NOT NULL AND d.ping_at <= %s
                """,
                (user_id, now, user_id, now),
            )
            for p in cur.fetchall():
                ping_key = f"ping:{p['id']}:{p['ping_at'].isoformat()}"
                if _send_once(cur, active_sender, user_id, recipient, ping_key, f"Ping: {p['title']}"):
                    sent_count += 1
                    tbl = "tasks" if p["src"] == "task" else "deadlines"
                    cur.execute(f"UPDATE {tbl} SET ping_at = NULL WHERE item_id = %s", (p["id"],))

            # 3. 3x/day Daily Briefs (09:00, 14:00, 20:00 IST)
            today_str = now.strftime("%Y-%m-%d")
            snap = get_today_snapshot(user_id)
            if now.hour in DEFAULT_BRIEF_HOURS and now.minute < 30:
                brief_key = f"brief:{today_str}:{now.hour:02d}"
                if not _already_sent(cur, brief_key):
                    lines = [f"Bingo Brief ({now.strftime('%I:%M %p IST')}):"]
                    if snap["primary_tasks"]:
                        lines.append("Today:")
                        for t in snap["primary_tasks"][:4]:
                            lines.append(f"- {t['title']}")
                    else:
                        lines.append("Today has no primary tasks yet.")
                    if snap["open_deadlines"]:
                        nxt = snap["open_deadlines"][0]
                        lines.append(f"Next deadline: {nxt['title']} ({nxt['due_at']})")
                    if _send_once(cur, active_sender, user_id, recipient, brief_key, "\n".join(lines)):
                        sent_count += 1

            # 4. Every 6 hours: check if Today has < 3 primary tasks
            if snap["low_today"]:
                slot_6h = (now.hour // 6) * 6
                low_key = f"low_today:{today_str}:{slot_6h:02d}"
                msg = (
                    f"Today only has {snap['primary_count']} primary task(s). "
                    "Want to promote a secondary task or add something new? (Reply here anytime to save!)"
                )
                if _send_once(cur, active_sender, user_id, recipient, low_key, msg):
                    sent_count += 1

            # 5. 3-day cyclic Dump/Research resurface (1-2 items)
            cur.execute(
                """
                SELECT id, department, title, summary
                FROM items
                WHERE user_id = %s
                  AND state = 'active'
                  AND department IN ('dump', 'research')
                  AND next_resurface_at IS NOT NULL
                  AND next_resurface_at <= %s
                ORDER BY next_resurface_at ASC
                LIMIT 2
                """,
                (user_id, now),
            )
            for r in cur.fetchall():
                res_key = f"resurface:{r['id']}:{today_str}"
                msg = (
                    f"Resurfaced ({r['department']}): {r['title']}\n"
                    f"{r['summary'][:220]}\n"
                    "(Keep cycling, make dormant in Gemini, or reply with a follow-up!)"
                )
                if _send_once(cur, active_sender, user_id, recipient, res_key, msg):
                    sent_count += 1
                    cur.execute(
                        "UPDATE items SET next_resurface_at = %s WHERE id = %s",
                        (now + timedelta(days=3), r["id"]),
                    )

            _log_job(cur, user_id, "scheduler_tick", "ok", f"Sent {sent_count} notification(s).")
        conn.commit()

    return {"status": "ok", "sent": sent_count, "checked_at": now.isoformat()}


def _next_deadline_wake(due_ist: datetime, now: datetime) -> datetime:
    """Return the next exact timestamp when an open deadline needs a check."""
    if due_ist <= now:
        return now
    milestones = [
        due_ist - timedelta(days=7),
        due_ist - timedelta(days=3),
        due_ist - timedelta(days=1),
        datetime.combine(due_ist.date(), datetime.min.time(), tzinfo=IST).replace(hour=9),
        due_ist - timedelta(hours=1),
        due_ist + timedelta(seconds=5),
    ]
    future = [m for m in milestones if now < m <= due_ist + timedelta(seconds=5)]
    return min(future) if future else (due_ist + timedelta(seconds=5))


def compute_next_wake_at(now_ist: datetime | None = None) -> datetime:
    """Find the earliest future IST timestamp when Telegram/scheduler work is due."""
    now = (now_ist or datetime.now(IST)).astimezone(IST)
    s = get_settings()
    user_id = s.owner_user_id
    candidates: list[datetime] = []

    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    tomorrow_start = today_start + timedelta(days=1)

    with get_connection() as conn:
        with conn.cursor() as cur:
            # 1. Fixed 3x/day briefings (09:00, 14:00, 20:00 IST)
            today_str = now.strftime("%Y-%m-%d")
            for h in DEFAULT_BRIEF_HOURS:
                start_win = today_start.replace(hour=h)
                end_win = start_win + timedelta(minutes=30)
                if now < end_win and not _already_sent(cur, f"brief:{today_str}:{h:02d}"):
                    candidates.append(max(now, start_win))
            candidates.append(tomorrow_start.replace(hour=DEFAULT_BRIEF_HOURS[0]))

            # 2. 6-hour low-Today check (only if primary tasks < 3)
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM tasks WHERE user_id = %s AND status = 'open' AND priority = 'primary'",
                (user_id,),
            )
            if cur.fetchone()["cnt"] < 3:
                slot_6h = (now.hour // 6) * 6
                if not _already_sent(cur, f"low_today:{today_str}:{slot_6h:02d}"):
                    candidates.append(now)
                else:
                    next_6h = slot_6h + 6
                    base_day = tomorrow_start if next_6h >= 24 else today_start
                    candidates.append(base_day.replace(hour=next_6h % 24))

            # 3. Open deadlines (exact milestone transition)
            cur.execute(
                "SELECT due_at FROM deadlines WHERE user_id = %s AND status = 'open'",
                (user_id,),
            )
            for row in cur.fetchall():
                candidates.append(_next_deadline_wake(row["due_at"].astimezone(IST), now))

            # 4. Custom pings on tasks & deadlines
            cur.execute(
                """
                SELECT MIN(ping_at) AS next_ping FROM (
                    SELECT ping_at FROM tasks WHERE user_id = %s AND status = 'open' AND ping_at IS NOT NULL
                    UNION ALL
                    SELECT ping_at FROM deadlines WHERE user_id = %s AND status IN ('open', 'missed') AND ping_at IS NOT NULL
                ) p
                """,
                (user_id, user_id),
            )
            ping_row = cur.fetchone()
            if ping_row and ping_row["next_ping"]:
                candidates.append(max(now, ping_row["next_ping"].astimezone(IST)))

            # 5. 3-day cyclic Dump/Research resurface
            cur.execute(
                """
                SELECT MIN(next_resurface_at) AS next_res
                FROM items
                WHERE user_id = %s
                  AND state = 'active'
                  AND department IN ('dump', 'research')
                  AND next_resurface_at IS NOT NULL
                """,
                (user_id,),
            )
            res_row = cur.fetchone()
            if res_row and res_row["next_res"]:
                candidates.append(max(now, res_row["next_res"].astimezone(IST)))

    return min(candidates)


async def run_background_scheduler() -> None:
    """Sleep silently in RAM until the exact next scheduled event, saving Neon compute."""
    global _SCHEDULER_LOOP, _WAKE_EVENT
    _SCHEDULER_LOOP = asyncio.get_running_loop()
    _WAKE_EVENT = asyncio.Event()

    try:
        while True:
            try:
                s = get_settings()
                if not s.database_url or not s.telegram_owner_chat_id.strip():
                    await asyncio.sleep(3600)
                    continue

                now = datetime.now(IST)
                next_wake = await asyncio.to_thread(compute_next_wake_at, now)
                delay = (next_wake - now).total_seconds()

                if delay <= 2:
                    await asyncio.to_thread(run_scheduler_tick)
                    now = datetime.now(IST)
                    next_wake = await asyncio.to_thread(compute_next_wake_at, now)
                    delay = max(5.0, (next_wake - now).total_seconds())

                timeout = min(delay, 6 * 3600.0)
                _WAKE_EVENT.clear()
                try:
                    await asyncio.wait_for(_WAKE_EVENT.wait(), timeout=timeout)
                except asyncio.TimeoutError:
                    pass
            except asyncio.CancelledError:
                raise
            except Exception:
                await asyncio.sleep(60)
    finally:
        _SCHEDULER_LOOP = None
        _WAKE_EVENT = None
