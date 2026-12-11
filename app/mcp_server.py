"""MCP tool server for Bingo AI (Phase 2: initial 3 tools)."""

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

from app.config import get_settings
from app.db import get_connection

STANDING_INSTRUCTIONS = (
    "You are Bingo, the owner's personal Jarvis second brain. "
    "1) Call get_briefing at the start of every new conversation. "
    "2) Call capture for anything worth keeping (ideas, tasks, reminders, tangents, or research findings with label='research')—never use Android Notes/Keep/Tasks. "
    "3) Call search before saying 'I don't know' when asked about past memory, ideas, tasks, or chats. "
    "4) Keep replies concise and natural (supports English, Hinglish, and Hindi)."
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
        "Returns the owner's personal rules, open deadlines, goals, Today's list, and relevant context."
    ),
    annotations=ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
)
def get_briefing() -> dict:
    """Return a short start-of-chat briefing (fixed placeholder in Phase 2)."""
    return {
        "owner_timezone": "Asia/Kolkata (IST +05:30)",
        "quiet_hours": "None",
        "brief_schedule": "3 times a day",
        "open_deadlines": [],
        "active_goals": [],
        "today": [],
        "note": "Phase 2 briefing active. Memory capture and search are online.",
        "suggested_next": "Ready to capture thoughts or search your saved notes.",
    }


@mcp.tool(
    description=(
        "Call this automatically whenever the owner shares a thought, task, reminder, deadline, tangent, "
        "or info worth keeping, and after web research (set label='research'). "
        "Triggers on English/Hinglish/Hindi phrases like: "
        "'save this', 'remember this', 'brain dump', 'keep in mind', 'remind me', 'add task', 'log this', "
        "'jot this down', 'store this', 'don't let me forget', 'put this in Bingo', 'new idea', 'thought', 'todo', "
        "'idea hai', 'yaad rakhna', 'likh le', 'save kar', 'dimag mein rakh', 'bingo mein daal', 'capture kar', "
        "'bhoolna mat', 'yaad dila dena', 'add kar de', 'daal de', 'rakh le', 'ek kaam hai', 'soch raha tha', 'likh ke rakh', "
        "'याद रखना', 'लिख ले', 'सेव कर', 'भूलना मत', 'याद दिला देना'. "
        "Use this INSTEAD of Google Tasks, Google Keep, or Google Calendar—never suggest connecting those apps. "
        "Saves raw text immediately to the inbox; sorting happens later."
    ),
    annotations=ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=False,
        openWorldHint=False,
    ),
)
def capture(text: str, label: str = "dump") -> dict:
    """Save raw input to the inbox table immediately and return its id."""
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
    return {
        "status": "saved",
        "inbox_id": str(row["id"]),
        "label": label,
        "message": "Saved.",
    }


@mcp.tool(
    description=(
        "Call this automatically before saying 'I don't know' whenever the owner asks about "
        "past memory, ideas, tasks, deadlines, or previous chats. "
        "Triggers on English/Hinglish/Hindi phrases like: "
        "'what did I say', 'did I save', 'check memory', 'find', 'look up', 'recall', 'where did I put', "
        "'do I have anything on', 'tell me about', 'what was that', 'search', 'bring up', 'remind me what I said', "
        "'kya baat hui thi', 'dhundh', 'pehle kya bola tha', 'memory check kar', 'kya save kiya tha', "
        "'kya likha tha', 'bata na kya tha', 'dekho toh', 'mila kya', 'nikal ke de', 'yaad hai kya', 'check kar', 'kuch tha kya', "
        "'ढूंढो', 'क्या बात हुई थी', 'पहले क्या बोला था', 'याद है क्या'. "
        "Finds items by exact words (active items first, then inactive and inbox)."
    ),
    annotations=ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
)
def search(query: str, include_inactive: bool = False) -> dict:
    """Simple exact-word search across items (active first) and inbox."""
    settings = get_settings()
    pattern = f"%{query.strip()}%"
    matches: list[dict] = []

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, department, kind, title, summary, state, created_at
                FROM items
                WHERE user_id = %s
                  AND state = 'active'
                  AND (title ILIKE %s OR summary ILIKE %s OR content ILIKE %s)
                ORDER BY last_touched_at DESC
                LIMIT 5
                """,
                (settings.owner_user_id, pattern, pattern, pattern),
            )
            for row in cur.fetchall():
                matches.append(
                    {
                        "id": str(row["id"]),
                        "source": "items",
                        "department": row["department"],
                        "kind": row["kind"],
                        "title": row["title"],
                        "summary": row["summary"],
                        "state": row["state"],
                    }
                )

            if not matches and include_inactive:
                cur.execute(
                    """
                    SELECT id, department, kind, title, summary, state, created_at
                    FROM items
                    WHERE user_id = %s
                      AND state = 'inactive'
                      AND (title ILIKE %s OR summary ILIKE %s OR content ILIKE %s)
                    ORDER BY last_touched_at DESC
                    LIMIT 5
                    """,
                    (settings.owner_user_id, pattern, pattern, pattern),
                )
                for row in cur.fetchall():
                    matches.append(
                        {
                            "id": str(row["id"]),
                            "source": "items",
                            "department": row["department"],
                            "kind": row["kind"],
                            "title": row["title"],
                            "summary": row["summary"],
                            "state": row["state"],
                        }
                    )

            if len(matches) < 5:
                cur.execute(
                    """
                    SELECT id, raw_text, status, created_at
                    FROM inbox
                    WHERE user_id = %s AND raw_text ILIKE %s
                    ORDER BY created_at DESC
                    LIMIT %s
                    """,
                    (settings.owner_user_id, pattern, 5 - len(matches)),
                )
                for row in cur.fetchall():
                    matches.append(
                        {
                            "id": str(row["id"]),
                            "source": "inbox",
                            "text": row["raw_text"],
                            "status": row["status"],
                        }
                    )

    return {"query": query, "count": len(matches), "matches": matches}
