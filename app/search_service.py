"""Hybrid search (meaning + exact words, active first, then dormant/wins/inbox/threads)."""

from app.ai_clients import embed_text
from app.config import get_settings
from app.db import get_connection


def _vector_literal(vec: list[float] | None) -> str | None:
    if not vec:
        return None
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


def hybrid_search(query: str, include_inactive: bool = False, limit: int = 5) -> list[dict]:
    """Search active items first by meaning + exact words, then dormant/wins/inbox."""
    settings = get_settings()
    clean_q = query.strip()
    pattern = f"%{clean_q}%"
    vec = embed_text(clean_q)
    vec_str = _vector_literal(vec)

    def _query_states(cur, states: tuple[str, ...]) -> list[dict]:
        if vec_str:
            cur.execute(
                """
                SELECT i.id, i.department, i.kind, i.title, i.summary, i.content, i.state, i.last_touched_at,
                       t.tiny_first_step, t.priority AS task_priority,
                       CASE WHEN i.title ILIKE %s OR i.summary ILIKE %s OR i.content ILIKE %s
                            THEN 0.25 ELSE 0.0 END
                       + COALESCE(1 - (i.embedding <=> %s::vector), 0.0) AS score
                FROM items i
                LEFT JOIN tasks t ON t.item_id = i.id
                WHERE i.user_id = %s
                  AND i.state = ANY(%s)
                  AND (
                    i.title ILIKE %s OR i.summary ILIKE %s OR i.content ILIKE %s
                    OR (i.embedding IS NOT NULL AND (1 - (i.embedding <=> %s::vector)) >= 0.45)
                  )
                ORDER BY score DESC, i.last_touched_at DESC
                LIMIT %s
                """,
                (
                    pattern, pattern, pattern, vec_str,
                    settings.owner_user_id, list(states),
                    pattern, pattern, pattern, vec_str,
                    limit,
                ),
            )
        else:
            cur.execute(
                """
                SELECT i.id, i.department, i.kind, i.title, i.summary, i.content, i.state, i.last_touched_at,
                       t.tiny_first_step, t.priority AS task_priority,
                       1.0 AS score
                FROM items i
                LEFT JOIN tasks t ON t.item_id = i.id
                WHERE i.user_id = %s
                  AND i.state = ANY(%s)
                  AND (i.title ILIKE %s OR i.summary ILIKE %s OR i.content ILIKE %s)
                ORDER BY i.last_touched_at DESC
                LIMIT %s
                """,
                (settings.owner_user_id, list(states), pattern, pattern, pattern, limit),
            )
        hits = []
        for r in cur.fetchall():
            item = {
                "id": str(r["id"]),
                "source": "items",
                "department": r["department"],
                "kind": r["kind"],
                "title": r["title"],
                "summary": r["summary"],
                "content": (r["content"] or "")[:500],
                "state": r["state"],
                "score": round(float(r["score"]), 3),
            }
            if r.get("tiny_first_step"):
                item["tiny_first_step"] = r["tiny_first_step"]
            if r.get("task_priority"):
                item["priority"] = r["task_priority"]
            hits.append(item)
        return hits

    results: list[dict] = []
    with get_connection() as conn:
        with conn.cursor() as cur:
            # 1. Active items first (Locked Decision 3)
            results = _query_states(cur, ("active",))

            # 2. Dormant / inactive items only if nothing matched active (or requested)
            if not results or include_inactive:
                dormant_hits = _query_states(cur, ("dormant", "inactive"))
                seen = {r["id"] for r in results}
                for hit in dormant_hits:
                    if hit["id"] not in seen and len(results) < limit:
                        results.append(hit)

            # 3. Completed wins (ego boost / checking what was finished)
            wins_keywords = ("completed", "finished", "done", "win", "wins", "ego", "achieve")
            if len(results) < limit or any(w in clean_q.lower() for w in wins_keywords):
                if any(w in clean_q.lower() for w in wins_keywords):
                    cur.execute(
                        """
                        SELECT id, kind, title, win_text, completed_at
                        FROM completed_wins
                        WHERE user_id = %s
                        ORDER BY completed_at DESC
                        LIMIT %s
                        """,
                        (settings.owner_user_id, limit),
                    )
                else:
                    cur.execute(
                        """
                        SELECT id, kind, title, win_text, completed_at
                        FROM completed_wins
                        WHERE user_id = %s AND (title ILIKE %s OR win_text ILIKE %s)
                        ORDER BY completed_at DESC
                        LIMIT %s
                        """,
                        (settings.owner_user_id, pattern, pattern, max(1, limit - len(results))),
                    )
                for r in cur.fetchall():
                    if len(results) < limit:
                        results.append(
                            {
                                "id": str(r["id"]),
                                "source": "completed_wins",
                                "kind": r["kind"],
                                "title": r["win_text"],
                                "completed_at": r["completed_at"].strftime("%Y-%m-%d"),
                            }
                        )

            # 4. Any brand-new unprocessed inbox items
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

            # 5. Matching subject threads if still room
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
