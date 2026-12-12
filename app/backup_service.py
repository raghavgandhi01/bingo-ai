"""Google Drive backup & restore service for Bingo AI (Phase 5)."""

import json
from datetime import datetime, timezone
import httpx

from app.config import get_settings
from app.db import get_connection
from app.lifecycle_service import _log_job

BACKUP_TABLES = (
    "base_layer",
    "threads",
    "sessions",
    "items",
    "deadlines",
    "goals",
    "tasks",
    "plan_versions",
    "links",
    "inbox",
    "duplicate_proposals",
    "completed_wins",
    "history",
    "settings",
)


def _get_drive_access_token() -> str:
    """Exchange Google Drive refresh token for a short-lived access token."""
    s = get_settings()
    if not (s.google_drive_client_id and s.google_drive_client_secret and s.google_drive_refresh_token):
        raise RuntimeError("Google Drive credentials are not configured.")
    resp = httpx.post(
        "https://oauth2.googleapis.com/token",
        data={
            "client_id": s.google_drive_client_id,
            "client_secret": s.google_drive_client_secret,
            "refresh_token": s.google_drive_refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=15.0,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def export_database_snapshot() -> dict:
    """Export all core tables to a JSON-serializable snapshot dictionary."""
    snapshot: dict[str, list[dict]] = {}
    with get_connection() as conn:
        with conn.cursor() as cur:
            for table in BACKUP_TABLES:
                cur.execute(f"SELECT * FROM {table}")
                rows = cur.fetchall()
                serialized = []
                for row in rows:
                    clean = {}
                    for k, v in row.items():
                        if isinstance(v, datetime):
                            clean[k] = v.isoformat()
                        elif v is None or isinstance(v, (str, int, float, bool, list, dict)):
                            clean[k] = v
                        else:
                            clean[k] = str(v)
                    serialized.append(clean)
                snapshot[table] = serialized
    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "version": 1,
        "tables": snapshot,
    }


def upload_backup_to_drive() -> dict:
    """Export the database and upload a dated JSON backup to Google Drive."""
    s = get_settings()
    token = _get_drive_access_token()
    snapshot = export_database_snapshot()
    payload_bytes = json.dumps(snapshot, ensure_ascii=False).encode("utf-8")
    filename = f"bingo-backup-{datetime.now(timezone.utc).strftime('%Y-%m-%d_%H%M%S')}.json"

    metadata: dict = {"name": filename, "mimeType": "application/json"}
    if s.google_drive_folder_id:
        metadata["parents"] = [s.google_drive_folder_id]

    resp = httpx.post(
        "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart",
        headers={"Authorization": f"Bearer {token}"},
        files={
            "metadata": ("metadata.json", json.dumps(metadata), "application/json; charset=UTF-8"),
            "file": (filename, payload_bytes, "application/json"),
        },
        timeout=30.0,
    )
    resp.raise_for_status()
    drive_file = resp.json()

    with get_connection() as conn:
        with conn.cursor() as cur:
            _log_job(
                cur,
                s.owner_user_id,
                "drive_backup",
                "ok",
                f"Uploaded {filename} ({len(payload_bytes)} bytes) -> {drive_file.get('id')}",
            )
        conn.commit()

    return {
        "status": "backed_up",
        "file_id": drive_file.get("id"),
        "filename": filename,
        "bytes": len(payload_bytes),
        "row_counts": {k: len(v) for k, v in snapshot["tables"].items()},
    }


def download_backup_from_drive(file_id: str) -> dict:
    """Download and parse a backup JSON file from Google Drive (for restore verification)."""
    token = _get_drive_access_token()
    resp = httpx.get(
        f"https://www.googleapis.com/drive/v3/files/{file_id}?alt=media",
        headers={"Authorization": f"Bearer {token}"},
        timeout=30.0,
    )
    resp.raise_for_status()
    return resp.json()


def verify_backup_integrity(snapshot: dict) -> dict[str, int]:
    """Validate a downloaded backup snapshot structure and return table row counts."""
    if not isinstance(snapshot, dict) or "tables" not in snapshot:
        raise ValueError("Invalid backup snapshot format.")
    tables = snapshot["tables"]
    missing = [t for t in BACKUP_TABLES if t not in tables]
    if missing:
        raise ValueError(f"Backup snapshot missing tables: {missing}")
    return {t: len(tables[t]) for t in BACKUP_TABLES}
