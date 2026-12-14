"""Planning & Progress service for Bingo AI (Phase 4).

Implements Deadlines, Goals, Primary/Secondary Today, Tasks (Goal or Everyday),
Plan Versions, Completed Wins, 3-day Dump/Research cycling, Base Layer,
and all 10 `manage_plan` actions with strict 2-second Groq fallbacks.
"""

import re
import threading
from datetime import datetime, timedelta, timezone
from uuid import UUID
from psycopg.types.json import Jsonb

from app.ai_clients import (
    embed_text,
    pick_focus_fast,
    split_task_fast,
    suggest_today_fast,
)
from app.config import get_settings
from app.db import get_connection

IST = timezone(timedelta(hours=5, minutes=30))
LOW_TODAY_MIN_TASKS = 2


def _now_ist() -> datetime:
    return datetime.now(IST)


def _vector_literal(vec: list[float] | None) -> str | None:
    if not vec:
        return None
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


_WEEKDAYS = {
    "monday": 0, "mon": 0,
    "tuesday": 1, "tue": 1,
    "wednesday": 2, "wed": 2,
    "thursday": 3, "thu": 3, "thurs": 3,
    "friday": 4, "fri": 4,
    "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}


def _extract_clock_time(text: str) -> tuple[int, int] | None:
    """Parse optional 12h/24h time expression like '5pm', '5:30 pm', or '17:30'."""
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", text, re.I)
    if m:
        hr = int(m.group(1))
        mn = int(m.group(2) or 0)
        ampm = m.group(3).lower()
        if ampm == "pm" and hr < 12:
            hr += 12
        elif ampm == "am" and hr == 12:
            hr = 0
        if 0 <= hr <= 23 and 0 <= mn <= 59:
            return hr, mn
    m24 = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", text)
    if m24:
        return int(m24.group(1)), int(m24.group(2))
    return None


def parse_ist_datetime(
    raw: str | None, default_hour: int = 23, default_minute: int = 59
) -> datetime | None:
    """Parse ISO, date-only, weekday, Hinglish (kal/parso), or natural phrases into IST."""
    if not raw or not raw.strip():
        return None
    text = raw.strip()
    lower = " ".join(text.lower().split())
    now = _now_ist()

    # Relative offset: "in N minutes / hours / days"
    m_min = re.fullmatch(r"in\s+(\d+)\s+min(?:ute)?s?", lower)
    if m_min:
        return now + timedelta(minutes=int(m_min.group(1)))
    m_hours = re.fullmatch(r"in\s+(\d+)\s+hours?", lower)
    if m_hours:
        return now + timedelta(hours=int(m_hours.group(1)))
    m_days = re.fullmatch(r"in\s+(\d+)\s+days?", lower)
    if m_days:
        return (now + timedelta(days=int(m_days.group(1)))).replace(
            hour=default_hour, minute=default_minute, second=0, microsecond=0
        )

    # ISO datetime directly first if exact format
    normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        dt = datetime.strptime(text, "%Y-%m-%d")
        return dt.replace(hour=default_hour, minute=default_minute, second=0, tzinfo=IST)
    try:
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=IST)
        return dt.astimezone(IST)
    except ValueError:
        pass

    # Extract optional time if present, else fall back to default_hour:default_minute
    clock = _extract_clock_time(lower)
    hr, mn = clock if clock else (default_hour, default_minute)
    date_part = re.sub(r"\b(?:at\s+)?(?:\d{1,2}(?::\d{2})?\s*(?:am|pm)|(?:[01]?\d|2[0-3]):[0-5]\d)\b", "", lower).strip(" ,.-")

    if date_part in ("today", "tonight", "aaj", "this evening", "this night"):
        return now.replace(hour=hr, minute=mn, second=0, microsecond=0)
    if date_part in ("tomorrow", "kal"):
        return (now + timedelta(days=1)).replace(hour=hr, minute=mn, second=0, microsecond=0)
    if date_part in ("day after tomorrow", "parso"):
        return (now + timedelta(days=2)).replace(hour=hr, minute=mn, second=0, microsecond=0)

    # Weekday name e.g. "friday" or "next monday"
    clean_wd = re.sub(r"^(?:on|this|next)\s+", "", date_part).strip()
    if clean_wd in _WEEKDAYS:
        target_wd = _WEEKDAYS[clean_wd]
        days_ahead = (target_wd - now.weekday()) % 7
        if days_ahead == 0 and ("next " in date_part or (now.hour, now.minute) >= (hr, mn)):
            days_ahead = 7
        return (now + timedelta(days=days_ahead)).replace(hour=hr, minute=mn, second=0, microsecond=0)

    # Explicit YYYY-MM-DD + casual time (e.g. "2026-12-20 5pm")
    m_ymd = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", date_part)
    if m_ymd:
        dt = datetime.strptime(m_ymd.group(1), "%Y-%m-%d")
        return dt.replace(hour=hr, minute=mn, second=0, tzinfo=IST)

    # Month + day like "18 dec" or "dec 18"
    for fmt in ("%d %b", "%d %B", "%b %d", "%B %d"):
        try:
            parsed = datetime.strptime(date_part, fmt).replace(year=now.year, hour=hr, minute=mn, tzinfo=IST)
            if parsed < now - timedelta(days=1):
                parsed = parsed.replace(year=now.year + 1)
            return parsed
        except ValueError:
            continue

    # Standalone clock time only (e.g. "5pm", "21:30") -> today if upcoming, else tomorrow
    if not date_part and clock:
        candidate = now.replace(hour=hr, minute=mn, second=0, microsecond=0)
        return candidate if candidate > now else (candidate + timedelta(days=1))

    return None


def _default_tiny_first_step(title: str) -> str:
    return f"Open what you need and spend 2 minutes starting: {title}"


def _deterministic_split(title: str) -> tuple[str, list[str]]:
    tiny = _default_tiny_first_step(title)
    steps = [
        f"Set up workspace and outline key pieces for: {title}",
        f"Complete the core work for: {title}",
        f"Do a quick final check and wrap up: {title}",
    ]
    return tiny, steps


def _auto_split_background(item_id: UUID, title: str, summary: str) -> None:
    """Quietly generate sub-steps in background for large tasks (>30 min)."""
    try:
        res = split_task_fast(title, summary, timeout_seconds=8.0)
        tiny, steps = res.tiny_first_step, res.sub_steps
    except Exception:
        tiny, steps = _deterministic_split(title)

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE tasks
                    SET tiny_first_step = CASE WHEN tiny_first_step = '' THEN %s ELSE tiny_first_step END,
                        sub_steps = %s
                    WHERE item_id = %s
                    """,
                    (tiny, Jsonb(steps), item_id),
                )
            conn.commit()
    except Exception:
        pass


def _resolve_goal(
    cur, user_id: str, goal_tag: str | None
) -> tuple[UUID | None, str, str | None, str | None]:
    """Resolve goal_tag to (goal_id, bucket, missing_goal_hint, matched_goal_title)."""
    if not goal_tag or goal_tag.strip().lower() in ("", "everyday", "none"):
        return None, "everyday", None, None

    clean = goal_tag.strip()
    try:
        uid = UUID(clean)
        cur.execute(
            """
            SELECT i.id, i.title FROM items i
            JOIN goals g ON g.item_id = i.id
            WHERE i.id = %s AND i.user_id = %s AND g.status = 'active'
            """,
            (uid, user_id),
        )
        row = cur.fetchone()
        if row:
            return row["id"], "goal", None, row["title"]
    except ValueError:
        pass

    cur.execute(
        """
        SELECT i.id, i.title FROM items i
        JOIN goals g ON g.item_id = i.id
        WHERE i.user_id = %s AND g.status = 'active' AND i.title ILIKE %s
        ORDER BY i.last_touched_at DESC
        LIMIT 1
        """,
        (user_id, f"%{clean}%"),
    )
    row = cur.fetchone()
    if row:
        return row["id"], "goal", None, row["title"]
    return None, "everyday", clean, None


def _resolve_target(
    cur,
    user_id: str,
    item_id: str | None = None,
    query: str | None = None,
    kind: str | None = None,
) -> dict:
    """Resolve an item by UUID or natural phrase without letting voice mode guess blindly."""
    base_sql = """
        SELECT i.id, i.department, i.kind, i.title, i.summary, i.content, i.state, i.tags, i.labels,
               t.priority AS task_priority, t.bucket AS task_bucket, t.goal_id AS task_goal_id,
               t.tiny_first_step, t.sub_steps, t.size AS task_size, t.ping_at AS task_ping_at,
               d.due_at AS deadline_due_at, d.status AS deadline_status, d.importance AS deadline_importance,
               g.status AS goal_status, g.description AS goal_description
        FROM items i
        LEFT JOIN tasks t ON t.item_id = i.id
        LEFT JOIN deadlines d ON d.item_id = i.id
        LEFT JOIN goals g ON g.item_id = i.id
        WHERE i.user_id = %s
    """
    if item_id:
        try:
            uid = UUID(item_id.strip())
        except ValueError:
            return {"status": "not_found", "message": "Invalid item_id format."}
        cur.execute(base_sql + " AND i.id = %s", (user_id, uid))
        row = cur.fetchone()
        if not row:
            return {"status": "not_found", "message": "Item not found."}
        return {"status": "ok", "item": row}

    if not query or not query.strip():
        return {"status": "not_found", "message": "Please provide an item name or ID."}

    clean_q = query.strip()
    kind_filter = " AND i.kind = %s" if kind in ("task", "deadline", "goal") else ""
    params_exact = [user_id, clean_q] + ([kind] if kind_filter else [])
    cur.execute(base_sql + kind_filter + " AND LOWER(i.title) = LOWER(%s) LIMIT 2", params_exact)
    exact_rows = cur.fetchall()
    if len(exact_rows) == 1:
        return {"status": "ok", "item": exact_rows[0]}

    pattern = f"%{clean_q}%"
    params_like = [user_id] + ([kind] if kind_filter else []) + [pattern, pattern]
    cur.execute(
        base_sql
        + kind_filter
        + " AND (i.title ILIKE %s OR i.summary ILIKE %s) ORDER BY i.last_touched_at DESC LIMIT 5",
        params_like,
    )
    rows = cur.fetchall()
    if not rows:
        # Word-based fallback so 'clothes task' matches 'Wash daily clothes'
        noise = {"the", "my", "this", "task", "deadline", "goal", "item", "kar", "de", "ko", "for", "of"}
        words = [w.strip(".,?!\"'") for w in clean_q.lower().replace("-", " ").split() if len(w) >= 2 and w not in noise]
        if words:
            w_conds = " AND ".join(["(i.title ILIKE %s OR i.summary ILIKE %s)"] * len(words))
            w_params = [user_id] + ([kind] if kind_filter else [])
            for w in words[:4]:
                w_params.extend([f"%{w}%", f"%{w}%"])
            cur.execute(
                base_sql + kind_filter + f" AND ({w_conds}) ORDER BY i.last_touched_at DESC LIMIT 5",
                w_params,
            )
            rows = cur.fetchall()

    if not rows:
        return {"status": "not_found", "message": f"No matching item found for '{clean_q}'."}
    if len(rows) == 1:
        return {"status": "ok", "item": rows[0]}

    return {
        "status": "ambiguous",
        "message": f"Found {len(rows)} matches for '{clean_q}'. Ask the owner which one they mean.",
        "matches": [
            {"id": str(r["id"]), "kind": r["kind"], "title": r["title"]} for r in rows[:3]
        ],
    }


def _record_plan_version(cur, user_id: str, item_id: UUID, old_core: str, reason: str) -> None:
    cur.execute(
        "SELECT COALESCE(MAX(version_num), 0) + 1 AS next_ver FROM plan_versions WHERE item_id = %s",
        (item_id,),
    )
    next_ver = cur.fetchone()["next_ver"]
    cur.execute(
        """
        INSERT INTO plan_versions (user_id, item_id, version_num, old_core, change_reason)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (user_id, item_id, next_ver, old_core[:300], reason[:200]),
    )


def get_today_snapshot(user_id: str, now_ist: datetime | None = None) -> dict:
    """Return clean Today view (all open primary tasks, due/48h/missed deadlines, low-Today flag)."""
    ref_now = (now_ist or _now_ist()).astimezone(IST)
    with get_connection() as conn:
        with conn.cursor() as cur:
            # Flag any past-due open deadlines as 'missed' (never silently move due_at)
            cur.execute(
                """
                UPDATE deadlines
                SET status = 'missed'
                WHERE user_id = %s AND status = 'open' AND due_at < %s
                """,
                (user_id, ref_now),
            )

            # ALL open primary tasks (titles + goal/everyday tag only — no sub-steps, no tiny first step)
            cur.execute(
                """
                SELECT i.id, i.title, t.bucket, g.title AS goal_title
                FROM tasks t
                JOIN items i ON i.id = t.item_id
                LEFT JOIN items g ON g.id = t.goal_id
                WHERE t.user_id = %s AND t.status = 'open' AND t.priority = 'primary'
                ORDER BY i.created_at ASC
                """,
                (user_id,),
            )
            primary_tasks = [
                {
                    "id": str(r["id"]),
                    "title": r["title"],
                    "tag": r["goal_title"] or "everyday",
                }
                for r in cur.fetchall()
            ]

            cur.execute(
                """
                SELECT i.id, i.title, d.due_at, d.status, d.importance
                FROM deadlines d
                JOIN items i ON i.id = d.item_id
                WHERE d.user_id = %s AND d.status IN ('open', 'missed')
                ORDER BY d.due_at ASC
                LIMIT 8
                """,
                (user_id,),
            )
            now_ist = ref_now
            today_ist_date = now_ist.date()
            deadlines_due_today = []
            deadlines_under_48h = []
            upcoming_deadlines = []
            open_deadlines = []
            missed_deadlines = []
            for r in cur.fetchall():
                due_ist = r["due_at"].astimezone(IST)
                entry = {
                    "id": str(r["id"]),
                    "title": r["title"],
                    "due_at": due_ist.strftime("%Y-%m-%d %H:%M IST"),
                    "importance": r["importance"],
                }
                if r["status"] == "missed":
                    missed_deadlines.append(entry)
                else:
                    open_deadlines.append(entry)
                    delta_sec = (due_ist - now_ist).total_seconds()
                    if 0 <= delta_sec <= 48 * 3600:
                        deadlines_under_48h.append(entry)
                    if due_ist.date() == today_ist_date:
                        deadlines_due_today.append(entry)
                    else:
                        upcoming_deadlines.append(entry)

            cur.execute(
                "SELECT COUNT(*) AS cnt FROM tasks WHERE user_id = %s AND status = 'open' AND priority = 'secondary'",
                (user_id,),
            )
            secondary_count = cur.fetchone()["cnt"]
        conn.commit()

    low_today = len(primary_tasks) < LOW_TODAY_MIN_TASKS
    return {
        "primary_tasks": primary_tasks,
        "primary_count": len(primary_tasks),
        "secondary_count": secondary_count,
        "low_today": low_today,
        "low_today_prompt": (
            f"Today only has {len(primary_tasks)} primary task(s). "
            "Ask if owner wants to promote secondary tasks or add new ones."
            if low_today
            else None
        ),
        "deadlines_due_today": deadlines_due_today,
        "deadlines_under_48h": deadlines_under_48h,
        "upcoming_deadlines": upcoming_deadlines,
        "open_deadlines": open_deadlines,
        "missed_deadlines": missed_deadlines,
    }


def get_top_secondary_tasks(user_id: str, limit: int = 5) -> list[dict]:
    """Return top open secondary tasks to suggest pulling into Today when < 2 primary."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT i.id, i.title, g.title AS goal_title
                FROM tasks t
                JOIN items i ON i.id = t.item_id
                LEFT JOIN items g ON g.id = t.goal_id
                LEFT JOIN deadlines d ON d.item_id = t.deadline_id
                WHERE t.user_id = %s AND t.status = 'open' AND t.priority = 'secondary'
                ORDER BY d.due_at ASC NULLS LAST, i.created_at ASC
                LIMIT %s
                """,
                (user_id, limit),
            )
            return [
                {
                    "id": str(r["id"]),
                    "title": r["title"],
                    "tag": r["goal_title"] or "everyday",
                }
                for r in cur.fetchall()
            ]


def get_full_overview(user_id: str) -> dict:
    """Return the 3 distinct big-picture sections: Today, Goals, and Deadlines (no secondary tasks)."""
    snap = get_today_snapshot(user_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT i.id, i.title, g.description
                FROM goals g
                JOIN items i ON i.id = g.item_id
                WHERE g.user_id = %s AND g.status = 'active'
                ORDER BY i.last_touched_at DESC
                LIMIT 12
                """,
                (user_id,),
            )
            active_goals = [
                {"id": str(r["id"]), "title": r["title"], "description": r["description"]}
                for r in cur.fetchall()
            ]
    return {
        "today": {
            "primary_tasks": snap["primary_tasks"],
            "deadlines_due_today": snap["deadlines_due_today"],
        },
        "goals": active_goals,
        "deadlines": {
            "due_today": snap["deadlines_due_today"],
            "upcoming": snap["upcoming_deadlines"],
            "missed": snap["missed_deadlines"],
        },
        "low_today_prompt": snap["low_today_prompt"],
    }


def _embed_item_background(item_id: UUID, text: str) -> None:
    """Compute and store 768-dim embedding asynchronously so add stays instant."""
    try:
        vec = embed_text(text)
        vec_str = _vector_literal(vec)
        if not vec_str:
            return
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE items SET embedding = %s::vector WHERE id = %s",
                    (vec_str, item_id),
                )
            conn.commit()
    except Exception:
        pass


def _fmt_ist(dt: datetime) -> str:
    return dt.astimezone(IST).strftime("%a, %b %d, %Y at %I:%M %p IST")


def _parse_brief_times_list(raw: str) -> list[list[int]]:
    """Parse expressions like '09:00, 14:00, 20:30' or '9am, 2pm, 8:30pm' into [[h, m], ...]."""
    out: list[list[int]] = []
    for part in re.split(r"[,;/]+", raw):
        t = _extract_clock_time(part.strip().lower())
        if t and [t[0], t[1]] not in out:
            out.append([t[0], t[1]])
    return out


def _handle_add(
    user_id: str,
    title: str,
    kind: str = "task",
    goal_tag: str | None = None,
    priority: str | None = None,
    due_at: str | None = None,
    importance: str = "normal",
    size: str = "medium",
    estimated_minutes: int | None = None,
    summary: str = "",
    category: str | None = None,
    key: str | None = None,
    repeat_rule: str | None = None,
) -> dict:
    clean_title = (title or "").strip()
    if not clean_title:
        return {"status": "error", "message": "Title is required to add an item."}

    # Repeating daily briefing schedule setting (stored in settings, NEVER as a deadline)
    if (key or "").lower() in ("brief_times", "briefings", "daily_briefing") or clean_title.lower() in ("brief_times", "daily briefing", "daily briefings"):
        parsed_times = _parse_brief_times_list(summary or due_at or clean_title)
        if not parsed_times:
            return {"status": "needs_info", "message": "Give briefing times like '9:00 AM, 2:00 PM, 8:30 PM'."}
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO settings (user_id, key, value, updated_at)
                    VALUES (%s, 'brief_times', %s, NOW())
                    ON CONFLICT (user_id, key) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
                    """,
                    (user_id, Jsonb(parsed_times)),
                )
            conn.commit()
        labels = [f"{h:02d}:{m:02d} IST" for h, m in parsed_times]
        return {
            "status": "scheduled",
            "kind": "brief_times",
            "brief_times": labels,
            "confirmation_text": f"Repeating daily briefings set for {', '.join(labels)}.",
        }

    # Base layer entries (rules, facts, people)
    if kind in ("rule", "fact", "person") or category in ("rule", "fact", "person"):
        cat = category if category in ("rule", "fact", "person") else kind
        fact_key = (key or clean_title)[:80]
        fact_val = (summary or clean_title)[:300]
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO base_layer (user_id, category, key, value)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (user_id, category, key)
                    DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
                    RETURNING id
                    """,
                    (user_id, cat, fact_key, fact_val),
                )
                row_id = cur.fetchone()["id"]
            conn.commit()
        return {"status": "saved", "kind": cat, "id": str(row_id), "message": f"Saved {cat}."}

    # Dedicated scheduled_message type (never creates a deadline or missed-deadline alert)
    if kind == "scheduled_message":
        parsed_send = parse_ist_datetime(due_at, default_hour=10, default_minute=0)
        if not parsed_send:
            return {
                "status": "needs_info",
                "message": "Please give the exact date and time to send this message (e.g. '3:10 PM' or 'tomorrow 9am').",
            }
        msg_text = (summary or clean_title)[:1000]
        rep = repeat_rule if repeat_rule in ("daily", "weekly") else None
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO scheduled_messages (user_id, message, send_at, repeat_rule, status)
                    VALUES (%s, %s, %s, %s, 'pending')
                    RETURNING id
                    """,
                    (user_id, msg_text, parsed_send, rep),
                )
                sched_id = cur.fetchone()["id"]
            conn.commit()
        when_label = _fmt_ist(parsed_send)
        return {
            "status": "scheduled",
            "kind": "scheduled_message",
            "id": str(sched_id),
            "message": msg_text,
            "repeat_rule": rep,
            "scheduled_for": when_label,
            "confirmation_text": f"Scheduled Telegram message for {when_label}: '{msg_text}'.",
        }

    vec_str = None

    if kind == "deadline":
        parsed_due = parse_ist_datetime(due_at)
        if not parsed_due:
            return {
                "status": "needs_info",
                "message": "Please give a date/time for this deadline (e.g. '2026-12-18 17:00' or 'tomorrow').",
            }
        imp = importance if importance in ("low", "normal", "high", "critical") else "normal"
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO items (user_id, department, kind, title, summary, content, embedding)
                    VALUES (%s, 'planning', 'deadline', %s, %s, %s, %s::vector)
                    RETURNING id
                    """,
                    (user_id, clean_title[:160], summary or clean_title, summary or clean_title, vec_str),
                )
                item_id = cur.fetchone()["id"]
                cur.execute(
                    """
                    INSERT INTO deadlines (user_id, item_id, due_at, status, importance)
                    VALUES (%s, %s, %s, 'open', %s)
                    """,
                    (user_id, item_id, parsed_due, imp),
                )
            conn.commit()
        threading.Thread(
            target=_embed_item_background,
            args=(item_id, f"{clean_title}\n{summary}"),
            daemon=True,
        ).start()
        return {
            "status": "added",
            "kind": "deadline",
            "id": str(item_id),
            "title": clean_title,
            "due_at": parsed_due.strftime("%Y-%m-%d %H:%M IST"),
            "scheduled_for": _fmt_ist(parsed_due),
            "importance": imp,
            "confirmation_text": f"Deadline '{clean_title}' set for {_fmt_ist(parsed_due)}.",
        }

    if kind == "goal":
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO items (user_id, department, kind, title, summary, content, embedding)
                    VALUES (%s, 'planning', 'goal', %s, %s, %s, %s::vector)
                    RETURNING id
                    """,
                    (user_id, clean_title[:160], summary or clean_title, summary or clean_title, vec_str),
                )
                item_id = cur.fetchone()["id"]
                cur.execute(
                    """
                    INSERT INTO goals (user_id, item_id, description, status)
                    VALUES (%s, %s, %s, 'active')
                    """,
                    (user_id, item_id, summary or clean_title),
                )
            conn.commit()
        threading.Thread(
            target=_embed_item_background,
            args=(item_id, f"{clean_title}\n{summary}"),
            daemon=True,
        ).start()
        return {"status": "added", "kind": "goal", "id": str(item_id), "title": clean_title}

    # Default: task (with goal_tag or everyday, plus primary or secondary)
    raw_prio = (priority or "").strip().lower()
    prio = "primary" if raw_prio in ("primary", "today", "high") else "secondary"
    sz = size if size in ("tiny", "small", "medium", "large") else "medium"
    tiny_step = _default_tiny_first_step(clean_title)
    raw_goals = [g.strip() for g in (goal_tag or "").split(",") if g.strip()]
    primary_goal_input = raw_goals[0] if raw_goals else goal_tag
    extra_goal_inputs = raw_goals[1:] if len(raw_goals) > 1 else []
    linked_extra_titles: list[str] = []

    with get_connection() as conn:
        with conn.cursor() as cur:
            goal_id, bucket, missing_goal, matched_goal_title = _resolve_goal(cur, user_id, primary_goal_input)
            tags = [prio, matched_goal_title or "everyday"]
            cur.execute(
                """
                INSERT INTO items (user_id, department, kind, title, summary, content, tags, embedding)
                VALUES (%s, 'progress', 'task', %s, %s, %s, %s, %s::vector)
                RETURNING id
                """,
                (user_id, clean_title[:160], summary or clean_title, summary or clean_title, tags, vec_str),
            )
            item_id = cur.fetchone()["id"]
            cur.execute(
                """
                INSERT INTO tasks (
                    user_id, item_id, goal_id, bucket, priority, status, size,
                    estimated_minutes, tiny_first_step
                )
                VALUES (%s, %s, %s, %s, %s, 'open', %s, %s, %s)
                """,
                (user_id, item_id, goal_id, bucket, prio, sz, estimated_minutes, tiny_step),
            )
            for eg in extra_goal_inputs:
                eg_id, _, _, eg_title = _resolve_goal(cur, user_id, eg)
                if eg_id and eg_id != goal_id:
                    cur.execute(
                        "INSERT INTO links (user_id, from_item_id, to_item_id, reason) VALUES (%s, %s, %s, %s)",
                        (user_id, item_id, eg_id, f"Also part of {eg_title}"),
                    )
                    if eg_title:
                        linked_extra_titles.append(eg_title)
        conn.commit()

    # Auto-split big tasks (>30m or large) silently in background
    if (estimated_minutes and estimated_minutes > 30) or sz == "large":
        threading.Thread(
            target=_auto_split_background,
            args=(item_id, clean_title, summary),
            daemon=True,
        ).start()

    threading.Thread(
        target=_embed_item_background,
        args=(item_id, f"{clean_title}\n{summary}"),
        daemon=True,
    ).start()

    resp = {
        "status": "added",
        "kind": "task",
        "id": str(item_id),
        "title": clean_title,
        "tag": matched_goal_title or "everyday",
        "priority": prio,
    }
    if missing_goal:
        resp["note_to_user"] = (
            f"Saved under 'everyday' because no active goal named '{missing_goal}' exists yet. "
            "Ask if owner wants to create that goal."
        )
    return resp


def _handle_update(
    user_id: str,
    item_id: str | None = None,
    query: str | None = None,
    kind: str | None = None,
    title: str | None = None,
    summary: str | None = None,
    priority: str | None = None,
    goal_tag: str | None = None,
    due_at: str | None = None,
    state: str | None = None,
    proposal_id: str | None = None,
) -> dict:
    # Handle duplicate proposal resolution
    if proposal_id:
        try:
            pid = UUID(proposal_id.strip())
        except ValueError:
            return {"status": "error", "message": "Invalid proposal_id."}
        action_word = (state or priority or title or "dismiss").lower()
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, item_a_id, item_b_id, status FROM duplicate_proposals WHERE id = %s AND user_id = %s",
                    (pid, user_id),
                )
                prop = cur.fetchone()
                if not prop:
                    return {"status": "not_found", "message": "Duplicate proposal not found."}
                if action_word in ("approve", "approved", "merge"):
                    cur.execute("SELECT summary, content FROM items WHERE id = %s", (prop["item_b_id"],))
                    b_row = cur.fetchone()
                    if b_row:
                        cur.execute(
                            """
                            UPDATE items
                            SET content = content || E'\n\n[Merged]\n' || %s, last_touched_at = NOW()
                            WHERE id = %s
                            """,
                            (b_row["content"] or b_row["summary"], prop["item_a_id"]),
                        )
                        cur.execute("DELETE FROM items WHERE id = %s", (prop["item_b_id"],))
                    cur.execute("UPDATE duplicate_proposals SET status = 'approved' WHERE id = %s", (pid,))
                    conn.commit()
                    return {"status": "merged", "kept_item_id": str(prop["item_a_id"])}
                cur.execute("UPDATE duplicate_proposals SET status = 'dismissed' WHERE id = %s", (pid,))
            conn.commit()
        return {"status": "dismissed", "proposal_id": str(pid)}

    with get_connection() as conn:
        with conn.cursor() as cur:
            resolved = _resolve_target(cur, user_id, item_id=item_id, query=query, kind=kind)
            if resolved["status"] != "ok":
                return resolved
            row = resolved["item"]
            tid = row["id"]

            # 1. Moved deadline -> replace due_at (also allow title/summary updates below)
            moved_due_str: str | None = None
            moved_due_fmt: str | None = None
            if row["kind"] == "deadline" and due_at:
                parsed_due = parse_ist_datetime(due_at)
                if not parsed_due:
                    return {"status": "needs_info", "message": "Could not parse new deadline date/time."}
                cur.execute(
                    "UPDATE deadlines SET due_at = %s, status = 'open' WHERE item_id = %s",
                    (parsed_due, tid),
                )
                moved_due_str = parsed_due.strftime("%Y-%m-%d %H:%M IST")
                moved_due_fmt = _fmt_ist(parsed_due)

            # 2. Plan/scope change -> save old core to plan_versions first
            plan_changed = (title and title.strip() != row["title"]) or (
                summary and summary.strip() != row["summary"]
            )
            if plan_changed and row["kind"] in ("goal", "task"):
                old_core = f"{row['title']} — {row['summary']}".strip(" —")
                _record_plan_version(cur, user_id, tid, old_core, "Plan updated by owner")

            new_title = title.strip()[:160] if title and title.strip() else row["title"]
            new_summary = summary.strip()[:600] if summary and summary.strip() else row["summary"]
            new_state = "active" if (state == "active" or (row["kind"] == "deadline" and due_at)) else row["state"]

            cur.execute(
                """
                UPDATE items
                SET title = %s, summary = %s, state = %s, last_touched_at = NOW()
                WHERE id = %s
                """,
                (new_title, new_summary, new_state, tid),
            )
            if row["kind"] == "goal" and summary:
                cur.execute("UPDATE goals SET description = %s WHERE item_id = %s", (new_summary, tid))

            # 4. Task priority (primary/secondary) or goal_tag update
            updates: dict = {"id": str(tid), "title": new_title, "state": new_state}
            if moved_due_str:
                updates["due_at"] = moved_due_str
                updates["scheduled_for"] = moved_due_fmt
                updates["confirmation_text"] = f"Moved deadline '{new_title}' to {moved_due_fmt}."
            if row["kind"] == "task":
                new_prio = (
                    priority if priority in ("primary", "secondary") else row["task_priority"]
                )
                if goal_tag is not None:
                    gid, bucket, missing_goal, _ = _resolve_goal(cur, user_id, goal_tag)
                    cur.execute(
                        "UPDATE tasks SET priority = %s, goal_id = %s, bucket = %s WHERE item_id = %s",
                        (new_prio, gid, bucket, tid),
                    )
                    if missing_goal:
                        updates["note_to_user"] = f"No active goal '{missing_goal}' found; placed in everyday."
                elif priority in ("primary", "secondary"):
                    cur.execute("UPDATE tasks SET priority = %s WHERE item_id = %s", (new_prio, tid))
                updates["priority"] = new_prio
            if plan_changed and row["kind"] in ("goal", "task"):
                updates["old_plan_saved"] = True

        conn.commit()
    return {"status": "updated", **updates}


def _handle_complete(
    user_id: str, item_id: str | None = None, query: str | None = None, kind: str | None = None
) -> dict:
    with get_connection() as conn:
        with conn.cursor() as cur:
            resolved = _resolve_target(cur, user_id, item_id=item_id, query=query, kind=kind)
            if resolved["status"] != "ok":
                return resolved
            row = resolved["item"]
            tid = row["id"]
            orphaned_tasks: list[str] = []

            if row["kind"] == "goal":
                cur.execute(
                    """
                    UPDATE tasks SET goal_id = NULL, bucket = 'everyday'
                    WHERE goal_id = %s AND user_id = %s AND status = 'open'
                    RETURNING item_id
                    """,
                    (tid, user_id),
                )
                moved_ids = [r["item_id"] for r in cur.fetchall()]
                if moved_ids:
                    cur.execute(
                        "SELECT title FROM items WHERE id = ANY(%s)",
                        (moved_ids,),
                    )
                    orphaned_tasks = [r["title"] for r in cur.fetchall()]

            win_text = f"Completed: {row['title']}"
            cur.execute(
                """
                INSERT INTO completed_wins (user_id, kind, title, win_text)
                VALUES (%s, %s, %s, %s)
                RETURNING id
                """,
                (user_id, row["kind"], row["title"], win_text),
            )
            win_id = cur.fetchone()["id"]

            # Remove heavy item + embedding immediately to keep storage tiny
            cur.execute("DELETE FROM items WHERE id = %s AND user_id = %s", (tid, user_id))
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM tasks WHERE user_id = %s AND status = 'open' AND priority = 'primary'",
                (user_id,),
            )
            primary_left = cur.fetchone()["cnt"]
        conn.commit()

    resp = {
        "status": "completed",
        "win_id": str(win_id),
        "win_text": win_text,
        "primary_left": primary_left,
    }
    if orphaned_tasks:
        resp["moved_to_everyday"] = orphaned_tasks
    if primary_left < LOW_TODAY_MIN_TASKS:
        resp["low_today_prompt"] = (
            f"Today now has {primary_left} primary task(s). Ask owner if they want to promote a secondary task."
        )
    return resp


def _handle_drop(
    user_id: str,
    item_id: str | None = None,
    query: str | None = None,
    kind: str | None = None,
    when: str | None = None,
) -> dict:
    with get_connection() as conn:
        with conn.cursor() as cur:
            if kind == "scheduled_message":
                if item_id:
                    try:
                        sid = UUID(item_id.strip())
                    except ValueError:
                        return {"status": "error", "message": "Invalid schedule id."}
                    cur.execute(
                        "UPDATE scheduled_messages SET status = 'cancelled' WHERE id = %s AND user_id = %s RETURNING message",
                        (sid, user_id),
                    )
                    r = cur.fetchone()
                    conn.commit()
                    return {"status": "cancelled", "title": r["message"]} if r else {"status": "not_found"}
                if query:
                    cur.execute(
                        "UPDATE scheduled_messages SET status = 'cancelled' WHERE user_id = %s AND status = 'pending' AND message ILIKE %s RETURNING message",
                        (user_id, f"%{query.strip()}%"),
                    )
                    rows = cur.fetchall()
                    conn.commit()
                    return {"status": "cancelled", "count": len(rows)} if rows else {"status": "not_found"}

            resolved = _resolve_target(cur, user_id, item_id=item_id, query=query, kind=kind)
            if resolved["status"] != "ok":
                if not kind and query:
                    cur.execute(
                        "UPDATE scheduled_messages SET status = 'cancelled' WHERE user_id = %s AND status = 'pending' AND message ILIKE %s RETURNING message",
                        (user_id, f"%{query.strip()}%"),
                    )
                    sched_rows = cur.fetchall()
                    if sched_rows:
                        conn.commit()
                        return {"status": "cancelled", "kind": "scheduled_message", "count": len(sched_rows)}
                return resolved
            row = resolved["item"]
            tid = row["id"]

            # If dropping from Today specifically, demote to secondary instead of deleting
            if row["kind"] == "task" and when and when.strip().lower() == "today":
                cur.execute("UPDATE tasks SET priority = 'secondary' WHERE item_id = %s", (tid,))
                conn.commit()
                return {
                    "status": "moved_to_secondary",
                    "id": str(tid),
                    "title": row["title"],
                }

            if row["kind"] == "goal":
                cur.execute(
                    "UPDATE tasks SET goal_id = NULL, bucket = 'everyday' WHERE goal_id = %s AND user_id = %s",
                    (tid, user_id),
                )
            cur.execute("DELETE FROM items WHERE id = %s AND user_id = %s", (tid, user_id))
        conn.commit()
    return {"status": "dropped", "title": row["title"], "kind": row["kind"]}


def _handle_split(
    user_id: str,
    item_id: str | None = None,
    query: str | None = None,
    show_steps: bool = True,
) -> dict:
    with get_connection() as conn:
        with conn.cursor() as cur:
            resolved = _resolve_target(cur, user_id, item_id=item_id, query=query, kind="task")
            if resolved["status"] != "ok":
                return resolved
            row = resolved["item"]
            tid = row["id"]

            existing_steps = row["sub_steps"] or []
            if not show_steps and existing_steps:
                # Just return stored sub-steps
                return {
                    "status": "ok",
                    "id": str(tid),
                    "title": row["title"],
                    "sub_steps": existing_steps,
                }

            if existing_steps and show_steps:
                return {
                    "status": "ok",
                    "id": str(tid),
                    "title": row["title"],
                    "tiny_first_step": row["tiny_first_step"] or _default_tiny_first_step(row["title"]),
                    "sub_steps": existing_steps,
                }

            try:
                res = split_task_fast(row["title"], row["summary"], timeout_seconds=2.0)
                tiny, steps = res.tiny_first_step, res.sub_steps
                used_fallback = False
            except Exception:
                tiny, steps = _deterministic_split(row["title"])
                used_fallback = True

            cur.execute(
                """
                UPDATE tasks SET tiny_first_step = %s, sub_steps = %s
                WHERE item_id = %s
                """,
                (tiny, Jsonb(steps), tid),
            )
            cur.execute("UPDATE items SET last_touched_at = NOW() WHERE id = %s", (tid,))
        conn.commit()

    return {
        "status": "split",
        "id": str(tid),
        "title": row["title"],
        "tiny_first_step": tiny,
        "sub_steps": steps,
        "used_fallback": used_fallback,
    }


def _handle_focus(
    user_id: str, item_id: str | None = None, query: str | None = None
) -> dict:
    """Pick the single best task right now (or open a specific task) + tiny 2-min first step."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            if item_id or query:
                resolved = _resolve_target(cur, user_id, item_id=item_id, query=query)
                if resolved["status"] != "ok":
                    return resolved
                row = resolved["item"]
                cur.execute(
                    "UPDATE items SET state = 'active', last_touched_at = NOW() WHERE id = %s",
                    (row["id"],),
                )
                conn.commit()
                tiny = row["tiny_first_step"] or _default_tiny_first_step(row["title"])
                return {
                    "status": "focused",
                    "id": str(row["id"]),
                    "title": row["title"],
                    "kind": row["kind"],
                    "tiny_first_step": tiny,
                }

            cur.execute(
                """
                SELECT i.id, i.title, i.summary, t.priority, t.bucket, t.tiny_first_step,
                       d.due_at AS deadline_due_at
                FROM tasks t
                JOIN items i ON i.id = t.item_id
                LEFT JOIN deadlines d ON d.item_id = t.deadline_id
                WHERE t.user_id = %s AND t.status = 'open'
                ORDER BY (t.priority = 'primary') DESC, d.due_at ASC NULLS LAST, i.created_at ASC
                LIMIT 6
                """,
                (user_id,),
            )
            rows = cur.fetchall()
            if not rows:
                return {
                    "status": "empty",
                    "message": "No open tasks right now. Want to add one?",
                }

            candidates = [
                {
                    "id": str(r["id"]),
                    "title": r["title"],
                    "priority": r["priority"],
                    "tiny_first_step": r["tiny_first_step"] or _default_tiny_first_step(r["title"]),
                    "due": r["deadline_due_at"].isoformat() if r["deadline_due_at"] else None,
                }
                for r in rows
            ]

    time_str = _now_ist().strftime("%Y-%m-%d %H:%M IST")
    try:
        pick = pick_focus_fast(candidates, time_str, timeout_seconds=2.0)
        chosen = next((c for c in candidates if c["id"] == pick.chosen_id), candidates[0])
        return {
            "status": "focused",
            "id": chosen["id"],
            "title": chosen["title"],
            "tiny_first_step": pick.tiny_first_step,
            "why": pick.why,
            "used_fallback": False,
        }
    except Exception:
        top = candidates[0]
        return {
            "status": "focused",
            "id": top["id"],
            "title": top["title"],
            "tiny_first_step": top["tiny_first_step"],
            "why": "Highest priority open task.",
            "used_fallback": True,
        }


def _handle_suggest_today(user_id: str) -> dict:
    snapshot = get_today_snapshot(user_id)
    if not snapshot["low_today"]:
        return {
            "status": "ok",
            "today": snapshot["primary_tasks"],
            "open_deadlines": snapshot["open_deadlines"],
            "missed_deadlines": snapshot["missed_deadlines"],
            "message": f"Today has {snapshot['primary_count']} primary task(s).",
        }

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT i.id, i.title, t.bucket, g.title AS goal_title
                FROM tasks t
                JOIN items i ON i.id = t.item_id
                LEFT JOIN items g ON g.id = t.goal_id
                WHERE t.user_id = %s AND t.status = 'open' AND t.priority = 'secondary'
                ORDER BY i.created_at ASC
                LIMIT 8
                """,
                (user_id,),
            )
            sec_rows = [
                {
                    "id": str(r["id"]),
                    "title": r["title"],
                    "tag": r["goal_title"] or "everyday",
                }
                for r in cur.fetchall()
            ]

    if not sec_rows:
        return {
            "status": "low_today",
            "today": snapshot["primary_tasks"],
            "suggested_promotions": [],
            "message": (
                f"Today has {snapshot['primary_count']} primary task(s) and no secondary tasks left. "
                "Ask owner if they want to add a new task."
            ),
        }

    needed = max(1, LOW_TODAY_MIN_TASKS - snapshot["primary_count"])
    try:
        sugg = suggest_today_fast(
            snapshot["primary_count"], sec_rows, snapshot["open_deadlines"], timeout_seconds=2.0
        )
        picked = [s for s in sec_rows if s["id"] in sugg.suggested_ids] or sec_rows[:needed]
        reason = sugg.reason
        used_fallback = False
    except Exception:
        picked = sec_rows[:needed]
        reason = f"Top waiting secondary tasks to bring Today to at least {LOW_TODAY_MIN_TASKS}."
        used_fallback = True

    return {
        "status": "needs_approval",
        "today": snapshot["primary_tasks"],
        "suggested_promotions": picked,
        "reason": reason,
        "open_deadlines": snapshot["open_deadlines"],
        "missed_deadlines": snapshot["missed_deadlines"],
        "used_fallback": used_fallback,
        "message": "Ask owner to confirm promoting these secondary tasks to Today (primary).",
    }


def _handle_approve_today(
    user_id: str, item_id: str | None = None, query: str | None = None
) -> dict:
    promoted: list[dict] = []
    with get_connection() as conn:
        with conn.cursor() as cur:
            if item_id:
                for part in [p.strip() for p in item_id.split(",") if p.strip()]:
                    res = _resolve_target(cur, user_id, item_id=part, kind="task")
                    if res["status"] == "ok":
                        tid = res["item"]["id"]
                        cur.execute("UPDATE tasks SET priority = 'primary' WHERE item_id = %s", (tid,))
                        promoted.append({"id": str(tid), "title": res["item"]["title"]})
            elif query:
                for part in [p.strip() for p in query.split(",") if p.strip()]:
                    res = _resolve_target(cur, user_id, query=part, kind="task")
                    if res["status"] == "ok":
                        tid = res["item"]["id"]
                        cur.execute("UPDATE tasks SET priority = 'primary' WHERE item_id = %s", (tid,))
                        promoted.append({"id": str(tid), "title": res["item"]["title"]})
                    elif res["status"] == "ambiguous":
                        return res
            else:
                # Auto-promote enough oldest secondary tasks to reach LOW_TODAY_MIN_TASKS primary
                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM tasks WHERE user_id = %s AND status = 'open' AND priority = 'primary'",
                    (user_id,),
                )
                curr = cur.fetchone()["cnt"]
                needed = max(1, LOW_TODAY_MIN_TASKS - curr)
                cur.execute(
                    """
                    SELECT t.item_id, i.title FROM tasks t
                    JOIN items i ON i.id = t.item_id
                    WHERE t.user_id = %s AND t.status = 'open' AND t.priority = 'secondary'
                    ORDER BY i.created_at ASC
                    LIMIT %s
                    """,
                    (user_id, needed),
                )
                for r in cur.fetchall():
                    cur.execute("UPDATE tasks SET priority = 'primary' WHERE item_id = %s", (r["item_id"],))
                    promoted.append({"id": str(r["item_id"]), "title": r["title"]})
        conn.commit()

    snapshot = get_today_snapshot(user_id)
    return {
        "status": "approved",
        "promoted": promoted,
        "today": snapshot["primary_tasks"],
    }


def _handle_set_ping(
    user_id: str,
    item_id: str | None = None,
    query: str | None = None,
    due_at: str | None = None,
    when: str | None = None,
    title: str | None = None,
) -> dict:
    parsed = parse_ist_datetime(due_at or when, default_hour=10, default_minute=0)
    if not parsed:
        return {"status": "needs_info", "message": "Please provide a valid date/time for the ping."}

    with get_connection() as conn:
        with conn.cursor() as cur:
            resolved = _resolve_target(cur, user_id, item_id=item_id, query=query or title)
            if resolved["status"] == "ambiguous":
                return resolved
            if resolved["status"] == "not_found":
                # Standalone one-time ping/reminder -> scheduled_messages (never fails, never a deadline!)
                msg_text = (title or query or "Ping").strip()[:1000]
                cur.execute(
                    """
                    INSERT INTO scheduled_messages (user_id, message, send_at, status)
                    VALUES (%s, %s, %s, 'pending')
                    RETURNING id
                    """,
                    (user_id, msg_text, parsed),
                )
                sid = cur.fetchone()["id"]
                conn.commit()
                when_label = _fmt_ist(parsed)
                return {
                    "status": "scheduled",
                    "kind": "scheduled_message",
                    "id": str(sid),
                    "message": msg_text,
                    "scheduled_for": when_label,
                    "confirmation_text": f"Scheduled Telegram ping for {when_label}: '{msg_text}'.",
                }

            row = resolved["item"]
            tid = row["id"]
            if row["kind"] == "deadline":
                cur.execute("UPDATE deadlines SET ping_at = %s WHERE item_id = %s", (parsed, tid))
            elif row["kind"] == "task":
                cur.execute("UPDATE tasks SET ping_at = %s WHERE item_id = %s", (parsed, tid))
            else:
                cur.execute(
                    "UPDATE items SET next_resurface_at = %s, state = 'active' WHERE id = %s",
                    (parsed, tid),
                )
            cur.execute("UPDATE items SET last_touched_at = NOW() WHERE id = %s", (tid,))
        conn.commit()
    when_label = _fmt_ist(parsed)
    return {
        "status": "ping_set",
        "id": str(tid),
        "title": row["title"],
        "ping_at": parsed.strftime("%Y-%m-%d %H:%M IST"),
        "scheduled_for": when_label,
        "confirmation_text": f"Scheduled Telegram ping for '{row['title']}' at {when_label}.",
    }


def _notify_scheduler() -> None:
    """Refresh in-memory wake timer without introducing circular imports."""
    from app.scheduler_service import trigger_schedule_refresh

    trigger_schedule_refresh()


def execute_plan_action(
    action: str,
    item_id: str | None = None,
    query: str | None = None,
    title: str | None = None,
    kind: str | None = None,
    goal_tag: str | None = None,
    priority: str | None = None,
    due_at: str | None = None,
    when: str | None = None,
    importance: str = "normal",
    size: str = "medium",
    estimated_minutes: int | None = None,
    summary: str | None = None,
    state: str | None = None,
    proposal_id: str | None = None,
    repeat_rule: str | None = None,
) -> dict:
    """Route manage_plan actions cleanly."""
    user_id = get_settings().owner_user_id
    act = (action or "").strip().lower()
    result: dict | None = None

    if act == "add":
        result = _handle_add(
            user_id=user_id,
            title=title or query or "",
            kind=kind or "task",
            goal_tag=goal_tag,
            priority=priority,
            due_at=due_at or when,
            importance=importance,
            size=size,
            estimated_minutes=estimated_minutes,
            summary=summary or "",
            repeat_rule=repeat_rule,
        )
    elif act == "update":
        result = _handle_update(
            user_id=user_id,
            item_id=item_id,
            query=query,
            kind=kind,
            title=title,
            summary=summary,
            priority=priority,
            goal_tag=goal_tag,
            due_at=due_at or when,
            state=state,
            proposal_id=proposal_id,
        )
    elif act == "complete":
        result = _handle_complete(user_id=user_id, item_id=item_id, query=query or title, kind=kind)
    elif act == "drop":
        result = _handle_drop(
            user_id=user_id, item_id=item_id, query=query or title, kind=kind, when=when
        )
    elif act in ("split", "show_substeps"):
        return _handle_split(user_id=user_id, item_id=item_id, query=query or title, show_steps=True)
    elif act in ("focus", "next_step"):
        return _handle_focus(user_id=user_id, item_id=item_id, query=query or title)
    elif act == "suggest_today":
        return _handle_suggest_today(user_id=user_id)
    elif act == "approve_today":
        result = _handle_approve_today(user_id=user_id, item_id=item_id, query=query or title)
    elif act in ("set_ping", "set_reminder"):
        result = _handle_set_ping(
            user_id=user_id, item_id=item_id, query=query, due_at=due_at, when=when, title=title
        )
    else:
        return {
            "status": "error",
            "message": (
                f"Unknown action '{action}'. Use one of: add, update, complete, drop, "
                "split, show_substeps, focus, suggest_today, approve_today, set_ping."
            ),
        }

    _notify_scheduler()
    return result
