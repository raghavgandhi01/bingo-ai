"""FastAPI backend for Bingo AI (Phase 1 + Phase 2 MCP server)."""

import asyncio
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID
from fastapi import Body, Depends, FastAPI, HTTPException, Request, Security, status
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.types.json import Jsonb

from app.config import get_settings
from app.db import get_connection, init_db
from app.mcp_server import mcp
from app.models import HealthResponse, ItemCreate, ItemResponse
from app.oauth import router as oauth_router, verify_oauth_jwt

bearer_scheme = HTTPBearer(auto_error=False)


def _is_valid_bearer(auth_header: str | None, expected_token: str) -> bool:
    """Check an Authorization: Bearer <token> header (raw owner token or OAuth JWT)."""
    if not auth_header or not expected_token:
        return False
    parts = auth_header.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return False
    token = parts[1].strip()
    if secrets.compare_digest(token, expected_token):
        return True
    return verify_oauth_jwt(token, expected_type="access") is not None


def require_owner(
    credentials: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
) -> str:
    """Verify the owner Bearer token on REST endpoints."""
    settings = get_settings()
    if not settings.owner_api_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Server authentication token is not configured.",
        )
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Authorization header.",
        )
    if not _is_valid_bearer(f"Bearer {credentials.credentials}", settings.owner_api_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token.",
        )
    return settings.owner_user_id


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Initialize database schema, background event timer, and MCP session manager."""
    scheduler_task = None
    if get_settings().database_url:
        init_db()
        from app.scheduler_service import run_background_scheduler

        scheduler_task = asyncio.create_task(run_background_scheduler())
    try:
        async with mcp.session_manager.run():
            yield
    finally:
        if scheduler_task:
            scheduler_task.cancel()
            try:
                await scheduler_task
            except asyncio.CancelledError:
                pass


app = FastAPI(title="Bingo AI", version="0.2.0", lifespan=lifespan)


@app.middleware("http")
async def enforce_mcp_auth(request: Request, call_next):
    """Protect /mcp with the same owner Bearer token as REST endpoints."""
    if request.url.path.startswith("/mcp"):
        settings = get_settings()
        if not settings.owner_api_token:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={"detail": "Server authentication token is not configured."},
            )
        if not _is_valid_bearer(
            request.headers.get("authorization"), settings.owner_api_token
        ):
            proto = request.headers.get("x-forwarded-proto", request.url.scheme)
            host = request.headers.get("x-forwarded-host", request.headers.get("host", "localhost"))
            meta_url = f"{proto}://{host}/.well-known/oauth-protected-resource"
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                headers={"WWW-Authenticate": f'Bearer resource_metadata="{meta_url}"'},
                content={"detail": "Missing or invalid Authorization header."},
            )
    return await call_next(request)


app.include_router(oauth_router)


@app.get("/ping")
def keep_alive_ping() -> dict:
    """Public lightweight keep-alive endpoint for Render Free Tier (zero DB queries)."""
    return {"status": "ok"}


@app.get("/health", response_model=HealthResponse)
def health_check(_: str = Depends(require_owner)) -> HealthResponse:
    """Check that the server and database are reachable."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 AS ok")
            cur.fetchone()
    return HealthResponse(status="ok", database="connected")


@app.post("/items", response_model=ItemResponse, status_code=status.HTTP_201_CREATED)
def create_item(
    payload: ItemCreate,
    user_id: str = Depends(require_owner),
) -> ItemResponse:
    """Save a new item into the items table."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO items (
                    user_id, department, kind, title, summary, content,
                    tags, labels, metadata
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id, user_id, department, kind, title, summary, content,
                          state, created_at, last_touched_at, tags, labels,
                          compressed, drive_file_id, metadata
                """,
                (
                    user_id,
                    payload.department,
                    payload.kind,
                    payload.title,
                    payload.summary,
                    payload.content,
                    payload.tags,
                    payload.labels,
                    Jsonb(payload.metadata),
                ),
            )
            row = cur.fetchone()
        conn.commit()
    return ItemResponse(**row)


@app.get("/items/{item_id}", response_model=ItemResponse)
def read_item(
    item_id: UUID,
    user_id: str = Depends(require_owner),
) -> ItemResponse:
    """Read a single item by ID for the authenticated owner."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, user_id, department, kind, title, summary, content,
                       state, created_at, last_touched_at, tags, labels,
                       compressed, drive_file_id, metadata
                FROM items
                WHERE id = %s AND user_id = %s
                """,
                (item_id, user_id),
            )
            row = cur.fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Item not found.",
        )
    return ItemResponse(**row)


@app.post("/cron/idle-sessions")
def run_idle_sessions(_: str = Depends(require_owner)) -> dict:
    """Close sessions idle for >30 minutes with fallback summaries."""
    from app.worker import close_idle_sessions

    closed = close_idle_sessions(idle_minutes=30)
    return {"status": "ok", "closed_sessions": closed}


@app.post("/cron/nightly")
def run_nightly(_: str = Depends(require_owner)) -> dict:
    """Run nightly lifecycle housekeeping (60d dormant shrink, log pruning, storage check)."""
    from app.lifecycle_service import run_nightly_housekeeping

    return run_nightly_housekeeping()


@app.get("/storage")
def storage_status(_: str = Depends(require_owner)) -> dict:
    """Return current Neon database size and 70% alert status."""
    from app.lifecycle_service import check_storage_usage

    return check_storage_usage()


@app.post("/cron/backup")
def run_backup(_: str = Depends(require_owner)) -> dict:
    """Export database snapshot and upload to Google Drive."""
    from app.backup_service import upload_backup_to_drive

    return upload_backup_to_drive()


@app.post("/cron/tick")
def run_tick(_: str = Depends(require_owner)) -> dict:
    """Run the 5-minute proactive scheduler tick."""
    from app.scheduler_service import run_scheduler_tick

    return run_scheduler_tick()


def _handle_telegram_callback(cb: dict, owner_chat_id: str, user_id: str) -> dict:
    """Handle Telegram inline button taps (Done, Move, Snooze 1h, Delete) safely."""
    from datetime import datetime, timedelta
    from uuid import uuid4
    from app.notifier import TelegramSender
    from app.planning_service import IST, execute_plan_action
    from app.scheduler_service import trigger_schedule_refresh

    sender = TelegramSender()
    cb_id = str(cb.get("id", ""))
    from_id = str(cb.get("from", {}).get("id", ""))
    msg_obj = cb.get("message") or {}
    chat_id = str(msg_obj.get("chat", {}).get("id", ""))
    if owner_chat_id not in (from_id, chat_id):
        return {"status": "ignored", "reason": "unauthorized_callback"}

    parts = str(cb.get("data", "")).split(":", 2)
    if len(parts) != 3 or parts[0] != "act":
        sender.answer_callback(cb_id)
        return {"status": "ignored"}

    op, item_id = parts[1], parts[2]
    orig_text = msg_obj.get("text") or ""
    orig_msg_id = msg_obj.get("message_id")

    if op == "done":
        res = execute_plan_action(action="complete", item_id=item_id)
        ok = res.get("status") == "completed"
        sender.answer_callback(cb_id, "Marked Done ✓" if ok else res.get("message", "Could not finish"))
        if ok and orig_msg_id:
            sender.edit_message(chat_id, int(orig_msg_id), f"{orig_text}\n\n[✓ Marked Done]")
        return {"status": "ok", "op": op}

    if op == "del":
        res = execute_plan_action(action="drop", item_id=item_id)
        ok = res.get("status") == "dropped"
        sender.answer_callback(cb_id, "Deleted" if ok else res.get("message", "Could not delete"))
        if ok and orig_msg_id:
            sender.edit_message(chat_id, int(orig_msg_id), f"{orig_text}\n\n[Deleted]")
        return {"status": "ok", "op": op}

    if op == "snz":
        try:
            target_uid = UUID(item_id)
        except ValueError:
            sender.answer_callback(cb_id, "Invalid item")
            return {"status": "ignored"}
        target_at = datetime.now(IST) + timedelta(hours=1)
        title = "Scheduled reminder"
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT title FROM items WHERE id = %s AND user_id = %s", (target_uid, user_id))
                row = cur.fetchone()
                if row:
                    title = row["title"]
                cur.execute(
                    """
                    INSERT INTO scheduled_messages (user_id, message, send_at, status, item_id)
                    VALUES (%s, %s, %s, 'pending', %s)
                    """,
                    (user_id, f"Snoozed: {title}", target_at, target_uid),
                )
            conn.commit()
        trigger_schedule_refresh()
        time_label = target_at.strftime("%a, %b %d at %I:%M %p IST")
        sender.answer_callback(cb_id, f"Snoozed to {target_at.strftime('%I:%M %p IST')}")
        if orig_msg_id:
            sender.edit_message(chat_id, int(orig_msg_id), f"{orig_text}\n\n[Snoozed -> {time_label}]")
        return {"status": "ok", "op": op, "scheduled_for": time_label}

    if op == "move":
        try:
            target_uid = UUID(item_id)
        except ValueError:
            sender.answer_callback(cb_id, "Invalid item")
            return {"status": "ignored"}
        title = "this item"
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT title FROM items WHERE id = %s AND user_id = %s", (target_uid, user_id))
                row = cur.fetchone()
                if row:
                    title = row["title"]
        prompt_text = f"Move '{title}' — reply to this message with the new date & time (e.g. tomorrow 5pm or Friday):"
        sent_msg_id = sender.send(
            chat_id,
            prompt_text,
            reply_markup={"force_reply": True, "selective": True},
        )
        if isinstance(sent_msg_id, int):
            with get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO sent_notifications (user_id, dedup_key, channel, message_preview, telegram_message_id, item_id)
                        VALUES (%s, %s, 'telegram', %s, %s, %s)
                        """,
                        (user_id, f"move_prompt:{uuid4()}", prompt_text[:300], sent_msg_id, target_uid),
                    )
                conn.commit()
        sender.answer_callback(cb_id, "Reply with the new date/time")
        return {"status": "ok", "op": op}

    sender.answer_callback(cb_id)
    return {"status": "ignored"}


@app.post("/telegram/webhook")
def telegram_webhook(payload: dict, request: Request) -> dict:
    """Receive Telegram messages & inline button callbacks (owner-only)."""
    from app.worker import trigger_background_process

    s = get_settings()
    if s.telegram_webhook_secret:
        header_sec = request.headers.get("x-telegram-bot-api-secret-token", "")
        if not secrets.compare_digest(header_sec, s.telegram_webhook_secret):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid Telegram webhook secret.",
            )

    owner_chat = (s.telegram_owner_chat_id or "").strip()
    if "callback_query" in payload:
        if not owner_chat:
            return {"status": "ignored", "reason": "unauthorized_chat"}
        return _handle_telegram_callback(payload["callback_query"], owner_chat, s.owner_user_id)

    msg = payload.get("message") or payload.get("edited_message")
    if not msg:
        return {"status": "ignored"}

    chat_id = str(msg.get("chat", {}).get("id", ""))
    text = (msg.get("text") or "").strip()
    if not owner_chat or chat_id != owner_chat:
        return {"status": "ignored", "reason": "unauthorized_chat"}
    if not text:
        return {"status": "ignored", "reason": "empty_text"}

    reply_to_msg_id = (msg.get("reply_to_message") or {}).get("message_id")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO inbox (user_id, raw_text, source, status, reply_to_message_id)
                VALUES (%s, %s, 'telegram', 'new', %s)
                RETURNING id
                """,
                (s.owner_user_id, text, reply_to_msg_id),
            )
            inbox_id = cur.fetchone()["id"]
        conn.commit()

    trigger_background_process(inbox_id)
    return {"status": "saved", "inbox_id": str(inbox_id)}


DASHBOARD_HTML_PATH = Path(__file__).parent / "static" / "dashboard.html"


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard_page() -> HTMLResponse:
    """Serve the Bingo AI direct dashboard (data fetched via authenticated API)."""
    if not DASHBOARD_HTML_PATH.exists():
        raise HTTPException(status_code=404, detail="Dashboard not built yet.")
    return HTMLResponse(DASHBOARD_HTML_PATH.read_text(encoding="utf-8"))


@app.get("/api/dashboard/data")
def dashboard_data(_: str = Depends(require_owner)) -> dict:
    """Return full system data for both Conventional and 3D Mind Map views."""
    from app.dashboard_service import get_full_dashboard_data

    return get_full_dashboard_data()


@app.post("/api/dashboard/items")
def dashboard_create_item(
    payload: dict = Body(...),
    _: str = Depends(require_owner),
) -> dict:
    """Create a task, deadline, goal, research, dump, or base item."""
    from app.dashboard_service import create_dashboard_item

    return create_dashboard_item(payload)


@app.patch("/api/dashboard/items/{item_id}")
def dashboard_update_item(
    item_id: UUID,
    payload: dict = Body(...),
    _: str = Depends(require_owner),
) -> dict:
    """Edit fields, tags, priority, due date, state, or sub-steps."""
    from app.dashboard_service import update_dashboard_item

    return update_dashboard_item(item_id, payload)


@app.post("/api/dashboard/items/{item_id}/complete")
def dashboard_complete_item(
    item_id: UUID,
    _: str = Depends(require_owner),
) -> dict:
    """Complete a task, deadline, or goal (logs 1-line win)."""
    from app.planning_service import execute_plan_action

    return execute_plan_action(action="complete", item_id=str(item_id))


@app.delete("/api/dashboard/items/{item_id}")
def dashboard_delete_item(
    item_id: UUID,
    _: str = Depends(require_owner),
) -> dict:
    """Drop/delete an item from the dashboard."""
    from app.planning_service import execute_plan_action

    return execute_plan_action(action="drop", item_id=str(item_id))


@app.post("/api/dashboard/links")
def dashboard_add_link(
    payload: dict = Body(...),
    _: str = Depends(require_owner),
) -> dict:
    """Link two items together."""
    from app.dashboard_service import add_item_link

    return add_item_link(
        UUID(payload["from_item_id"]),
        UUID(payload["to_item_id"]),
        payload.get("reason", "relates_to"),
    )


@app.delete("/api/dashboard/links/{link_id}")
def dashboard_delete_link(
    link_id: UUID,
    _: str = Depends(require_owner),
) -> dict:
    """Remove an item link."""
    from app.dashboard_service import delete_item_link

    return delete_item_link(link_id)


@app.delete("/api/dashboard/base/{fact_id}")
def dashboard_delete_base_fact(
    fact_id: UUID,
    user_id: str = Depends(require_owner),
) -> dict:
    """Delete a rule/fact/person from base_layer."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM base_layer WHERE id = %s AND user_id = %s", (fact_id, user_id))
        conn.commit()
    return {"status": "deleted"}


# Mount MCP StreamableHTTP app at root (exposes /mcp without trailing-slash redirect)
app.mount("/", mcp.streamable_http_app())
