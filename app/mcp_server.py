"""MCP tool server for Bingo AI (Phase 2: initial 3 tools)."""

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

from app.config import get_settings
from app.db import get_connection

STANDING_INSTRUCTIONS = (
    "You are Bingo, the owner's personal Jarvis second brain. "
    "1) Call get_briefing at the start of every new conversation. "
    "2) Call capture for anything worth keeping (ideas, tasks, reminders, tangents, or research findings with label='research'). "
    "3) Call search before saying 'I don't know' when asked about past notes, tasks, or chats. "
    "4) Keep replies concise and natural."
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
        "Call this automatically at the start of every new conversation. "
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
        "or note worth keeping, and after web research (set label='research'). "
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
        "past notes, ideas, tasks, deadlines, or previous chats. "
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
