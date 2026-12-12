"""Lifecycle & housekeeping service for Bingo AI (Phase 5).

Handles:
- Shrinking items marked `dormant` for 60+ days into a 1-line `history` record.
- Pruning old `job_log` and processed `inbox` rows.
- Checking Neon database size against the 1 GB free-tier limit (70% alert).
"""

from app.config import get_settings
from app.db import get_connection
from app.worker import close_idle_sessions

FREE_DB_LIMIT_BYTES = 1_000_000_000  # 1 GB Neon free tier


def _log_job(cur, user_id: str, job_name: str, status: str, details: str) -> None:
    cur.execute(
        """
        INSERT INTO job_log (user_id, job_name, status, details)
        VALUES (%s, %s, %s, %s)
        """,
        (user_id, job_name, status, details[:500]),
    )


def shrink_dormant_items(days: int = 60) -> int:
    """Move items dormant for >= `days` into 1-line `history` and free heavy data."""
    user_id = get_settings().owner_user_id
    shrunk = 0
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, department, kind, title, drive_file_id
                FROM items
                WHERE user_id = %s
                  AND state IN ('dormant', 'inactive')
                  AND last_touched_at < NOW() - (%s || ' days')::interval
                """,
                (user_id, str(days)),
            )
            rows = cur.fetchall()
            for r in rows:
                summary_line = f"Archived ({r['department']}): {r['title']}"
                cur.execute(
                    """
                    INSERT INTO history (user_id, kind, title, summary_line, drive_file_id)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (user_id, r["kind"], r["title"], summary_line, r["drive_file_id"]),
                )
                cur.execute(
                    "DELETE FROM items WHERE id = %s AND user_id = %s",
                    (r["id"], user_id),
                )
                shrunk += 1
            _log_job(cur, user_id, "shrink_dormant", "ok", f"Shrunk {shrunk} dormant item(s) older than {days}d.")
        conn.commit()
    return shrunk


def prune_old_logs(job_keep_days: int = 14, inbox_keep_days: int = 30) -> dict:
    """Prune old job_log entries and old processed inbox rows (never delete failed inbox)."""
    user_id = get_settings().owner_user_id
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                DELETE FROM job_log
                WHERE user_id = %s AND ran_at < NOW() - (%s || ' days')::interval
                """,
                (user_id, str(job_keep_days)),
            )
            deleted_jobs = cur.rowcount

            cur.execute(
                """
                DELETE FROM inbox
                WHERE user_id = %s
                  AND status = 'processed'
                  AND processed_at IS NOT NULL
                  AND processed_at < NOW() - (%s || ' days')::interval
                """,
                (user_id, str(inbox_keep_days)),
            )
            deleted_inbox = cur.rowcount

            _log_job(
                cur,
                user_id,
                "prune_logs",
                "ok",
                f"Pruned {deleted_jobs} job_log and {deleted_inbox} processed inbox rows.",
            )
        conn.commit()
    return {"pruned_job_log": deleted_jobs, "pruned_inbox": deleted_inbox}


def check_storage_usage() -> dict:
    """Measure current PostgreSQL database size and flag if >= 70% of 1 GB."""
    user_id = get_settings().owner_user_id
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT pg_database_size(current_database()) AS size_bytes")
            size_bytes = int(cur.fetchone()["size_bytes"])
            pct = round((size_bytes / FREE_DB_LIMIT_BYTES) * 100.0, 2)
            alert = pct >= 70.0
            if alert:
                _log_job(
                    cur,
                    user_id,
                    "storage_alert",
                    "error",
                    f"Database usage at {pct}% ({size_bytes} bytes) — >= 70% threshold!",
                )
            else:
                _log_job(
                    cur,
                    user_id,
                    "storage_check",
                    "ok",
                    f"Database usage at {pct}% ({size_bytes} bytes).",
                )
        conn.commit()
    return {
        "used_bytes": size_bytes,
        "used_mb": round(size_bytes / (1024 * 1024), 2),
        "limit_mb": 1000,
        "percent_used": pct,
        "alert_70_percent": alert,
    }


def run_nightly_housekeeping() -> dict:
    """Run all nightly lifecycle and storage tasks in sequence."""
    shrunk = shrink_dormant_items(days=60)
    pruned = prune_old_logs(job_keep_days=14, inbox_keep_days=30)
    closed_sessions = close_idle_sessions(idle_minutes=30)
    storage = check_storage_usage()
    return {
        "status": "ok",
        "shrunk_dormant_items": shrunk,
        "closed_idle_sessions": closed_sessions,
        **pruned,
        "storage": storage,
    }
