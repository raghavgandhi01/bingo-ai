"""Background inbox worker, duplicate detector, and idle session closer (Phase 4)."""

import re
import threading
from datetime import datetime, timedelta, timezone
from uuid import UUID
from psycopg.types.json import Jsonb

from app.ai_clients import (
    ClassifiedInboxItem,
    classify_inbox_item,
    embed_text,
    interpret_telegram_message,
)
from app.config import get_settings
from app.db import get_connection
from app.planning_service import (
    IST,
    _auto_split_background,
    _default_tiny_first_step,
    _resolve_goal,
    execute_plan_action,
    parse_ist_datetime,
)


def _vector_literal(vec: list[float] | None) -> str | None:
    if not vec:
        return None
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


def _fallback_dump_item(raw_text: str, error_msg: str) -> ClassifiedInboxItem:
    """Fallback when Groq output fails validation: put in dump and flag it."""
    clean = raw_text.strip()
    title = (clean[:77] + "...") if len(clean) > 80 else (clean or "Captured entry")
    return ClassifiedInboxItem(
        department="dump",
        kind="idea",
        title=title,
        summary=clean[:400],
        tags=["needs_review"],
        labels=["dump"],
        due_date=None,
        people=[],
        goal_hint=None,
    )


def _check_duplicates(
    conn, user_id: str, new_item_id: UUID, vec_str: str | None
) -> None:
    """Propose merges for very similar items (>= 0.85 cosine similarity); never auto-merge."""
    if not vec_str:
        return
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, title, 1 - (embedding <=> %s::vector) AS similarity
            FROM items
            WHERE user_id = %s
              AND id <> %s
              AND embedding IS NOT NULL
              AND (1 - (embedding <=> %s::vector)) >= 0.85
            ORDER BY similarity DESC
            LIMIT 3
            """,
            (vec_str, user_id, new_item_id, vec_str),
        )
        matches = cur.fetchall()
        for match in matches:
            cur.execute(
                """
                INSERT INTO duplicate_proposals (
                    user_id, item_a_id, item_b_id, similarity, reason, status
                )
                VALUES (%s, %s, %s, %s, %s, 'pending')
                """,
                (
                    user_id,
                    new_item_id,
                    match["id"],
                    float(match["similarity"]),
                    f"High meaning similarity with '{match['title']}'",
                ),
            )


_CMD_RE = re.compile(
    r"^(?:please\s+)?(?:mark\s+)?(?:done|finish(?:ed)?|complete(?:d)?|delete|remove|drop|cancel|move|reschedule|snooze|ho gaya|khatam|hata de|band kar)"
    r"(?:\s+(?:it|this|that|kar|de|karo))?[.!?]*$",
    re.I,
)


def _looks_like_command(raw_text: str) -> bool:
    """Return True if a short Telegram text is an unclear command pronoun/verb, never a note."""
    clean = " ".join((raw_text or "").strip().split())
    return bool(_CMD_RE.match(clean))


def _resolve_replied_item(user_id: str, reply_to_message_id: int | None) -> dict | None:
    if not reply_to_message_id:
        return None
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT i.id, i.kind, i.title
                    FROM sent_notifications sn
                    JOIN items i ON i.id = sn.item_id
                    WHERE sn.user_id = %s AND sn.telegram_message_id = %s AND sn.item_id IS NOT NULL
                    ORDER BY sn.sent_at DESC
                    LIMIT 1
                    """,
                    (user_id, reply_to_message_id),
                )
                r = cur.fetchone()
                if r:
                    return {"id": str(r["id"]), "kind": r["kind"], "title": r["title"]}
    except Exception:
        pass
    return None


def _try_execute_telegram_actions(
    user_id: str, raw_text: str, reply_to_message_id: int | None = None
) -> tuple[str, str | None]:
    """Handle Telegram replies/commands cleanly: returns ('handled'|'clarify'|'capture', msg)."""
    replied_item = _resolve_replied_item(user_id, reply_to_message_id)
    clean_lower = " ".join(raw_text.strip().lower().split()).strip(".!?")

    # Fast deterministic path when replying directly to a specific bot item message
    if replied_item:
        if clean_lower in ("done", "finish", "finished", "complete", "completed", "ho gaya", "mark done"):
            res = execute_plan_action(action="complete", item_id=replied_item["id"])
            if res.get("status") == "completed":
                return "handled", None
        elif clean_lower in ("delete", "delete it", "drop", "drop it", "remove", "remove it", "hata de"):
            res = execute_plan_action(action="drop", item_id=replied_item["id"])
            if res.get("status") in ("dropped", "moved_to_secondary"):
                return "handled", None
        elif clean_lower in ("snooze", "snooze it"):
            target_at = datetime.now(IST) + timedelta(hours=1)
            with get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO scheduled_messages (user_id, message, send_at, status, item_id)
                        VALUES (%s, %s, %s, 'pending', %s)
                        """,
                        (user_id, f"Snoozed: {replied_item['title']}", target_at, UUID(replied_item["id"])),
                    )
                conn.commit()
            return "handled", f"Snoozed '{replied_item['title']}' to {target_at.strftime('%a, %b %d, %Y at %I:%M %p IST')}."
        elif replied_item["kind"] == "deadline":
            parsed_dt = parse_ist_datetime(raw_text)
            if parsed_dt:
                res = execute_plan_action(action="update", item_id=replied_item["id"], due_at=raw_text)
                if res.get("status") == "updated":
                    return "handled", res.get("confirmation_text")
        elif replied_item["kind"] == "task":
            parsed_dt = parse_ist_datetime(raw_text, default_hour=10, default_minute=0)
            if parsed_dt:
                res = execute_plan_action(action="set_ping", item_id=replied_item["id"], due_at=raw_text)
                if res.get("status") in ("ping_set", "scheduled"):
                    return "handled", res.get("confirmation_text")

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT message_preview FROM sent_notifications WHERE user_id = %s ORDER BY sent_at DESC LIMIT 3",
                    (user_id,),
                )
                recent_alerts = [r["message_preview"] for r in cur.fetchall()]

                cur.execute(
                    """
                    SELECT i.id, i.kind, i.title, t.priority, d.due_at
                    FROM items i
                    LEFT JOIN tasks t ON t.item_id = i.id
                    LEFT JOIN deadlines d ON d.item_id = i.id
                    WHERE i.user_id = %s AND i.state = 'active'
                    ORDER BY i.last_touched_at DESC
                    LIMIT 25
                    """,
                    (user_id,),
                )
                active_items = [
                    {
                        "id": str(r["id"]),
                        "kind": r["kind"],
                        "title": r["title"],
                        "priority": r["priority"],
                        "due_at": r["due_at"].astimezone(IST).strftime("%Y-%m-%d %H:%M IST") if r["due_at"] else None,
                    }
                    for r in cur.fetchall()
                ]

        now_str = datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")
        intent = interpret_telegram_message(
            raw_text, recent_alerts, active_items, now_str, replied_item=replied_item
        )
        if intent.mode == "clarify":
            return "clarify", "Which one?"
        if intent.mode != "action" or not intent.actions:
            if _looks_like_command(raw_text):
                return "clarify", "Which one?"
            return "capture", None

        executed = False
        ambiguous_titles: list[str] = []
        confirms: list[str] = []
        for act in intent.actions:
            target_id = act.item_id or (replied_item["id"] if replied_item else None)
            res = execute_plan_action(
                action=act.action,
                item_id=target_id,
                query=act.query,
                kind=act.kind,
                title=act.title,
                due_at=act.due_at,
                when=act.when,
                priority=act.priority,
            )
            st = res.get("status")
            if st == "ambiguous":
                ambiguous_titles.extend(m["title"] for m in res.get("matches", []))
            elif st not in ("error", "not_found", "needs_info"):
                executed = True
                if res.get("confirmation_text"):
                    confirms.append(res["confirmation_text"])

        if executed:
            return "handled", ("\n".join(confirms) if confirms else None)
        if ambiguous_titles:
            opts = "\n".join(f"- {t}" for t in ambiguous_titles[:4])
            return "clarify", f"Which one?\n{opts}"
        if _looks_like_command(raw_text) or intent.mode == "action":
            return "clarify", "Which one?"
        return "capture", None
    except Exception:
        if _looks_like_command(raw_text):
            return "clarify", "Which one?"
        return "capture", None


def process_inbox_item(inbox_id: UUID) -> bool:
    """Process one inbox row: handle Telegram replies/actions cleanly or classify & save new item."""
    settings = get_settings()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, user_id, raw_text, source, status, reply_to_message_id
                FROM inbox
                WHERE id = %s AND user_id = %s
                """,
                (inbox_id, settings.owner_user_id),
            )
            row = cur.fetchone()
        if not row or row["status"] != "new":
            return False

    raw_text = row["raw_text"]
    user_id = row["user_id"]

    if row.get("source") == "telegram":
        outcome, reply_msg = _try_execute_telegram_actions(
            user_id, raw_text, row.get("reply_to_message_id")
        )
        if outcome in ("handled", "clarify"):
            if reply_msg and settings.telegram_owner_chat_id.strip():
                from app.notifier import get_sender

                get_sender().send(settings.telegram_owner_chat_id.strip(), reply_msg)
            with get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE inbox SET status = 'processed', processed_at = NOW(), error_message = %s WHERE id = %s",
                        (f"telegram_{outcome}", inbox_id),
                    )
                conn.commit()
            from app.scheduler_service import trigger_schedule_refresh

            trigger_schedule_refresh()
            return True
    validation_error: str | None = None

    try:
        classified = classify_inbox_item(raw_text)
    except Exception as exc:
        validation_error = str(exc)
        classified = _fallback_dump_item(raw_text, validation_error)

    embed_input = f"{classified.title}\n{classified.summary}\n{raw_text}"
    vec = embed_text(embed_input)
    vec_str = _vector_literal(vec)

    # Ensure single item with overlapping labels when appropriate (never two copies)
    labels = list(dict.fromkeys(classified.labels))
    if classified.department in ("dump", "research") and classified.department not in labels:
        labels.append(classified.department)

    resurface_at = (
        datetime.now(timezone.utc) + timedelta(days=3)
        if classified.department in ("dump", "research") or any(l in ("dump", "research") for l in labels)
        else None
    )

    metadata: dict = {}
    if classified.due_date:
        metadata["due_date"] = classified.due_date
    if classified.people:
        metadata["people"] = classified.people
    if classified.goal_hint:
        metadata["goal_hint"] = classified.goal_hint
    if validation_error:
        metadata["needs_review"] = True
        metadata["validation_error"] = validation_error[:300]

    parsed_due = parse_ist_datetime(classified.due_date)

    # Save standalone time reminders/pings into scheduled_messages (never a deadline or fake task)
    if classified.kind == "reminder" and parsed_due:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO scheduled_messages (user_id, message, send_at, status)
                    VALUES (%s, %s, %s, 'pending')
                    """,
                    (user_id, classified.title, parsed_due),
                )
                cur.execute(
                    "UPDATE inbox SET status = 'processed', processed_at = NOW() WHERE id = %s",
                    (inbox_id,),
                )
            conn.commit()
        from app.scheduler_service import trigger_schedule_refresh

        trigger_schedule_refresh()
        return True

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO items (
                    user_id, department, kind, title, summary, content,
                    tags, labels, embedding, next_resurface_at, metadata
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::vector, %s, %s)
                RETURNING id
                """,
                (
                    user_id,
                    classified.department,
                    classified.kind,
                    classified.title,
                    classified.summary,
                    raw_text,
                    classified.tags,
                    labels,
                    vec_str,
                    resurface_at,
                    Jsonb(metadata),
                ),
            )
            new_item_id = cur.fetchone()["id"]

            # Safety net: populate structured planning tables even if captured passively via `capture`
            if classified.kind == "deadline" and parsed_due:
                cur.execute(
                    """
                    INSERT INTO deadlines (user_id, item_id, due_at, status, importance)
                    VALUES (%s, %s, %s, 'open', 'normal')
                    ON CONFLICT (item_id) DO NOTHING
                    """,
                    (user_id, new_item_id, parsed_due),
                )
            elif classified.kind == "goal":
                cur.execute(
                    """
                    INSERT INTO goals (user_id, item_id, description, status)
                    VALUES (%s, %s, %s, 'active')
                    ON CONFLICT (item_id) DO NOTHING
                    """,
                    (user_id, new_item_id, classified.summary),
                )
            elif classified.kind in ("task", "reminder"):
                goal_id, bucket, _, _ = _resolve_goal(cur, user_id, classified.goal_hint)
                est = classified.estimated_minutes
                sz = "large" if est and est > 30 else "medium"
                cur.execute(
                    """
                    INSERT INTO tasks (
                        user_id, item_id, goal_id, bucket, priority, status, size,
                        estimated_minutes, tiny_first_step, ping_at
                    )
                    VALUES (%s, %s, %s, %s, %s, 'open', %s, %s, %s, %s)
                    ON CONFLICT (item_id) DO NOTHING
                    """,
                    (
                        user_id,
                        new_item_id,
                        goal_id,
                        bucket,
                        classified.priority,
                        sz,
                        est,
                        _default_tiny_first_step(classified.title),
                        parsed_due if classified.kind == "reminder" else None,
                    ),
                )

            # Enrich base_layer with any extracted facts, rules, or people
            for fact in classified.base_facts:
                cur.execute(
                    """
                    INSERT INTO base_layer (user_id, category, key, value)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (user_id, category, key)
                    DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
                    """,
                    (user_id, fact.category, fact.key, fact.value),
                )

            _check_duplicates(conn, user_id, new_item_id, vec_str)

            cur.execute(
                """
                UPDATE inbox
                SET status = 'processed', item_id = %s, processed_at = NOW(),
                    error_message = %s
                WHERE id = %s
                """,
                (new_item_id, validation_error[:300] if validation_error else None, inbox_id),
            )
        conn.commit()

    from app.scheduler_service import trigger_schedule_refresh

    trigger_schedule_refresh()
    if classified.kind == "task" and classified.estimated_minutes and classified.estimated_minutes > 30:
        threading.Thread(
            target=_auto_split_background,
            args=(new_item_id, classified.title, classified.summary),
            daemon=True,
        ).start()

    return True


def trigger_background_process(inbox_id: UUID) -> None:
    """Fire-and-forget background thread so capture replies immediately."""
    t = threading.Thread(
        target=_safe_process_inbox,
        args=(inbox_id,),
        daemon=True,
    )
    t.start()


def _safe_process_inbox(inbox_id: UUID) -> None:
    try:
        process_inbox_item(inbox_id)
    except Exception as exc:
        try:
            settings = get_settings()
            with get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE inbox SET status = 'failed', error_message = %s
                        WHERE id = %s AND user_id = %s
                        """,
                        (str(exc)[:300], inbox_id, settings.owner_user_id),
                    )
                conn.commit()
        except Exception:
            pass


def close_idle_sessions(idle_minutes: int = 30) -> int:
    """Close sessions idle for >30 minutes and build a fallback summary if none arrived."""
    settings = get_settings()
    closed = 0
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, title, summary, created_at, last_activity_at
                FROM sessions
                WHERE user_id = %s
                  AND status = 'open'
                  AND last_activity_at < NOW() - (%s || ' minutes')::interval
                """,
                (settings.owner_user_id, str(idle_minutes)),
            )
            stale = cur.fetchall()
            for sess in stale:
                summary = sess["summary"]
                title = sess["title"]
                if not summary:
                    cur.execute(
                        """
                        SELECT raw_text FROM inbox
                        WHERE user_id = %s AND created_at BETWEEN %s AND %s
                        ORDER BY created_at ASC
                        LIMIT 10
                        """,
                        (settings.owner_user_id, sess["created_at"], sess["last_activity_at"]),
                    )
                    captured = [r["raw_text"][:100] for r in cur.fetchall()]
                    summary = (
                        "Auto-closed after 30m idle. Captured: " + "; ".join(captured)
                        if captured
                        else "Auto-closed after 30m idle with no captured items."
                    )
                if not title:
                    title = "Session " + sess["created_at"].strftime("%Y-%m-%d %H:%M")
                cur.execute(
                    """
                    UPDATE sessions
                    SET status = 'closed', title = %s, summary = %s
                    WHERE id = %s
                    """,
                    (title, summary[:1000], sess["id"]),
                )
                closed += 1
        conn.commit()
    return closed
