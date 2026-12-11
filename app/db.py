"""PostgreSQL database connection and schema initialization."""

from pathlib import Path
from typing import Any
import psycopg
from psycopg.rows import dict_row

from app.config import get_settings

SCHEMA_PATH = Path(__file__).parent / "schema.sql"


def get_connection() -> psycopg.Connection[dict[str, Any]]:
    """Open a new database connection with dict row factory."""
    settings = get_settings()
    if not settings.database_url:
        raise RuntimeError("DATABASE_URL is not configured.")
    return psycopg.connect(settings.database_url, row_factory=dict_row)


def init_db() -> None:
    """Apply schema.sql idempotently on startup or setup."""
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.commit()
