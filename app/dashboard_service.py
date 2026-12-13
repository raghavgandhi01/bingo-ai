"""Dashboard data & direct-edit service for Bingo AI."""

import threading
from uuid import UUID
from psycopg.types.json import Jsonb

from app.config import get_settings
from app.db import get_connection
from app.planning_service import (
    IST,
    _default_tiny_first_step,
    _embed_item_background,
    _record_plan_version,
    _resolve_goal,
    execute_plan_action,
    parse_ist_datetime,
)


def get_full_dashboard_data() -> dict:
    """Return all items, structured fields, links, wins, history, and base_layer."""
    user_id = get_settings().owner_user_id
    with get_connection() as conn:
        with conn.cursor() as cur:
            # Flag past-due open deadlines as missed
            cur.execute(
                "UPDATE deadlines SET status = 'missed' WHERE user_id = %s AND status = 'open' AND due_at < NOW()",
                (user_id,),
            )

            cur.execute(
                """
                SELECT i.id, i.department, i.kind, i.title, i.summary, i.content, i.state,
                       i.tags, i.labels, i.created_at, i.last_touched_at, i.next_resurface_at,
                       t.goal_id AS task_goal_id, t.deadline_id AS task_deadline_id,
                       t.bucket AS task_bucket, t.priority AS task_priority,
                       t.tiny_first_step, t.sub_steps, t.ping_at AS task_ping_at,
                       d.due_at AS deadline_due_at, d.status AS deadline_status,
                       d.importance AS deadline_importance, d.ping_at AS deadline_ping_at,
                       g.description AS goal_description, g.status AS goal_status
                FROM items i
                LEFT JOIN tasks t ON t.item_id = i.id
                LEFT JOIN deadlines d ON d.item_id = i.id
                LEFT JOIN goals g ON g.item_id = i.id
                WHERE i.user_id = %s
                ORDER BY i.last_touched_at DESC
                """,
                (user_id,),
            )
            raw_items = cur.fetchall()

            goal_titles = {
                str(r["id"]): r["title"] for r in raw_items if r["kind"] == "goal"
            }

            items = []
            for r in raw_items:
                due_iso = (
                    r["deadline_due_at"].astimezone(IST).strftime("%Y-%m-%d %H:%M")
                    if r["deadline_due_at"]
                    else None
                )
                due_date_only = (
                    r["deadline_due_at"].astimezone(IST).date()
                    if r["deadline_due_at"]
                    else None
                )
                is_due_today = bool(
                    due_date_only
                    and due_date_only == parse_ist_datetime("today").date()
                )
                items.append(
                    {
                        "id": str(r["id"]),
                        "department": r["department"],
                        "kind": r["kind"],
                        "title": r["title"],
                        "summary": r["summary"],
                        "content": r["content"],
                        "state": r["state"],
                        "tags": r["tags"] or [],
                        "labels": r["labels"] or [],
                        "created_at": r["created_at"].astimezone(IST).strftime("%Y-%m-%d %H:%M"),
                        "last_touched_at": r["last_touched_at"].astimezone(IST).strftime("%Y-%m-%d %H:%M"),
                        "goal_id": str(r["task_goal_id"]) if r["task_goal_id"] else None,
                        "goal_title": goal_titles.get(str(r["task_goal_id"])) if r["task_goal_id"] else None,
                        "deadline_id": str(r["task_deadline_id"]) if r["task_deadline_id"] else None,
                        "bucket": r["task_bucket"],
                        "priority": r["task_priority"],
                        "tiny_first_step": r["tiny_first_step"] or "",
                        "sub_steps": r["sub_steps"] or [],
                        "due_at": due_iso,
                        "is_due_today": is_due_today,
                        "deadline_status": r["deadline_status"],
                        "importance": r["deadline_importance"],
                        "goal_description": r["goal_description"],
                    }
                )

            cur.execute(
                """
                SELECT id, from_item_id, to_item_id, reason
                FROM links
                WHERE user_id = %s
                ORDER BY created_at DESC
                """,
                (user_id,),
            )
            links = [
                {
                    "id": str(r["id"]),
                    "from_item_id": str(r["from_item_id"]),
                    "to_item_id": str(r["to_item_id"]),
                    "reason": r["reason"],
                }
                for r in cur.fetchall()
            ]

            cur.execute(
                """
                SELECT id, kind, title, win_text, completed_at
                FROM completed_wins
                WHERE user_id = %s
                ORDER BY completed_at DESC
                LIMIT 50
                """,
                (user_id,),
            )
            wins = [
                {
                    "id": str(r["id"]),
                    "kind": r["kind"],
                    "title": r["title"],
                    "win_text": r["win_text"],
                    "completed_at": r["completed_at"].astimezone(IST).strftime("%Y-%m-%d %H:%M"),
                }
                for r in cur.fetchall()
            ]

            cur.execute(
                """
                SELECT id, kind, title, summary_line, archived_at
                FROM history
                WHERE user_id = %s
                ORDER BY archived_at DESC
                LIMIT 50
                """,
                (user_id,),
            )
            history = [
                {
                    "id": str(r["id"]),
                    "kind": r["kind"],
                    "title": r["title"],
                    "summary_line": r["summary_line"],
                    "archived_at": r["archived_at"].astimezone(IST).strftime("%Y-%m-%d %H:%M"),
                }
                for r in cur.fetchall()
            ]

            cur.execute(
                """
                SELECT id, category, key, value
                FROM base_layer
                WHERE user_id = %s
                ORDER BY updated_at DESC
                """,
                (user_id,),
            )
            base_layer = [
                {
                    "id": str(r["id"]),
                    "category": r["category"],
                    "key": r["key"],
                    "value": r["value"],
                }
                for r in cur.fetchall()
            ]
        conn.commit()

    return {
        "items": items,
        "links": links,
        "wins": wins,
        "history": history,
        "base_layer": base_layer,
    }


def create_dashboard_item(payload: dict) -> dict:
    """Create a task, deadline, goal, research, or dump item directly from the dashboard."""
    user_id = get_settings().owner_user_id
    kind = (payload.get("kind") or "task").strip().lower()
    title = (payload.get("title") or "").strip()
    if not title:
        return {"status": "error", "message": "Title is required."}

    if kind in ("task", "deadline", "goal", "rule", "fact", "person"):
        return execute_plan_action(
            action="add",
            kind=kind,
            title=title,
            summary=payload.get("summary") or "",
            goal_tag=payload.get("goal_tag"),
            priority=payload.get("priority") or "secondary",
            due_at=payload.get("due_at"),
            importance=payload.get("importance") or "normal",
        )

    dept = "research" if kind == "research" else "dump"
    item_kind = "finding" if dept == "research" else "idea"
    labels = payload.get("labels") or [dept]
    content = payload.get("content") or payload.get("summary") or title
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO items (
                    user_id, department, kind, title, summary, content, state, labels,
                    next_resurface_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, 'active', %s, NOW() + INTERVAL '3 days')
                RETURNING id
                """,
                (user_id, dept, item_kind, title[:160], (payload.get("summary") or title)[:600], content, labels),
            )
            new_id = cur.fetchone()["id"]
        conn.commit()
    threading.Thread(
        target=_embed_item_background,
        args=(new_id, f"{title}\n{payload.get('summary') or content}"),
        daemon=True,
    ).start()
    from app.scheduler_service import trigger_schedule_refresh

    trigger_schedule_refresh()
    return {"status": "added", "id": str(new_id), "kind": item_kind, "department": dept}


def update_dashboard_item(item_id: UUID, payload: dict) -> dict:
    """Update any field, tag, priority, due date, state, or sub-steps directly."""
    user_id = get_settings().owner_user_id
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, department, kind, title, summary, content, state, labels FROM items WHERE id = %s AND user_id = %s",
                (item_id, user_id),
            )
            row = cur.fetchone()
            if not row:
                return {"status": "not_found"}

            new_title = (payload.get("title") or row["title"]).strip()[:160]
            new_summary = payload.get("summary") if payload.get("summary") is not None else row["summary"]
            new_content = payload.get("content") if payload.get("content") is not None else row["content"]
            new_state = "active" if payload.get("state") == "active" else row["state"]
            new_labels = payload.get("labels") if isinstance(payload.get("labels"), list) else row["labels"]

            if row["kind"] in ("goal", "task") and (new_title != row["title"] or new_summary != row["summary"]):
                _record_plan_version(cur, user_id, item_id, f"{row['title']} — {row['summary']}", "Edited in dashboard")

            cur.execute(
                """
                UPDATE items
                SET title = %s, summary = %s, content = %s, state = %s, labels = %s, last_touched_at = NOW()
                WHERE id = %s AND user_id = %s
                """,
                (new_title, new_summary, new_content, new_state, new_labels, item_id, user_id),
            )

            if row["kind"] == "goal":
                cur.execute("UPDATE goals SET description = %s WHERE item_id = %s", (new_summary, item_id))
            elif row["kind"] == "deadline":
                imp = payload.get("importance") if payload.get("importance") in ("low", "normal", "high", "critical") else None
                if payload.get("due_at"):
                    parsed = parse_ist_datetime(payload["due_at"])
                    if not parsed:
                        conn.rollback()
                        return {
                            "status": "error",
                            "message": "Could not understand that due date/time. Try YYYY-MM-DD HH:MM or 'tomorrow'.",
                        }
                    cur.execute(
                        "UPDATE deadlines SET due_at = %s, importance = COALESCE(%s, importance), status = 'open' WHERE item_id = %s",
                        (parsed, imp, item_id),
                    )
                elif imp:
                    cur.execute(
                        "UPDATE deadlines SET importance = %s WHERE item_id = %s",
                        (imp, item_id),
                    )
            elif row["kind"] == "task":
                cur.execute("SELECT priority, goal_id, bucket, tiny_first_step, sub_steps FROM tasks WHERE item_id = %s", (item_id,))
                t = cur.fetchone()
                if t:
                    prio = payload.get("priority") if payload.get("priority") in ("primary", "secondary") else t["priority"]
                    gid, bucket = t["goal_id"], t["bucket"]
                    if "goal_tag" in payload:
                        gid, bucket, _, _ = _resolve_goal(cur, user_id, payload.get("goal_tag"))
                    tiny = payload.get("tiny_first_step") if payload.get("tiny_first_step") is not None else t["tiny_first_step"]
                    steps = payload.get("sub_steps") if isinstance(payload.get("sub_steps"), list) else t["sub_steps"]
                    cur.execute(
                        """
                        UPDATE tasks
                        SET priority = %s, goal_id = %s, bucket = %s,
                            tiny_first_step = %s, sub_steps = %s
                        WHERE item_id = %s
                        """,
                        (prio, gid, bucket, tiny or _default_tiny_first_step(new_title), Jsonb(steps), item_id),
                    )
        conn.commit()
    threading.Thread(
        target=_embed_item_background,
        args=(item_id, f"{new_title}\n{new_summary}"),
        daemon=True,
    ).start()
    from app.scheduler_service import trigger_schedule_refresh

    trigger_schedule_refresh()
    return {"status": "updated", "id": str(item_id)}


def add_item_link(from_id: UUID, to_id: UUID, reason: str = "relates_to") -> dict:
    """Connect two items in the links table (used by both List and 3D Mind Map)."""
    user_id = get_settings().owner_user_id
    if from_id == to_id:
        return {"status": "error", "message": "Cannot link an item to itself."}
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO links (user_id, from_item_id, to_item_id, reason)
                VALUES (%s, %s, %s, %s)
                RETURNING id
                """,
                (user_id, from_id, to_id, (reason or "relates_to")[:60]),
            )
            link_id = cur.fetchone()["id"]
        conn.commit()
    return {"status": "linked", "id": str(link_id)}


def delete_item_link(link_id: UUID) -> dict:
    """Remove a connection from the links table."""
    user_id = get_settings().owner_user_id
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM links WHERE id = %s AND user_id = %s", (link_id, user_id))
        conn.commit()
    return {"status": "deleted"}
