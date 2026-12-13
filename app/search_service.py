"""Hybrid search (meaning + exact words + direct category/tag/relationship lookup)."""

from app.ai_clients import embed_text
from app.config import get_settings
from app.db import get_connection

_STOPWORDS = frozenset(
    {
        "the", "a", "an", "my", "all", "show", "get", "find", "list", "what",
        "are", "is", "in", "on", "of", "for", "to", "do", "i", "have", "about",
        "me", "tell", "anything", "did", "say", "check", "any", "with", "that",
        "task", "tasks", "goal", "goals", "deadline", "deadlines", "item", "items",
        "work", "stuff", "things", "related",
    }
)


def _vector_literal(vec: list[float] | None) -> str | None:
    if not vec:
        return None
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


def _extract_terms(query: str) -> list[str]:
    cleaned = query.lower().replace("-", " ").replace("_", " ")
    words = [w.strip(".,?!\"'()[]{}") for w in cleaned.split()]
    terms = [w for w in words if len(w) >= 2 and w not in _STOPWORDS]
    return terms[:5]


def hybrid_search(query: str, include_inactive: bool = False, limit: int = 15) -> list[dict]:
    """Search active items, task priorities, goals, deadlines, research/dump, wins, base_layer & history."""
    settings = get_settings()
    user_id = settings.owner_user_id
    clean_q = query.strip()
    lower_q = clean_q.lower()
    pattern = f"%{clean_q}%"
    lim = max(1, min(limit, 25))

    # 1. Direct structured category queries so listing never misses items due to vector cutoff
    if any(k in lower_q for k in ("secondary", "backlog", "waiting tasks", "other tasks", "all tasks", "baaki kaam", "primary tasks")):
        if "all tasks" in lower_q:
            prio_filter = ""
        elif "primary" in lower_q:
            prio_filter = "AND t.priority = 'primary'"
        else:
            prio_filter = "AND t.priority = 'secondary'"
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
                    ORDER BY (t.priority = 'primary') DESC, i.created_at ASC
                    LIMIT %s
                    """,
                    (user_id, max(lim, 15)),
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

    if lower_q in ("goals", "my goals", "all goals", "active goals", "goals list"):
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT i.id, i.department, i.kind, i.title, i.summary, i.state, g.description
                    FROM goals g JOIN items i ON i.id = g.item_id
                    WHERE g.user_id = %s AND g.status = 'active'
                    ORDER BY i.last_touched_at DESC
                    LIMIT %s
                    """,
                    (user_id, max(lim, 15)),
                )
                return [
                    {
                        "id": str(r["id"]),
                        "source": "items",
                        "department": r["department"],
                        "kind": r["kind"],
                        "title": r["title"],
                        "summary": r["description"] or r["summary"],
                        "state": r["state"],
                        "score": 1.0,
                    }
                    for r in cur.fetchall()
                ]

    if lower_q in ("deadlines", "my deadlines", "all deadlines", "upcoming deadlines"):
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT i.id, i.department, i.kind, i.title, i.summary, i.state, d.due_at, d.status
                    FROM deadlines d JOIN items i ON i.id = d.item_id
                    WHERE d.user_id = %s AND d.status IN ('open', 'missed')
                    ORDER BY d.due_at ASC
                    LIMIT %s
                    """,
                    (user_id, max(lim, 15)),
                )
                return [
                    {
                        "id": str(r["id"]),
                        "source": "items",
                        "department": r["department"],
                        "kind": r["kind"],
                        "title": r["title"],
                        "summary": f"Due {r['due_at'].isoformat()} ({r['status']}) — {r['summary']}",
                        "state": r["state"],
                        "score": 1.0,
                    }
                    for r in cur.fetchall()
                ]

    if any(k == lower_q or f"my {k}" == lower_q or f"all {k}" == lower_q for k in ("research", "dump", "ideas")):
        dept = "research" if "research" in lower_q else "dump"
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, department, kind, title, summary, state, last_touched_at
                    FROM items
                    WHERE user_id = %s AND state = 'active'
                      AND (department = %s OR %s = ANY(labels))
                    ORDER BY last_touched_at DESC
                    LIMIT %s
                    """,
                    (user_id, dept, dept, max(lim, 15)),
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
                        "score": 1.0,
                    }
                    for r in cur.fetchall()
                ]

    if lower_q in ("rules", "my rules", "personal info", "profile", "about me", "base layer", "facts"):
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, category, key, value FROM base_layer WHERE user_id = %s ORDER BY updated_at DESC LIMIT %s",
                    (user_id, max(lim, 15)),
                )
                return [
                    {
                        "id": str(r["id"]),
                        "source": "base_layer",
                        "kind": r["category"],
                        "title": f"{r['key']}: {r['value']}",
                        "score": 1.0,
                    }
                    for r in cur.fetchall()
                ]

    # 2. General hybrid search (full phrase + per-word + tags/labels + linked goal + 768-dim vector >= 0.55)
    vec = embed_text(clean_q)
    vec_str = _vector_literal(vec)
    terms = _extract_terms(clean_q)

    def _query_states(cur, states: tuple[str, ...]) -> list[dict]:
        word_clauses = []
        word_params: list = []
        for t in terms:
            p = f"%{t}%"
            word_clauses.append(
                "(i.title ILIKE %s OR i.summary ILIKE %s OR i.content ILIKE %s "
                "OR array_to_string(i.tags, ' ') ILIKE %s OR array_to_string(i.labels, ' ') ILIKE %s "
                "OR COALESCE(g.title, '') ILIKE %s)"
            )
            word_params.extend([p, p, p, p, p, p])

        phrase_cond = (
            "(i.title ILIKE %s OR i.summary ILIKE %s OR i.content ILIKE %s "
            "OR array_to_string(i.tags, ' ') ILIKE %s OR COALESCE(g.title, '') ILIKE %s)"
        )
        kw_sql = f"({phrase_cond} OR ({' AND '.join(word_clauses)}))" if word_clauses else phrase_cond
        any_word_sql = f"({' OR '.join(word_clauses)})" if word_clauses else phrase_cond

        if vec_str:
            sql = f"""
                SELECT i.id, i.department, i.kind, i.title, i.summary, i.state, i.last_touched_at,
                       t.priority AS task_priority, g.title AS goal_title,
                       (CASE WHEN {phrase_cond} THEN 0.35 WHEN {any_word_sql} THEN 0.22 ELSE 0.0 END)
                       + COALESCE(1 - (i.embedding <=> %s::vector), 0.0) AS score
                FROM items i
                LEFT JOIN tasks t ON t.item_id = i.id
                LEFT JOIN items g ON g.id = t.goal_id
                WHERE i.user_id = %s
                  AND i.state = ANY(%s)
                  AND (
                    {kw_sql}
                    OR (i.embedding IS NOT NULL AND (1 - (i.embedding <=> %s::vector)) >= 0.55)
                  )
                ORDER BY score DESC, i.last_touched_at DESC
                LIMIT %s
            """
            params = (
                [pattern, pattern, pattern, pattern, pattern]
                + (word_params if word_clauses else [pattern, pattern, pattern, pattern, pattern])
                + [vec_str, user_id, list(states), pattern, pattern, pattern, pattern, pattern]
                + (word_params if word_clauses else [])
                + [vec_str, lim]
            )
            cur.execute(sql, params)
        else:
            sql = f"""
                SELECT i.id, i.department, i.kind, i.title, i.summary, i.state, i.last_touched_at,
                       t.priority AS task_priority, g.title AS goal_title,
                       (CASE WHEN {phrase_cond} THEN 1.0 ELSE 0.75 END) AS score
                FROM items i
                LEFT JOIN tasks t ON t.item_id = i.id
                LEFT JOIN items g ON g.id = t.goal_id
                WHERE i.user_id = %s
                  AND i.state = ANY(%s)
                  AND ({kw_sql} OR {any_word_sql})
                ORDER BY score DESC, i.last_touched_at DESC
                LIMIT %s
            """
            params = (
                [pattern, pattern, pattern, pattern, pattern]
                + [user_id, list(states), pattern, pattern, pattern, pattern, pattern]
                + (word_params if word_clauses else [])
                + (word_params if word_clauses else [pattern, pattern, pattern, pattern, pattern])
                + [lim]
            )
            cur.execute(sql, params)

        out = []
        for r in cur.fetchall():
            item_dict = {
                "id": str(r["id"]),
                "source": "items",
                "department": r["department"],
                "kind": r["kind"],
                "title": r["title"],
                "summary": r["summary"],
                "state": r["state"],
                "score": round(float(r["score"]), 3),
            }
            if r["task_priority"]:
                item_dict["priority"] = r["task_priority"]
                item_dict["goal_tag"] = r["goal_title"] or "everyday"
            out.append(item_dict)
        return out

    results: list[dict] = []
    with get_connection() as conn:
        with conn.cursor() as cur:
            results = _query_states(cur, ("active",))

            if not results or include_inactive:
                inactive_hits = _query_states(cur, ("dormant", "inactive"))
                seen = {r["id"] for r in results}
                for hit in inactive_hits:
                    if hit["id"] not in seen and len(results) < lim:
                        results.append(hit)

            # Completed wins
            wins_keywords = ("completed", "finished", "done", "win", "wins", "ego", "achieve")
            if len(results) < lim or any(w in lower_q for w in wins_keywords):
                if any(w in lower_q for w in wins_keywords):
                    cur.execute(
                        """
                        SELECT id, kind, title, win_text, completed_at
                        FROM completed_wins
                        WHERE user_id = %s
                        ORDER BY completed_at DESC
                        LIMIT %s
                        """,
                        (user_id, lim),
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
                        (user_id, pattern, pattern, max(1, lim - len(results))),
                    )
                for r in cur.fetchall():
                    if len(results) < lim:
                        results.append(
                            {
                                "id": str(r["id"]),
                                "source": "completed_wins",
                                "kind": r["kind"],
                                "title": r["win_text"],
                                "completed_at": r["completed_at"].strftime("%Y-%m-%d"),
                            }
                        )

            # Archived 1-line history
            cur.execute(
                """
                SELECT id, kind, title, summary_line, archived_at
                FROM history
                WHERE user_id = %s AND (title ILIKE %s OR summary_line ILIKE %s)
                ORDER BY archived_at DESC
                LIMIT %s
                """,
                (user_id, pattern, pattern, lim),
            )
            for r in cur.fetchall():
                if len(results) < lim:
                    results.append(
                        {
                            "id": str(r["id"]),
                            "source": "history",
                            "kind": r["kind"],
                            "title": r["summary_line"],
                            "archived_at": r["archived_at"].strftime("%Y-%m-%d"),
                        }
                    )

            # Base layer rules/facts/people
            base_kw = any(k in lower_q for k in ("rule", "rules", "profile", "personal", "about me", "fact", "name", "timezone"))
            if len(results) < lim or base_kw:
                if base_kw and lower_q in ("rules", "my rules", "personal info", "profile", "about me"):
                    cur.execute(
                        "SELECT id, category, key, value FROM base_layer WHERE user_id = %s ORDER BY updated_at DESC LIMIT %s",
                        (user_id, lim),
                    )
                else:
                    cur.execute(
                        "SELECT id, category, key, value FROM base_layer WHERE user_id = %s AND (key ILIKE %s OR value ILIKE %s) LIMIT %s",
                        (user_id, pattern, pattern, lim),
                    )
                for r in cur.fetchall():
                    if len(results) < lim:
                        results.append(
                            {
                                "id": str(r["id"]),
                                "source": "base_layer",
                                "kind": r["category"],
                                "title": f"{r['key']}: {r['value']}",
                            }
                        )

            # New unprocessed inbox
            if len(results) < lim:
                cur.execute(
                    """
                    SELECT id, raw_text, status, created_at
                    FROM inbox
                    WHERE user_id = %s AND status = 'new' AND raw_text ILIKE %s
                    ORDER BY created_at DESC
                    LIMIT %s
                    """,
                    (user_id, pattern, lim - len(results)),
                )
                for r in cur.fetchall():
                    results.append(
                        {
                            "id": str(r["id"]),
                            "source": "inbox",
                            "kind": "pending",
                            "title": r["raw_text"][:140],
                            "status": r["status"],
                        }
                    )

            # Past session recaps / threads
            if len(results) < lim:
                cur.execute(
                    """
                    SELECT id, subject, running_summary, last_session_at
                    FROM threads
                    WHERE user_id = %s AND (subject ILIKE %s OR running_summary ILIKE %s)
                    ORDER BY last_session_at DESC
                    LIMIT %s
                    """,
                    (user_id, pattern, pattern, lim - len(results)),
                )
                for r in cur.fetchall():
                    results.append(
                        {
                            "id": str(r["id"]),
                            "source": "threads",
                            "kind": "thread",
                            "title": r["subject"],
                            "summary": r["running_summary"],
                        }
                    )

    return results[:lim]
