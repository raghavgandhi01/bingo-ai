"""Hybrid search (meaning + exact words, active first, then inactive & inbox)."""

from app.ai_clients import embed_text
from app.config import get_settings
from app.db import get_connection
from app.worker import _vector_literal


def hybrid_search(query: str, include_inactive: bool = False, limit: int = 5) -> list[dict]:
    """Search active items first by meaning + exact words, then inactive if needed."""
    settings = get_settings()
    clean_q = query.strip()
    pattern = f"%{clean_q}%"
    vec = embed_text(clean_q)
    vec_str = _vector_literal(vec)

    def _query_state(cur, state: str) -> list[dict]:
        if vec_str:
            cur.execute(
                """
                SELECT id, department, kind, title, summary, state, last_touched_at,
                       CASE WHEN title ILIKE %s OR summary ILIKE %s OR content ILIKE %s
                            THEN 0.25 ELSE 0.0 END
                       + COALESCE(1 - (embedding <=> %s::vector), 0.0) AS score
                FROM items
                WHERE user_id = %s
                  AND state = %s
                  AND (
                    title ILIKE %s OR summary ILIKE %s OR content ILIKE %s
                    OR (embedding IS NOT NULL AND (1 - (embedding <=> %s::vector)) >= 0.45)
                  )
                ORDER BY score DESC, last_touched_at DESC
                LIMIT %s
                """,
                (
                    pattern, pattern, pattern, vec_str,
                    settings.owner_user_id, state,
                    pattern, pattern, pattern, vec_str,
                    limit,
                ),
            )
        else:
            cur.execute(
                """
                SELECT id, department, kind, title, summary, state, last_touched_at,
                       1.0 AS score
                FROM items
                WHERE user_id = %s
                  AND state = %s
                  AND (title ILIKE %s OR summary ILIKE %s OR content ILIKE %s)
                ORDER BY last_touched_at DESC
                LIMIT %s
                """,
                (settings.owner_user_id, state, pattern, pattern, pattern, limit),
            )
        return [
            {
                "id": str(r["id"]),
                "source": "items",
                "department": r["department"],
                "kind": r["kind"],
                "title": r["title"],
                "summary": r["summary"],
                "state": r["state"],
                "score": round(float(r["score"]), 3),
            }
            for r in cur.fetchall()
        ]

    results: list[dict] = []
    with get_connection() as conn:
        with conn.cursor() as cur:
            # 1. Active items first (Locked Decision 3)
            results = _query_state(cur, "active")

            # 2. Inactive items only if nothing strong matched in active (or requested)
            if not results or include_inactive:
                inactive_hits = _query_state(cur, "inactive")
                seen = {r["id"] for r in results}
                for hit in inactive_hits:
                    if hit["id"] not in seen and len(results) < limit:
                        results.append(hit)

            # 3. Any brand-new unprocessed inbox items
            if len(results) < limit:
                cur.execute(
                    """
                    SELECT id, raw_text, status, created_at
                    FROM inbox
                    WHERE user_id = %s AND status = 'new' AND raw_text ILIKE %s
                    ORDER BY created_at DESC
                    LIMIT %s
                    """,
                    (settings.owner_user_id, pattern, limit - len(results)),
                )
                for r in cur.fetchall():
                    results.append(
                        {
                            "id": str(r["id"]),
                            "source": "inbox",
                            "text": r["raw_text"],
                            "status": r["status"],
                        }
                    )

            # 4. Also check recent matching threads if still room
            if len(results) < limit:
                cur.execute(
                    """
                    SELECT id, subject, running_summary, last_session_at
                    FROM threads
                    WHERE user_id = %s AND (subject ILIKE %s OR running_summary ILIKE %s)
                    ORDER BY last_session_at DESC
                    LIMIT %s
                    """,
                    (settings.owner_user_id, pattern, pattern, limit - len(results)),
                )
                for r in cur.fetchall():
                    results.append(
                        {
                            "id": str(r["id"]),
                            "source": "thread",
                            "subject": r["subject"],
                            "summary": r["running_summary"],
                        }
                    )

    return results
