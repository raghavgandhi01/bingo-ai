"""Hybrid search (meaning + exact words, active first, then dormant/wins/inbox/threads)."""

from app.ai_clients import embed_text
from app.config import get_settings
from app.db import get_connection


def _vector_literal(vec: list[float] | None) -> str | None:
    if not vec:
        return None
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


def hybrid_search(query: str, include_inactive: bool = False, limit: int = 15) -> list[dict]:
    """Search active items first by meaning + exact words, plus direct secondary/all-task listing."""
    settings = get_settings()
    clean_q = query.strip()
    lower_q = clean_q.lower()
    pattern = f"%{clean_q}%"

    # Direct lookup when owner asks specifically for secondary or all open tasks
    if any(k in lower_q for k in ("secondary", "backlog", "waiting tasks", "other tasks", "all tasks", "baaki kaam")):
        prio_filter = "" if "all tasks" in lower_q else "AND t.priority = 'secondary'"
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT i.id, i.department, i.kind, i.title, i.summary, i.state,
                           i.last_touched_at, t.priority, g.title AS goal_title
                    FROM tasks t
                    JOIN items i ON i.id = t.item_id
                    LEFT JOIN items g ON g.id = t.goal_id
                    WHERE t.user_id = %s AND t.status = 'open' {prio_filter}
                    ORDER BY i.created_at ASC
                    LIMIT %s
                    """,
                    (settings.owner_user_id, max(limit, 15)),
                )
                return [
                    {
                        "id": str(r["id"]),
                        "source": "items",
                        "department": r["department"],
                        "kind": r["kind"],
                        "priority": r["priority"],
                        "goal_tag": r["goal_title"] or "everyday",
                        "title": r["title"],
                        "summary": r["summary"],
                        "state": r["state"],
                        "last_touched_at": r["last_touched_at"].isoformat(),
                        "score": 1.0,
                    }
                    for r in cur.fetchall()
                ]

    vec = embed_text(clean_q)
    vec_str = _vector_literal(vec)

    def _query_states(cur, states: tuple[str, ...]) -> list[dict]:
        if vec_str:
            cur.execute(
                """
                SELECT id, department, kind, title, summary, state, last_touched_at,
                       CASE WHEN title ILIKE %s OR summary ILIKE %s OR content ILIKE %s
                            THEN 0.25 ELSE 0.0 END
                       + COALESCE(1 - (embedding <=> %s::vector), 0.0) AS score
                FROM items
                WHERE user_id = %s
                  AND state = ANY(%s)
                  AND (
                    title ILIKE %s OR summary ILIKE %s OR content ILIKE %s
                    OR (embedding IS NOT NULL AND (1 - (embedding <=> %s::vector)) >= 0.60)
                  )
                ORDER BY score DESC, last_touched_at DESC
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
                SELECT id, department, kind, title, summary, state, last_touched_at,
                       1.0 AS score
                FROM items
                WHERE user_id = %s
                  AND state = ANY(%s)
                  AND (title ILIKE %s OR summary ILIKE %s OR content ILIKE %s)
                ORDER BY last_touched_at DESC
                LIMIT %s
                """,
                (settings.owner_user_id, list(states), pattern, pattern, pattern, limit),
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

            # 4. Archived 1-line history (60-day dormant items) — always include exact/word matches
            cur.execute(
                """
                SELECT id, kind, title, summary_line, archived_at
                FROM history
                WHERE user_id = %s AND (title ILIKE %s OR summary_line ILIKE %s)
                ORDER BY archived_at DESC
                LIMIT %s
                """,
                (settings.owner_user_id, pattern, pattern, limit),
            )
            for r in cur.fetchall():
                if len(results) < limit:
                    results.append(
                        {
                            "id": str(r["id"]),
                            "source": "history",
                            "kind": r["kind"],
                            "title": r["summary_line"],
                            "archived_at": r["archived_at"].strftime("%Y-%m-%d"),
                        }
                    )

            # 5. Any brand-new unprocessed inbox items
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
