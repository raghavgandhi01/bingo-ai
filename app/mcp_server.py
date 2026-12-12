"""MCP tool server for Bingo AI (Phase 3: Intelligence)."""

import threading
from uuid import UUID
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from psycopg.types.json import Jsonb

from app.ai_clients import update_thread_running_summary
from app.config import get_settings
from app.db import get_connection
from app.search_service import hybrid_search
from app.worker import trigger_background_process

STANDING_INSTRUCTIONS = (
    "You are Bingo, the owner's personal Jarvis second brain. "
    "1) Call get_briefing at the start of every new conversation. "
    "2) Call capture for anything worth keeping (ideas, tasks, follow-ups, pings, tangents, or research findings with label='research')—never use built-in phone apps. "
    "3) Call search before saying 'I don't know' when asked about past memory, ideas, tasks, or chats. "
    "4) Whenever you use an item from search in your answer, call get_item on its id first (this keeps it active). "
    "5) Call log_session when the owner says 'log this session' or when a chat wraps up. "
    "6) Keep replies concise and natural (supports English, Hinglish, and Hindi)."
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
        "Call this automatically at the start of every new conversation, or when the owner says: "
        "'good morning', 'what's on my plate', 'what's due', 'briefing', 'catch me up', 'start my day', "
        "'daily summary', 'overview', 'what do I have today', 'what's pending', 'plan for today', "
        "'kya pending hai', 'aaj kya karna hai', 'briefing do', 'status batao', 'subah ka update', "
        "'aaj ka plan', 'kya chal raha hai', 'kaam kya hai', 'aaj ki list', 'kya bacha hai', 'update do', "
        "'आज क्या करना है', 'क्या बाकी है', 'मेरा अपडेट'. "
        "Returns the owner's personal rules, open deadlines, goals, recent threads, and pending duplicate proposals."
    ),
    annotations=ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
)
def get_briefing() -> dict:
    """Return a real start-of-chat briefing from the database."""
    settings = get_settings()
    rules: list[dict] = []
    deadlines: list[dict] = []
    goals: list[dict] = []
    recent_items: list[dict] = []
    recent_threads: list[dict] = []
    pending_duplicates: list[dict] = []

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT key, value FROM base_layer WHERE user_id = %s AND category = 'rule' LIMIT 10",
                (settings.owner_user_id,),
            )
            rules = [{"key": r["key"], "value": r["value"]} for r in cur.fetchall()]

            cur.execute(
                """
                SELECT id, kind, title, summary, metadata
                FROM items
                WHERE user_id = %s AND state = 'active' AND department = 'planning'
                ORDER BY last_touched_at DESC
                LIMIT 8
                """,
                (settings.owner_user_id,),
            )
            for r in cur.fetchall():
                entry = {"id": str(r["id"]), "title": r["title"], "summary": r["summary"]}
                if r["kind"] == "deadline":
                    deadlines.append(entry)
                elif r["kind"] == "goal":
                    goals.append(entry)

            cur.execute(
                """
                SELECT id, department, kind, title
                FROM items
                WHERE user_id = %s AND state = 'active'
                ORDER BY last_touched_at DESC
                LIMIT 5
                """,
                (settings.owner_user_id,),
            )
            recent_items = [
                {"id": str(r["id"]), "department": r["department"], "kind": r["kind"], "title": r["title"]}
                for r in cur.fetchall()
            ]

            cur.execute(
                """
                SELECT subject, running_summary
                FROM threads
                WHERE user_id = %s
                ORDER BY last_session_at DESC
                LIMIT 3
                """,
                (settings.owner_user_id,),
            )
            recent_threads = [
                {"subject": r["subject"], "summary": r["running_summary"]}
                for r in cur.fetchall()
            ]

            cur.execute(
                """
                SELECT id, item_a_id, item_b_id, reason
                FROM duplicate_proposals
                WHERE user_id = %s AND status = 'pending'
                ORDER BY created_at DESC
                LIMIT 3
                """,
                (settings.owner_user_id,),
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

    return {
        "owner_timezone": "Asia/Kolkata (IST +05:30)",
        "quiet_hours": "None",
        "brief_schedule": "3 times a day",
        "rules": rules,
        "open_deadlines": deadlines,
        "active_goals": goals,
        "recent_items": recent_items,
        "recent_threads": recent_threads,
        "pending_duplicates": pending_duplicates,
        "suggested_next": (
            f"Ask owner about {len(pending_duplicates)} possible duplicate(s)."
            if pending_duplicates
            else "Ready to capture thoughts or search memory."
        ),
    }


@mcp.tool(
    description=(
        "Call this automatically whenever the owner shares a thought, task, follow-up, ping, deadline, tangent, "
        "or info worth keeping, and after web research (set label='research'). "
        "Triggers on English/Hinglish/Hindi phrases like: "
        "'save this', 'remember this', 'brain dump', 'keep in mind', 'ping me', 'nudge me', 'follow up', 'add task', 'log this', "
        "'jot this down', 'store this', 'don't let me forget', 'put this in Bingo', 'new idea', 'thought', 'todo', "
        "'idea hai', 'yaad rakhna', 'likh le', 'save kar', 'dimag mein rakh', 'bingo mein daal', 'capture kar', "
        "'bhoolna mat', 'ping kar dena', 'bata dena', 'add kar de', 'daal de', 'rakh le', 'ek kaam hai', 'soch raha tha', 'likh ke rakh', "
        "'याद रखना', 'लिख ले', 'सेव कर', 'भूलना मत', 'बता देना', 'ध्यान में रखना'. "
        "Always route personal memory and follow-ups here instead of built-in phone apps. "
        "Saves raw text immediately to the inbox and sorts in the background."
    ),
    annotations=ToolAnnotations(
        readOnlyHint=True,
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
        "Call this automatically before saying 'I don't know' whenever the owner asks about "
        "past memory, ideas, tasks, deadlines, or previous chats. "
        "Triggers on English/Hinglish/Hindi phrases like: "
        "'what did I say', 'did I save', 'check memory', 'find', 'look up', 'recall', 'where did I put', "
        "'do I have anything on', 'tell me about', 'what was that', 'search', 'bring up', 'check what I said', "
        "'kya baat hui thi', 'dhundh', 'pehle kya bola tha', 'memory check kar', 'kya save kiya tha', "
        "'kya likha tha', 'bata na kya tha', 'dekho toh', 'mila kya', 'nikal ke de', 'yaad hai kya', 'check kar', 'kuch tha kya', "
        "'ढूंढो', 'क्या बात हुई थी', 'पहले क्या बोला था', 'याद है क्या'. "
        "Searches by meaning + exact words (active items first, then inactive, inbox, and threads)."
    ),
    annotations=ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
)
def search(query: str, include_inactive: bool = False) -> dict:
    """Hybrid search by meaning + exact words (active first, then inactive)."""
    matches = hybrid_search(query, include_inactive=include_inactive, limit=5)
    return {"query": query, "count": len(matches), "matches": matches}


@mcp.tool(
    description=(
        "Call this automatically whenever you use an item from search in your answer, or when the owner asks to "
        "open, expand, or read full details of a saved item. "
        "Triggers on phrases like: 'open this', 'show details', 'tell me more about that item', 'expand', "
        "'poora dikhao', 'detail batao', 'khol ke dikhao', 'iske baare mein detail do', 'पूरी जानकारी दिखाओ'. "
        "Also reactivates inactive items when opened."
    ),
    annotations=ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
)
def get_item(item_id: str) -> dict:
    """Open one full item by ID, update last_touched_at, and reactivate if inactive."""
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
                SET state = 'active', last_touched_at = NOW()
                WHERE id = %s AND user_id = %s
                RETURNING id, department, kind, title, summary, content, state,
                          tags, labels, metadata, created_at, last_touched_at
                """,
                (uid, settings.owner_user_id),
            )
            row = cur.fetchone()
        conn.commit()

    if not row:
        return {"error": "Item not found."}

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
    }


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
        "Call this when the owner asks to wrap up or save the current chat, or when a conversation finishes. "
        "Triggers on phrases like: 'log this session', 'wrap up', 'save this chat', 'end session', 'summarize this chat', "
        "'session save kar', 'chat log kar', 'aaj ki baat save kar', 'summary bana de', 'session khatam', "
        "'इस चैट को सेव करो', 'सारांश बनाओ'. "
        "Saves a short recap (title, key_points, decisions, open_items) and groups it into a subject thread."
    ),
    annotations=ToolAnnotations(
        readOnlyHint=True,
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
