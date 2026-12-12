"""MCP tool server for Bingo AI (Phase 4.4: Split read-only plan_assist + single-call preloading)."""

import threading
from typing import Literal
from uuid import UUID
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from psycopg.types.json import Jsonb

from app.ai_clients import update_thread_running_summary
from app.config import get_settings
from app.db import get_connection
from app.planning_service import (
    execute_plan_action,
    execute_plan_assist,
    get_today_snapshot,
)
from app.search_service import hybrid_search
from app.worker import trigger_background_process

STANDING_INSTRUCTIONS = (
    "You are Bingo, the owner's personal Jarvis second brain. "
    "1) Call get_briefing once at the start of a new conversation. It preloads Today's primary tasks, secondary tasks, "
    "suggested promotions, top focus tiny_first_step (show ONLY if asked 'what should I do now?'), deadlines, goals, wins, and personal facts—"
    "reuse that preloaded data instead of making extra tool calls! "
    "2) Call plan_assist (read-only) for live focus, suggest_today, or show_substeps when fresh lookup is needed. "
    "3) Call manage_plan to add/update/complete/drop/split/approve_today/set_ping (use batch when making multiple changes at once). "
    "4) Call capture for raw ideas, brain dumps, tangents, or web research findings (label='research'). "
    "5) Call search before saying 'I don't know'; search already returns full content so only call get_item to wake a dormant item. "
    "6) Call log_session when the owner says 'log this session' or wraps up. "
    "7) Today shows ALL primary tasks (titles only—never show tiny first steps unless asked to focus, and never show sub-steps unless asked). "
    "8) Keep replies concise and natural (supports English, Hinglish, and Hindi)."
)

mcp = FastMCP(
    "Bingo AI",
    instructions=STANDING_INSTRUCTIONS,
    stateless_http=True,
    json_response=True,
    streamable_http_path="/mcp",
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


@mcp.tool(
    description=(
        "Read-only start-of-chat briefing. Call once at the start of a new conversation, or when the owner says: "
        "'good morning', 'what's on my plate', 'what's due', 'briefing', 'catch me up', 'start my day', "
        "'daily summary', 'overview', 'what do I have today', 'what's pending', 'plan for today', "
        "'what did I finish', 'give me an ego boost', 'kya pending hai', 'aaj kya karna hai', 'briefing do', "
        "'status batao', 'subah ka update', 'aaj ka plan', 'kya chal raha hai', 'kaam kya hai', "
        "'aaj ki list', 'kya bacha hai', 'update do', 'kitna complete kiya', "
        "'आज क्या करना है', 'क्या बाकी है', 'मेरा अपडेट'. "
        "Returns personal rules/facts, Today's primary tasks (clean titles only), secondary tasks, preloaded promotion suggestions, "
        "top focus tiny_first_step (show only if asked), deadlines, missed deadlines, active goals, due Dump/Research, wins, and duplicates."
    ),
    annotations=ToolAnnotations(
        title="Get Briefing",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
)
def get_briefing() -> dict:
    """Return the owner's preloaded start-of-chat briefing."""
    settings = get_settings()
    user_id = settings.owner_user_id
    today_info = get_today_snapshot(user_id)

    base_facts: list[dict] = []
    active_goals: list[dict] = []
    resurfaced_items: list[dict] = []
    recent_wins: list[str] = []
    total_wins = 0
    recent_threads: list[dict] = []
    pending_duplicates: list[dict] = []

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT category, key, value FROM base_layer WHERE user_id = %s ORDER BY updated_at DESC LIMIT 12",
                (user_id,),
            )
            base_facts = [
                {"category": r["category"], "key": r["key"], "value": r["value"]}
                for r in cur.fetchall()
            ]

            cur.execute(
                """
                SELECT i.id, i.title, g.description
                FROM goals g
                JOIN items i ON i.id = g.item_id
                WHERE g.user_id = %s AND g.status = 'active'
                ORDER BY i.last_touched_at DESC
                LIMIT 6
                """,
                (user_id,),
            )
            active_goals = [
                {"id": str(r["id"]), "title": r["title"], "description": r["description"]}
                for r in cur.fetchall()
            ]

            cur.execute(
                """
                SELECT id, department, title, summary
                FROM items
                WHERE user_id = %s
                  AND state = 'active'
                  AND department IN ('dump', 'research')
                  AND next_resurface_at IS NOT NULL
                  AND next_resurface_at <= NOW()
                ORDER BY next_resurface_at ASC
                LIMIT 2
                """,
                (user_id,),
            )
            due_rows = cur.fetchall()
            for r in due_rows:
                resurfaced_items.append(
                    {
                        "id": str(r["id"]),
                        "department": r["department"],
                        "title": r["title"],
                        "summary": r["summary"],
                    }
                )
                cur.execute(
                    "UPDATE items SET next_resurface_at = NOW() + INTERVAL '3 days' WHERE id = %s",
                    (r["id"],),
                )

            cur.execute(
                "SELECT COUNT(*) AS cnt FROM completed_wins WHERE user_id = %s",
                (user_id,),
            )
            total_wins = cur.fetchone()["cnt"]
            cur.execute(
                "SELECT win_text FROM completed_wins WHERE user_id = %s ORDER BY completed_at DESC LIMIT 5",
                (user_id,),
            )
            recent_wins = [r["win_text"] for r in cur.fetchall()]

            cur.execute(
                """
                SELECT subject, running_summary FROM threads
                WHERE user_id = %s ORDER BY last_session_at DESC LIMIT 3
                """,
                (user_id,),
            )
            recent_threads = [
                {"subject": r["subject"], "summary": r["running_summary"]}
                for r in cur.fetchall()
            ]

            cur.execute(
                """
                SELECT id, item_a_id, item_b_id, reason FROM duplicate_proposals
                WHERE user_id = %s AND status = 'pending'
                ORDER BY created_at DESC LIMIT 3
                """,
                (user_id,),
            )
            pending_duplicates = [
                {
                    "proposal_id": str(r["id"]),
                    "item_a_id": str(r["item_a_id"]),
                    "item_b_id": str(r["item_b_id"]),
                    "reason": r["reason"],
                }
                for r in cur.fetchall()
            ]
        conn.commit()

    hints: list[str] = []
    if today_info["missed_deadlines"]:
        hints.append(f"{len(today_info['missed_deadlines'])} missed deadline(s)—ask owner to reschedule, complete, or drop.")
    if today_info["low_today_prompt"]:
        hints.append(today_info["low_today_prompt"])
    if pending_duplicates:
        hints.append(f"Ask owner about {len(pending_duplicates)} possible duplicate(s).")
    if resurfaced_items:
        hints.append(f"Check if owner wants to keep, make dormant, or forget {len(resurfaced_items)} resurfaced Dump/Research item(s).")

    return {
        "owner_timezone": "Asia/Kolkata (IST +05:30)",
        "quiet_hours": "None",
        "brief_schedule": "3 times a day",
        "base_layer": base_facts,
        "today_primary_tasks": today_info["primary_tasks"],
        "secondary_tasks": today_info["secondary_tasks"],
        "suggested_promotions": today_info["suggested_promotions"],
        "top_focus_if_asked": today_info["top_focus_if_asked"],
        "open_deadlines": today_info["open_deadlines"],
        "missed_deadlines": today_info["missed_deadlines"],
        "active_goals": active_goals,
        "resurfaced_dump_research": resurfaced_items,
        "completed_wins_total": total_wins,
        "recent_wins": recent_wins,
        "recent_threads": recent_threads,
        "pending_duplicates": pending_duplicates,
        "suggested_next": " ".join(hints) if hints else "Ready to help with Today or capture thoughts.",
    }


@mcp.tool(
    description=(
        "Read-only search before saying 'I don't know'. Call whenever the owner asks about "
        "past memory, ideas, tasks, deadlines, completed wins, or previous chats. "
        "Triggers on English/Hinglish/Hindi phrases like: "
        "'what did I say', 'did I save', 'check memory', 'find', 'look up', 'recall', 'where did I put', "
        "'do I have anything on', 'tell me about', 'what was that', 'search', 'bring up', 'check what I said', "
        "'what did I complete', 'show my wins', 'ego boost', 'kya baat hui thi', 'dhundh', 'pehle kya bola tha', "
        "'memory check kar', 'kya save kiya tha', 'kya likha tha', 'bata na kya tha', 'dekho toh', 'mila kya', "
        "'nikal ke de', 'yaad hai kya', 'check kar', 'kuch tha kya', 'kitna khatam kiya', "
        "'ढूंढो', 'क्या बात हुई थी', 'पहले क्या बोला था', 'याद है क्या'. "
        "Returns full matched details by meaning + exact words (active first, then dormant, wins, inbox, threads)."
    ),
    annotations=ToolAnnotations(
        title="Search Memory",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
)
def search(query: str, include_inactive: bool = False) -> dict:
    """Read-only hybrid search by meaning + exact words (returns full details)."""
    matches = hybrid_search(query, include_inactive=include_inactive, limit=5)
    return {"query": query, "count": len(matches), "matches": matches}


@mcp.tool(
    description=(
        "Read-only planning assistant for choosing what to do now, suggesting Today promotions, or reading sub-steps. "
        "Use action:\n"
        "- 'focus': pick the single best task right now (or named task) and return its tiny 2-min first step.\n"
        "- 'suggest_today': show all primary tasks in Today; if <3, suggest secondary tasks to promote.\n"
        "- 'show_substeps': show hidden sub-steps of a task when the owner explicitly asks.\n"
        "Triggers on English/Hinglish/Hindi phrases like: 'what should I do now', 'next step', 'focus', 'tiny step', "
        "'suggest today', 'what else for today', 'show steps', 'break down steps', 'abhi kya karoon', 'pehla step kya hai', "
        "'chhote steps batao', 'aaj aur kya daalun', 'अभी क्या करूँ', 'पहला स्टेप क्या है'."
    ),
    annotations=ToolAnnotations(
        title="Plan Assist",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
)
def plan_assist(
    action: Literal["focus", "suggest_today", "show_substeps"],
    query: str | None = None,
    item_id: str | None = None,
) -> dict:
    """Read-only planning assistant (focus, suggest_today, show_substeps)."""
    return execute_plan_assist(action=action, item_id=item_id, query=query)


@mcp.tool(
    description=(
        "Read/open one saved item by item_id (wakes dormant items back to active and returns tiny_first_step on tasks). "
        "Triggers on: 'open this', 'show details', 'expand', 'wake up', 'poora dikhao', 'detail batao', 'khol ke dikhao'."
    ),
    annotations=ToolAnnotations(
        title="Get Item",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
)
def get_item(item_id: str) -> dict:
    """Open one full item by ID, wake if dormant/inactive, and include tiny_first_step if task."""
    settings = get_settings()
    try:
        uid = UUID(item_id)
    except ValueError:
        return {"error": "Invalid item_id format."}

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE items
                SET state = 'active', last_touched_at = NOW(),
                    next_resurface_at = CASE
                        WHEN department IN ('dump', 'research') AND next_resurface_at IS NULL
                        THEN NOW() + INTERVAL '3 days'
                        ELSE next_resurface_at
                    END
                WHERE id = %s AND user_id = %s
                RETURNING id, department, kind, title, summary, content, state,
                          tags, labels, metadata
                """,
                (uid, settings.owner_user_id),
            )
            row = cur.fetchone()
            if not row:
                return {"error": "Item not found."}

            extra: dict = {}
            if row["kind"] == "task":
                cur.execute(
                    "SELECT bucket, priority, tiny_first_step, ping_at FROM tasks WHERE item_id = %s",
                    (uid,),
                )
                t_row = cur.fetchone()
                if t_row:
                    extra["bucket"] = t_row["bucket"]
                    extra["priority"] = t_row["priority"]
                    extra["tiny_first_step"] = t_row["tiny_first_step"]
            elif row["kind"] == "deadline":
                cur.execute(
                    "SELECT due_at, status, importance FROM deadlines WHERE item_id = %s",
                    (uid,),
                )
                d_row = cur.fetchone()
                if d_row:
                    extra["due_at"] = d_row["due_at"].isoformat()
                    extra["deadline_status"] = d_row["status"]
                    extra["importance"] = d_row["importance"]
        conn.commit()

    return {
        "id": str(row["id"]),
        "department": row["department"],
        "kind": row["kind"],
        "title": row["title"],
        "summary": row["summary"],
        "content": row["content"],
        "state": row["state"],
        "tags": row["tags"],
        "labels": row["labels"],
        "metadata": row["metadata"],
        **extra,
    }


@mcp.tool(
    description=(
        "Save raw ideas, brain dumps, tangents, info worth keeping, or web research findings (label='research'). "
        "Triggers on English/Hinglish/Hindi phrases like: "
        "'save this', 'remember this', 'brain dump', 'keep in mind', 'log this', 'jot this down', 'store this', "
        "'don't let me forget', 'put this in Bingo', 'new idea', 'thought', 'note this', 'take a note', "
        "'idea hai', 'yaad rakhna', 'likh le', 'save kar', 'dimag mein rakh', 'bingo mein daal', 'capture kar', "
        "'bhoolna mat', 'daal de', 'rakh le', 'soch raha tha', 'likh ke rakh', 'research save kar', "
        "'याद रखना', 'लिख ले', 'सेव कर', 'भूलना मत', 'ध्यान में रखना'. "
        "Saves immediately and sorts in the background."
    ),
    annotations=ToolAnnotations(
        title="Capture Thought",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=False,
        openWorldHint=False,
    ),
)
def capture(text: str, label: str = "dump") -> dict:
    """Save raw input to inbox immediately and kick off background Groq sorting."""
    settings = get_settings()
    tagged_text = text if label == "dump" else f"[{label}] {text}"
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO inbox (user_id, raw_text, source, status)
                VALUES (%s, %s, 'gemini', 'new')
                RETURNING id
                """,
                (settings.owner_user_id, tagged_text),
            )
            row = cur.fetchone()
        conn.commit()

    inbox_id = row["id"]
    trigger_background_process(inbox_id)

    return {
        "status": "saved",
        "inbox_id": str(inbox_id),
        "label": label,
        "message": "Saved.",
    }


@mcp.tool(
    description=(
        "Planner write tool for tasks, Today's primary list, deadlines, goals, plan updates, and rules/facts. "
        "Use action (or pass batch list to combine multiple changes into 1 call):\n"
        "- 'add': add task (goal_tag or 'everyday', priority='primary'|'secondary'), deadline (due_at), goal, or rule/fact/person.\n"
        "- 'update': edit title/plan (saves old core), move deadline date, flip primary<->secondary, set dormant/active, or resolve proposal_id.\n"
        "- 'complete': mark task/deadline/goal finished (saves 1-line Completed Win).\n"
        "- 'drop': cancel item, or move task out of Today to secondary (when='today').\n"
        "- 'split': break a big task into sub-steps + tiny first step.\n"
        "- 'approve_today': promote secondary tasks into Today (primary).\n"
        "- 'set_ping': schedule a follow-up ping/bring-back date.\n"
        "Triggers on English/Hinglish/Hindi: 'add task', 'new deadline', 'create goal', 'make primary', 'make secondary', "
        "'add to today', 'I finished', 'mark done', 'completed', 'break this down', 'move deadline', 'change plan', "
        "'make dormant', 'ping me at', 'approve today', 'kaam add kar', 'aaj mein daal', 'primary bana de', "
        "'secondary kar de', 'ho gaya', 'khatam kiya', 'deadline aage badhao', 'dormant kar de', 'plan badal gaya', "
        "'aaj ki list approve kar', 'bata dena', 'ping kar dena', 'याद दिला देना', 'हो गया'."
    ),
    annotations=ToolAnnotations(
        title="Manage Plan",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=False,
        openWorldHint=False,
    ),
)
def manage_plan(
    action: Literal[
        "add",
        "update",
        "complete",
        "drop",
        "split",
        "approve_today",
        "set_ping",
    ],
    query: str | None = None,
    item_id: str | None = None,
    title: str | None = None,
    kind: Literal["task", "deadline", "goal", "rule", "fact", "person"] | None = None,
    goal_tag: str | None = None,
    priority: Literal["primary", "secondary"] | None = None,
    due_at: str | None = None,
    when: str | None = None,
    importance: Literal["low", "normal", "high", "critical"] = "normal",
    size: Literal["tiny", "small", "medium", "large"] = "medium",
    estimated_minutes: int | None = None,
    summary: str | None = None,
    state: Literal["active", "dormant"] | None = None,
    proposal_id: str | None = None,
    batch: list[dict] | None = None,
) -> dict:
    """Execute one or batched planning/progress write actions."""
    return execute_plan_action(
        action=action,
        item_id=item_id,
        query=query,
        title=title,
        kind=kind,
        goal_tag=goal_tag,
        priority=priority,
        due_at=due_at,
        when=when,
        importance=importance,
        size=size,
        estimated_minutes=estimated_minutes,
        summary=summary,
        state=state,
        proposal_id=proposal_id,
        batch=batch,
    )


def _update_thread_bg(thread_id: UUID, subject: str, prev_summary: str, new_summary: str) -> None:
    try:
        merged = update_thread_running_summary(subject, prev_summary, new_summary)
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE threads SET running_summary = %s, last_session_at = NOW() WHERE id = %s",
                    (merged, thread_id),
                )
            conn.commit()
    except Exception:
        pass


@mcp.tool(
    description=(
        "Save a short recap when the owner wraps up or ends the current chat. "
        "Triggers on English/Hinglish/Hindi phrases like: 'log this session', 'wrap up', 'save this chat', 'end session', "
        "'summarize this chat', 'close chat', 'store recap', 'session save kar', 'chat log kar', 'aaj ki baat save kar', "
        "'summary bana de', 'session khatam', 'baat khatam', 'इस चैट को सेव करो', 'सारांश बनाओ'."
    ),
    annotations=ToolAnnotations(
        title="Log Session",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=False,
        openWorldHint=False,
    ),
)
def log_session(
    title: str,
    key_points: list[str],
    decisions: list[str] | None = None,
    open_items: list[str] | None = None,
    subject: str = "",
) -> dict:
    """Save a conversation recap and link/update its subject thread."""
    settings = get_settings()
    clean_subject = (subject or title).strip()[:120]
    decisions_list = decisions or []
    open_list = open_items or []
    summary_text = "; ".join(key_points[:5])[:800]

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, running_summary FROM threads
                WHERE user_id = %s AND LOWER(subject) = LOWER(%s)
                LIMIT 1
                """,
                (settings.owner_user_id, clean_subject),
            )
            t_row = cur.fetchone()
            if t_row:
                thread_id = t_row["id"]
                prev_summary = t_row["running_summary"]
                cur.execute(
                    "UPDATE threads SET last_session_at = NOW() WHERE id = %s",
                    (thread_id,),
                )
            else:
                prev_summary = ""
                cur.execute(
                    """
                    INSERT INTO threads (user_id, subject, running_summary)
                    VALUES (%s, %s, %s)
                    RETURNING id
                    """,
                    (settings.owner_user_id, clean_subject, summary_text),
                )
                thread_id = cur.fetchone()["id"]

            cur.execute(
                """
                INSERT INTO sessions (
                    user_id, thread_id, title, summary, key_points, decisions, open_items, status
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'closed')
                RETURNING id
                """,
                (
                    settings.owner_user_id,
                    thread_id,
                    title[:160],
                    summary_text,
                    Jsonb(key_points),
                    Jsonb(decisions_list),
                    Jsonb(open_list),
                ),
            )
            session_id = cur.fetchone()["id"]
        conn.commit()

    if prev_summary and settings.groq_api_key:
        threading.Thread(
            target=_update_thread_bg,
            args=(thread_id, clean_subject, prev_summary, summary_text),
            daemon=True,
        ).start()

    return {
        "status": "logged",
        "session_id": str(session_id),
        "thread_id": str(thread_id),
        "subject": clean_subject,
        "message": "Session logged.",
    }
