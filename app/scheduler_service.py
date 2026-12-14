"""Event-driven proactive scheduler for Bingo AI.

Tier A (Exact-minute instant Telegram alerts):
- Scheduled messages (`scheduled_messages` table — one-time or repeating; never becomes a missed deadline)
- Custom item pings (`ping_at`)
- Urgent deadlines ONLY: `1h` before `due_at` and `missed` right after `due_at`
All item-specific messages include Done / Move / Snooze 1h / Delete inline buttons.

Tier B (Clean scheduled digests):
- Repeating daily briefings via `settings.brief_times` (default 09:00, 14:00, 20:30 IST; Today + deadlines <= 48h + missed)
- Every 6 hours (00:00, 06:00, 12:00, 18:00 IST): if Today < 2 primary tasks, list 3-5 secondary options
- Every 3 days (10:00 IST): Full Overview (active Goals + all Deadlines) and 1 combined Dump/Research digest (past 10 days)
"""

import asyncio
from datetime import datetime, timedelta
from app.config import get_settings
from app.db import get_connection
from app.lifecycle_service import _log_job
from app.notifier import MessageSender, get_sender, item_action_keyboard
from app.planning_service import (
    IST,
    LOW_TODAY_MIN_TASKS,
    get_full_overview,
    get_today_snapshot,
    get_top_secondary_tasks,
)

DEFAULT_DAILY_BRIEF_TIMES = ((9, 0), (14, 0), (20, 30))
PERIODIC_DIGEST_HOUR = 10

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


def _get_brief_times(cur, user_id: str) -> list[tuple[int, int]]:
    """Read repeating daily briefing times from `settings` (fallback to 09:00, 14:00, 20:30 IST)."""
    cur.execute(
        "SELECT value FROM settings WHERE user_id = %s AND key = 'brief_times'",
        (user_id,),
    )
    row = cur.fetchone()
    if row and isinstance(row["value"], list):
        parsed: list[tuple[int, int]] = []
        for entry in row["value"]:
            if isinstance(entry, (list, tuple)) and len(entry) == 2:
                try:
                    h, m = int(entry[0]), int(entry[1])
                    if 0 <= h <= 23 and 0 <= m <= 59:
                        parsed.append((h, m))
                except (TypeError, ValueError):
                    pass
        if parsed:
            return parsed
    return list(DEFAULT_DAILY_BRIEF_TIMES)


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


def _record_sent(
    cur,
    user_id: str,
    dedup_key: str,
    channel: str,
    text: str,
    tg_msg_id: int | None = None,
    item_id=None,
) -> None:
    cur.execute(
        """
        INSERT INTO sent_notifications (user_id, dedup_key, channel, message_preview, telegram_message_id, item_id)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (dedup_key) DO NOTHING
        """,
        (user_id, dedup_key, channel, text[:300], tg_msg_id, item_id),
    )


def _send_with_optional_kb(
    sender: MessageSender, recipient: str, text: str, reply_markup: dict | None = None
) -> int | bool:
    if reply_markup:
        try:
            return sender.send(recipient, text, reply_markup=reply_markup)
        except TypeError:
            pass
    return sender.send(recipient, text)


def _send_once(
    cur,
    sender: MessageSender,
    user_id: str,
    recipient: str,
    dedup_key: str,
    text: str,
    item_id=None,
) -> bool:
    if _already_sent(cur, dedup_key):
        return False
    kb = item_action_keyboard(str(item_id)) if item_id else None
    send_res = _send_with_optional_kb(sender, recipient, text, reply_markup=kb)
    if send_res:
        tg_msg_id = (
            send_res
            if isinstance(send_res, int) and not isinstance(send_res, bool)
            else None
        )
        _record_sent(cur, user_id, dedup_key, sender.channel_name, text, tg_msg_id, item_id)
        return True
    return False


def _deadline_stage(due_ist: datetime, now_ist: datetime) -> str | None:
    """Return Tier A instant alert stage for an open deadline ('1h' only)."""
    delta = due_ist - now_ist
    if 0 < delta.total_seconds() <= 3600:
        return "1h"
    return None


def _last_sent_time(cur, prefix: str) -> datetime | None:
    cur.execute(
        "SELECT MAX(sent_at) AS last_at FROM sent_notifications WHERE dedup_key LIKE %s",
        (f"{prefix}%",),
    )
    row = cur.fetchone()
    if row and row["last_at"]:
        return row["last_at"].astimezone(IST)
    return None


def _next_periodic_time(last_at: datetime | None, now: datetime) -> datetime:
    """Return next 10:00 IST trigger timestamp aligned to 3-day intervals."""
    today_10 = now.replace(hour=PERIODIC_DIGEST_HOUR, minute=0, second=0, microsecond=0)
    if last_at is None:
        return now if now >= today_10 else today_10
    target_date = (last_at + timedelta(days=3)).date()
    target = datetime.combine(target_date, datetime.min.time(), tzinfo=IST).replace(
        hour=PERIODIC_DIGEST_HOUR
    )
    return max(now, target) if target <= now else target


def _format_daily_brief(snap: dict, now: datetime) -> str:
    lines = [f"Bingo Brief ({now.strftime('%I:%M %p IST')}):"]
    if snap["primary_tasks"]:
        lines.append("Today:")
        for idx, t in enumerate(snap["primary_tasks"], 1):
            lines.append(f"{idx}. {t['title']} [{t['tag']}]")
    else:
        lines.append("Today has no primary tasks yet.")

    if snap["deadlines_under_48h"]:
        lines.append("Deadlines (<48h):")
        for d in snap["deadlines_under_48h"]:
            lines.append(f"- {d['title']} (due {d['due_at']})")

    if snap["missed_deadlines"]:
        lines.append("Missed deadlines:")
        for d in snap["missed_deadlines"]:
            lines.append(f"- {d['title']} (was {d['due_at']})")

    return "\n".join(lines)


def _format_full_overview_msg(user_id: str) -> str | None:
    ov = get_full_overview(user_id)
    goals = ov["goals"]
    dl_due = ov["deadlines"]["due_today"]
    dl_up = ov["deadlines"]["upcoming"]
    dl_missed = ov["deadlines"]["missed"]
    if not goals and not dl_due and not dl_up and not dl_missed:
        return None

    lines = ["3-Day Direction Check (Goals & Deadlines):"]
    lines.append("Goals:")
    if goals:
        for g in goals:
            lines.append(f"- {g['title']}")
    else:
        lines.append("- None active")

    all_dl = dl_due + dl_up
    lines.append("Deadlines:")
    if all_dl:
        for d in all_dl:
            lines.append(f"- {d['title']} ({d['due_at']})")
    if dl_missed:
        for d in dl_missed:
            lines.append(f"- MISSED: {d['title']} (was {d['due_at']})")
    if not all_dl and not dl_missed:
        lines.append("- No open deadlines")
    return "\n".join(lines)


def _format_dump_research_digest(cur, user_id: str) -> str | None:
    cur.execute(
        """
        SELECT department, title, summary
        FROM items
        WHERE user_id = %s
          AND state = 'active'
          AND (department IN ('dump', 'research') OR labels && ARRAY['dump', 'research'])
          AND last_touched_at >= NOW() - INTERVAL '10 days'
        ORDER BY last_touched_at DESC
        LIMIT 20
        """,
        (user_id,),
    )
    rows = cur.fetchall()
    if not rows:
        return None

    research_lines = [f"- {r['title']}" for r in rows if r["department"] == "research"]
    dump_lines = [f"- {r['title']}" for r in rows if r["department"] != "research"]

    lines = ["3-Day Check-In — Past 10 Days (Research & Dump):"]
    if research_lines:
        lines.append("Research:")
        lines.extend(research_lines)
    if dump_lines:
        lines.append("Dump / Ideas:")
        lines.extend(dump_lines)
    lines.append("(Reply with actions anytime, e.g. promote, move, finish, or delete.)")
    return "\n".join(lines)


def run_scheduler_tick(
    now_ist: datetime | None = None,
    sender: MessageSender | None = None,
) -> dict:
    """Execute due Tier A instant alerts, scheduled_messages, and Tier B digests cleanly."""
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

            # --- Tier A: Instant Standalone Alerts ---
            # 0. Dedicated `scheduled_messages` (one-time -> status='sent', never becomes missed deadline)
            cur.execute(
                """
                SELECT id, message, send_at, repeat_rule, item_id
                FROM scheduled_messages
                WHERE user_id = %s AND status = 'pending' AND send_at <= %s
                ORDER BY send_at ASC
                """,
                (user_id, now),
            )
            for sm in cur.fetchall():
                dedup = f"sched:{sm['id']}:{sm['send_at'].isoformat()}"
                if _send_once(
                    cur, active_sender, user_id, recipient, dedup, sm["message"], item_id=sm["item_id"]
                ):
                    sent_count += 1
                    if sm["repeat_rule"] == "daily":
                        cur.execute(
                            "UPDATE scheduled_messages SET send_at = send_at + INTERVAL '1 day' WHERE id = %s",
                            (sm["id"],),
                        )
                    elif sm["repeat_rule"] == "weekly":
                        cur.execute(
                            "UPDATE scheduled_messages SET send_at = send_at + INTERVAL '7 days' WHERE id = %s",
                            (sm["id"],),
                        )
                    else:
                        cur.execute(
                            "UPDATE scheduled_messages SET status = 'sent' WHERE id = %s",
                            (sm["id"],),
                        )

            # 1. Deadlines: ONLY 1h before & newly missed (attach Done/Move/Snooze/Delete buttons)
            cur.execute(
                """
                SELECT i.id, i.title, d.due_at, d.status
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
                        f"Missed deadline: {d['title']} (was due {due_ist.strftime('%b %d, %I:%M %p IST')})."
                    )
                    if _send_once(
                        cur, active_sender, user_id, recipient, f"missed:{d['id']}", msg, item_id=d["id"]
                    ):
                        sent_count += 1
                else:
                    stage = _deadline_stage(due_ist, now)
                    if stage == "1h":
                        msg = (
                            f"1h left: {d['title']}\n"
                            f"Due: {due_ist.strftime('%b %d, %I:%M %p IST')}"
                        )
                        if _send_once(
                            cur, active_sender, user_id, recipient, f"deadline:{d['id']}:1h", msg, item_id=d["id"]
                        ):
                            sent_count += 1

            # 2. Custom item pings (`ping_at`) at target time (with Done/Move/Snooze/Delete buttons)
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
                if _send_once(
                    cur, active_sender, user_id, recipient, ping_key, f"Ping: {p['title']}", item_id=p["id"]
                ):
                    sent_count += 1
                    tbl = "tasks" if p["src"] == "task" else "deadlines"
                    cur.execute(f"UPDATE {tbl} SET ping_at = NULL WHERE item_id = %s", (p["id"],))

            # --- Tier B: Scheduled Digests ---
            today_str = now.strftime("%Y-%m-%d")
            snap = get_today_snapshot(user_id, now_ist=now)
            brief_times = _get_brief_times(cur, user_id)

            # 3. Repeating Daily Briefings (settings.brief_times): Today + deadlines <48h
            for bh, bm in brief_times:
                start_win = now.replace(hour=bh, minute=bm, second=0, microsecond=0)
                end_win = start_win + timedelta(minutes=30)
                if start_win <= now < end_win:
                    brief_key = f"brief:{today_str}:{bh:02d}{bm:02d}"
                    if not _already_sent(cur, brief_key):
                        msg = _format_daily_brief(snap, now)
                        if _send_once(cur, active_sender, user_id, recipient, brief_key, msg):
                            sent_count += 1

            # 4. Every 6 hours: Today < 2 primary -> list 3-5 secondary options
            if snap["low_today"]:
                slot_6h = (now.hour // 6) * 6
                low_key = f"low_today:{today_str}:{slot_6h:02d}"
                if not _already_sent(cur, low_key):
                    sec_list = get_top_secondary_tasks(user_id, limit=5)
                    if sec_list:
                        lines = [
                            f"Today has only {snap['primary_count']} primary task(s). Wanna add any of these?"
                        ]
                        for idx, st in enumerate(sec_list, 1):
                            lines.append(f"{idx}. {st['title']} ({st['tag']})")
                        lines.append("Reply with task names or numbers to move to Today.")
                        msg = "\n".join(lines)
                    else:
                        msg = (
                            f"Today has only {snap['primary_count']} primary task(s). "
                            "Want to add a new task?"
                        )
                    if _send_once(cur, active_sender, user_id, recipient, low_key, msg):
                        sent_count += 1

            # 5. Every 3 days (after 10:00 IST): Full Overview + Past-10-Day Dump/Research Digest
            today_10 = now.replace(hour=PERIODIC_DIGEST_HOUR, minute=0, second=0, microsecond=0)
            if now >= today_10:
                last_ov = _last_sent_time(cur, "overview:")
                if last_ov is None or (now.date() - last_ov.date()).days >= 3:
                    ov_key = f"overview:{today_str}"
                    ov_msg = _format_full_overview_msg(user_id)
                    if ov_msg and _send_once(cur, active_sender, user_id, recipient, ov_key, ov_msg):
                        sent_count += 1

                last_dr = _last_sent_time(cur, "dump_digest:")
                if last_dr is None or (now.date() - last_dr.date()).days >= 3:
                    dr_key = f"dump_digest:{today_str}"
                    dr_msg = _format_dump_research_digest(cur, user_id)
                    if dr_msg and _send_once(cur, active_sender, user_id, recipient, dr_key, dr_msg):
                        sent_count += 1

            _log_job(cur, user_id, "scheduler_tick", "ok", f"Sent {sent_count} notification(s).")
        conn.commit()

    return {"status": "ok", "sent": sent_count, "checked_at": now.isoformat()}


def _next_deadline_wake(due_ist: datetime, now: datetime) -> datetime:
    """Return the next exact timestamp when an open deadline needs Tier A handling (1h or missed)."""
    if due_ist <= now:
        return now
    milestones = [
        due_ist - timedelta(hours=1),
        due_ist + timedelta(seconds=5),
    ]
    future = [m for m in milestones if now < m <= due_ist + timedelta(seconds=5)]
    return min(future) if future else (due_ist + timedelta(seconds=5))


def compute_next_wake_at(now_ist: datetime | None = None) -> datetime:
    """Find the earliest future IST timestamp when Telegram work is due."""
    now = (now_ist or datetime.now(IST)).astimezone(IST)
    s = get_settings()
    user_id = s.owner_user_id
    candidates: list[datetime] = []

    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    tomorrow_start = today_start + timedelta(days=1)

    with get_connection() as conn:
        with conn.cursor() as cur:
            # 0. Dedicated scheduled_messages
            cur.execute(
                "SELECT MIN(send_at) AS next_sm FROM scheduled_messages WHERE user_id = %s AND status = 'pending'",
                (user_id,),
            )
            sm_row = cur.fetchone()
            if sm_row and sm_row["next_sm"]:
                candidates.append(max(now, sm_row["next_sm"].astimezone(IST)))

            # 1. Fixed/repeating daily briefings (settings.brief_times)
            today_str = now.strftime("%Y-%m-%d")
            brief_times = _get_brief_times(cur, user_id)
            for bh, bm in brief_times:
                start_win = today_start.replace(hour=bh, minute=bm)
                end_win = start_win + timedelta(minutes=30)
                if now < end_win and not _already_sent(cur, f"brief:{today_str}:{bh:02d}{bm:02d}"):
                    candidates.append(max(now, start_win))
            candidates.append(tomorrow_start.replace(hour=brief_times[0][0], minute=brief_times[0][1]))

            # 2. 6-hour low-Today check (only if primary tasks < 2)
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM tasks WHERE user_id = %s AND status = 'open' AND priority = 'primary'",
                (user_id,),
            )
            if cur.fetchone()["cnt"] < LOW_TODAY_MIN_TASKS:
                slot_6h = (now.hour // 6) * 6
                if not _already_sent(cur, f"low_today:{today_str}:{slot_6h:02d}"):
                    candidates.append(now)
                else:
                    next_6h = slot_6h + 6
                    base_day = tomorrow_start if next_6h >= 24 else today_start
                    candidates.append(base_day.replace(hour=next_6h % 24))

            # 3. Open deadlines (1h before & missed only)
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

            # 5. 3-day Full Overview & Dump/Research Past-10-Day Digest (10:00 IST every 3 days)
            cur.execute(
                """
                SELECT 1 FROM goals WHERE user_id = %s AND status = 'active'
                UNION ALL
                SELECT 1 FROM deadlines WHERE user_id = %s AND status IN ('open', 'missed')
                LIMIT 1
                """,
                (user_id, user_id),
            )
            if cur.fetchone():
                ov_last = _last_sent_time(cur, "overview:")
                candidates.append(_next_periodic_time(ov_last, now))

            dr_last = _last_sent_time(cur, "dump_digest:")
            cur.execute(
                """
                SELECT 1 FROM items
                WHERE user_id = %s AND state = 'active'
                  AND (department IN ('dump', 'research') OR labels && ARRAY['dump', 'research'])
                  AND last_touched_at >= NOW() - INTERVAL '10 days'
                LIMIT 1
                """,
                (user_id,),
            )
            if cur.fetchone():
                candidates.append(_next_periodic_time(dr_last, now))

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
