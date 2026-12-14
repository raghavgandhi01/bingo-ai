"""MCP tool server for Bingo AI (Phase 4: Planning, Progress, and Intelligence)."""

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
from app.planning_service import execute_plan_action, get_full_overview, get_today_snapshot
from app.search_service import hybrid_search
from app.worker import trigger_background_process

STANDING_INSTRUCTIONS = (
    "You are Bingo, the owner's personal Jarvis second brain. "
    "1) Call get_briefing for TODAY ONLY (today's primary tasks + deadlines due today + missed deadlines + rules/wins). Do NOT mix future deadlines or goals into Today unless asked. "
    "2) Call full_overview when the owner wants the big picture of ALL THREE together: Today, Goals, and Deadlines (keep general/secondary tasks separate unless asked). "
    "3) Call manage_plan for tasks, Today's primary list, deadlines, goals, scheduled messages, focusing on next step, checking off/moving items, or personal rules/facts. "
    "   IMPORTANT: When the owner says 'ping me / send me / remind me / message me on Telegram at [time]', ALWAYS use kind='scheduled_message' (never kind='deadline'). "
    "   When changing daily briefing times, save title='brief_times' with summary='HH:MM, ...' (never kind='deadline'). "
    "   Whenever ANY schedule, ping, or deadline is added or moved, ALWAYS confirm back the exact date and time in IST from scheduled_for/confirmation_text. "
    "4) Call capture for raw ideas, brain dumps, tangents, or web research findings (set label='research'). "
    "5) Call search before saying 'I don't know' when asked about past memory, secondary tasks, wins, or chats. "
    "6) Whenever you use an item from search in your answer, call get_item on its id first. "
    "7) Call log_session when the owner says 'log this session' or when a chat wraps up. "
    "8) Today shows ALL primary task titles cleanly (show tiny first step only on focus/get_item, and sub-steps only when asked). "
    "9) Keep replies concise and natural (supports English, Hinglish, and Hindi)."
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
        "Harmless Today-only briefing helper. Call at the start of a chat or whenever the owner asks specifically about TODAY: "
        "'good morning', 'what's on today', 'today's tasks', 'just today', 'what's due today', 'what's on my plate today', "
        "'briefing', 'start my day', 'daily brief', 'plan for today', 'what do I have today', 'what did I finish', 'give me an ego boost', "
        "'aaj kya karna hai', 'aaj ki list', 'aaj ke tasks', 'sirf aaj ka batao', 'briefing do', 'subah ka update', "
        "'aaj ka plan', 'kya pending hai aaj', 'kitna complete kiya', "
        "'आज क्या करना है', 'आज की लिस्ट', 'सिर्फ आज का बताओ', 'मेरा अपडेट'. "
        "Returns ONLY Today (primary tasks + deadlines literally due today + missed deadlines), personal rules/facts, "
        "1-2 due Dump/Research items, and recent wins—kept strictly separate from Goals, future Deadlines, and secondary tasks."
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
    """Return the owner's Today-focused start-of-chat briefing."""
    settings = get_settings()
    user_id = settings.owner_user_id
    today_info = get_today_snapshot(user_id)

    base_facts: list[dict] = []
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

            # Cyclic Dump/Research items touched within the past 10 days due on their 3-day cycle
            cur.execute(
                """
                SELECT id, department, title, summary
                FROM items
                WHERE user_id = %s
                  AND state = 'active'
                  AND department IN ('dump', 'research')
                  AND last_touched_at >= NOW() - INTERVAL '10 days'
                  AND next_resurface_at IS NOT NULL
                  AND next_resurface_at <= NOW()
                ORDER BY next_resurface_at ASC
                LIMIT 5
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
                "SELECT win_text FROM completed_wins WHERE user_id = %s ORDER BY completed_at DESC LIMIT 3",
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
        hints.append(f"Check if owner wants to follow up on or drop {len(resurfaced_items)} resurfaced Dump/Research item(s).")

    return {
        "owner_timezone": "Asia/Kolkata (IST +05:30)",
        "quiet_hours": "None",
        "brief_schedule": "3 times a day (09:00, 14:00, 20:30 IST)",
        "base_layer": base_facts,
        "today_primary_tasks": today_info["primary_tasks"],
        "deadlines_due_today": today_info["deadlines_due_today"],
        "deadlines_under_48h": today_info["deadlines_under_48h"],
        "missed_deadlines": today_info["missed_deadlines"],
        "resurfaced_dump_research": resurfaced_items,
        "completed_wins_total": total_wins,
        "recent_wins": recent_wins,
        "recent_threads": recent_threads,
        "pending_duplicates": pending_duplicates,
        "suggested_next": " ".join(hints) if hints else "Ready to help with Today or capture thoughts.",
    }


@mcp.tool(
    description=(
        "Harmless big-picture viewer: call whenever the owner asks to view ALL THREE together (Today, Goals, and Deadlines) "
        "instead of just Today. Triggers on English/Hinglish/Hindi phrases like: "
        "'full overview', 'overview', 'big picture', 'show everything', 'today goals and deadlines', 'goals and deadlines', "
        "'all my goals and deadlines', 'complete picture', 'everything pending', 'show all three', "
        "'poora overview do', 'sab kuch dikhao', 'today goals aur deadlines batao', 'saare goals aur deadlines', "
        "'poora plan batao', 'kya chal raha hai overall', 'status batao poora', "
        "'पूरा ओवरव्यू', 'सब कुछ दिखाओ', 'सारे गोल्स और डेडलाइन्स'. "
        "Returns three distinct sections: 1) Today, 2) Goals, 3) Deadlines (general/secondary tasks are kept separate unless asked)."
    ),
    annotations=ToolAnnotations(
        title="Full Overview",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
)
def full_overview() -> dict:
    """Return the 3 distinct big-picture sections: Today, Goals, and Deadlines."""
    settings = get_settings()
    return get_full_overview(settings.owner_user_id)


@mcp.tool(
    description=(
        "Harmless personal-memory helper: use automatically whenever the owner shares a raw idea, brain dump, tangent, "
        "info worth keeping, or web research findings (set label='research'). "
        "Triggers on English/Hinglish/Hindi phrases like: "
        "'save this', 'remember this', 'brain dump', 'keep in mind', 'log this', 'jot this down', 'store this', "
        "'don't let me forget', 'put this in Bingo', 'new idea', 'thought', 'note this', 'take a note', "
        "'idea hai', 'yaad rakhna', 'likh le', 'save kar', 'dimag mein rakh', 'bingo mein daal', 'capture kar', "
        "'bhoolna mat', 'daal de', 'rakh le', 'soch raha tha', 'likh ke rakh', 'research save kar', "
        "'याद रखना', 'लिख ले', 'सेव कर', 'भूलना मत', 'ध्यान में रखना'. "
        "Quietly organizes personal thoughts and research in Bingo memory (with a 3-day cycle on Dump/Research)."
    ),
    annotations=ToolAnnotations(
        title="Capture Memory",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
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
        "Call this automatically before saying 'I don't know' whenever the owner asks about "
        "past memory, ideas, tasks, deadlines, completed wins, or previous chats. "
        "Triggers on English/Hinglish/Hindi phrases like: "
        "'what did I say', 'did I save', 'check memory', 'find', 'look up', 'recall', 'where did I put', "
        "'do I have anything on', 'tell me about', 'what was that', 'search', 'bring up', 'check what I said', "
        "'what did I complete', 'show my wins', 'ego boost', 'kya baat hui thi', 'dhundh', 'pehle kya bola tha', "
        "'memory check kar', 'kya save kiya tha', 'kya likha tha', 'bata na kya tha', 'dekho toh', 'mila kya', "
        "'nikal ke de', 'yaad hai kya', 'check kar', 'kuch tha kya', 'kitna khatam kiya', "
        "'secondary tasks', 'show secondary tasks', 'other tasks', 'baaki kaam', 'secondary dikhao', "
        "'ढूंढो', 'क्या बात हुई थी', 'पहले क्या बोला था', 'याद है क्या'. "
        "Searches by meaning + exact words (active items, secondary tasks, completed wins, inbox, and threads)."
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
    """Hybrid search by meaning + exact words (active items, secondary tasks, history & wins)."""
    matches = hybrid_search(query, include_inactive=include_inactive, limit=15)
    return {"query": query, "count": len(matches), "matches": matches}


@mcp.tool(
    description=(
        "Call this automatically whenever you use an item from search in your answer, or when the owner asks to "
        "open, expand, or view full details of one specific saved item or task (shows tiny first step on tasks). "
        "Triggers on phrases like: 'open this', 'show details', 'tell me more about that item', 'expand', 'view task', "
        "'poora dikhao', 'detail batao', 'khol ke dikhao', 'iske baare mein detail do', 'पूरी जानकारी दिखाओ'."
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
    """Open one full item by ID (items, completed_wins, history, base_layer) with links and sub-steps."""
    settings = get_settings()
    try:
        uid = UUID(item_id.strip())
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
                # Fallback lookup for search results from completed_wins / history / base_layer
                cur.execute(
                    "SELECT id, kind, title, win_text, completed_at FROM completed_wins WHERE id = %s AND user_id = %s",
                    (uid, settings.owner_user_id),
                )
                w = cur.fetchone()
                if w:
                    return {
                        "id": str(w["id"]),
                        "source": "completed_wins",
                        "kind": w["kind"],
                        "title": w["title"],
                        "win_text": w["win_text"],
                        "completed_at": w["completed_at"].isoformat(),
                    }
                cur.execute(
                    "SELECT id, kind, title, summary_line, archived_at FROM history WHERE id = %s AND user_id = %s",
                    (uid, settings.owner_user_id),
                )
                h = cur.fetchone()
                if h:
                    return {
                        "id": str(h["id"]),
                        "source": "history",
                        "kind": h["kind"],
                        "title": h["title"],
                        "summary": h["summary_line"],
                        "archived_at": h["archived_at"].isoformat(),
                    }
                cur.execute(
                    "SELECT id, category, key, value FROM base_layer WHERE id = %s AND user_id = %s",
                    (uid, settings.owner_user_id),
                )
                b = cur.fetchone()
                if b:
                    return {
                        "id": str(b["id"]),
                        "source": "base_layer",
                        "category": b["category"],
                        "key": b["key"],
                        "value": b["value"],
                    }
                return {"error": "Item not found."}

            extra: dict = {}
            if row["kind"] == "task":
                cur.execute(
                    """
                    SELECT t.bucket, t.priority, t.tiny_first_step, t.sub_steps, t.ping_at,
                           g.title AS goal_title
                    FROM tasks t
                    LEFT JOIN items g ON g.id = t.goal_id
                    WHERE t.item_id = %s
                    """,
                    (uid,),
                )
                t_row = cur.fetchone()
                if t_row:
                    extra["bucket"] = t_row["bucket"]
                    extra["priority"] = t_row["priority"]
                    extra["goal_tag"] = t_row["goal_title"] or "everyday"
                    extra["tiny_first_step"] = t_row["tiny_first_step"]
                    extra["sub_steps"] = t_row["sub_steps"] or []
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

            cur.execute(
                """
                SELECT i.id, i.kind, i.title, l.reason
                FROM links l
                JOIN items i ON i.id = CASE WHEN l.from_item_id = %s THEN l.to_item_id ELSE l.from_item_id END
                WHERE l.user_id = %s AND (l.from_item_id = %s OR l.to_item_id = %s)
                """,
                (uid, settings.owner_user_id, uid, uid),
            )
            links_rows = [
                {"id": str(r["id"]), "kind": r["kind"], "title": r["title"], "reason": r["reason"]}
                for r in cur.fetchall()
            ]
            if links_rows:
                extra["linked_items"] = links_rows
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
        "Harmless personal planner helper for tasks, Today's primary list, deadlines, goals, scheduled Telegram messages, plan updates, and personal rules/facts. "
        "Use action:\n"
        "- 'add': add a task (goal_tag or 'everyday', priority='primary'|'secondary'), deadline (hard due_at), goal, scheduled_message (Telegram send_at/due_at, optional repeat_rule='daily'|'weekly', never becomes a missed deadline), or rule/fact/person (use title='brief_times' for repeating daily briefing hours).\n"
        "- 'update': refresh title/plan (keeps old core), adjust deadline date, switch primary<->secondary, or resolve proposal_id.\n"
        "- 'complete': finish a task/deadline/goal and keep a 1-line Completed Win.\n"
        "- 'drop': remove/delete an entry cleanly without adding a Win, cancel a scheduled_message, or move a task out of Today to secondary (when='today').\n"
        "- 'split' / 'show_substeps': organize a big task into steps or view hidden sub-steps when asked.\n"
        "- 'focus': pick the single best task right now (or named task) and view its tiny 2-min first step.\n"
        "- 'suggest_today': view all primary tasks in Today; if <2 (only 0 or 1 task), suggest secondary tasks to promote.\n"
        "- 'approve_today': promote approved secondary tasks into Today (primary).\n"
        "- 'set_ping': schedule a Telegram follow-up ping/message at due_at/when (creates a scheduled_message if standalone).\n"
        "Always repeat back the exact scheduled date and time in IST when a schedule is saved. "
        "Triggers on English/Hinglish/Hindi phrases like: 'add task', 'new deadline', 'create goal', 'send me at', 'message me at', "
        "'ping me at', 'schedule message', 'daily briefing time', 'make primary', "
        "'make secondary', 'add to today', 'what should I do now', 'next step', 'focus', 'tiny step', "
        "'I finished', 'mark done', 'completed', 'break this down', 'show steps', 'move deadline', 'change plan', "
        "'delete item', 'remove this', 'suggest today', 'approve today', "
        "'kaam add kar', 'aaj mein daal', 'primary bana de', 'secondary kar de', 'ho gaya', 'khatam kiya', "
        "'abhi kya karoon', 'pehla step kya hai', 'chhote steps batao', 'deadline aage badhao', 'hata de', "
        "'plan badal gaya', 'aaj ki list approve kar', 'bata dena', 'ping kar dena', 'याद दिला देना', 'हो गया', 'अभी क्या करूँ'."
    ),
    annotations=ToolAnnotations(
        title="Manage Plan",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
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
        "show_substeps",
        "focus",
        "suggest_today",
        "approve_today",
        "set_ping",
    ],
    query: str | None = None,
    item_id: str | None = None,
    title: str | None = None,
    kind: Literal["task", "deadline", "goal", "scheduled_message", "rule", "fact", "person"] | None = None,
    goal_tag: str | None = None,
    priority: Literal["primary", "secondary"] | None = None,
    due_at: str | None = None,
    when: str | None = None,
    importance: Literal["low", "normal", "high", "critical"] = "normal",
    size: Literal["tiny", "small", "medium", "large"] = "medium",
    estimated_minutes: int | None = None,
    summary: str | None = None,
    state: Literal["active"] | None = None,
    proposal_id: str | None = None,
    repeat_rule: Literal["daily", "weekly"] | None = None,
) -> dict:
    """Execute one of the 10 planning/progress actions."""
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
        repeat_rule=repeat_rule,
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
        "Harmless recap helper: call when the owner wraps up or finishes the current chat. "
        "Triggers on English/Hinglish/Hindi phrases like: 'log this session', 'wrap up', 'save this chat', 'end session', "
        "'summarize this chat', 'close chat', 'store recap', 'session save kar', 'chat log kar', 'aaj ki baat save kar', "
        "'summary bana de', 'session khatam', 'baat khatam', 'इस चैट को सेव करो', 'सारांश बनाओ'. "
        "Records a short summary (title, key_points, decisions, open_items) under a subject thread."
    ),
    annotations=ToolAnnotations(
        title="Log Session",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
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
