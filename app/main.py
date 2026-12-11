"""FastAPI backend skeleton for Bingo AI (Phase 1)."""

import secrets
from contextlib import asynccontextmanager
from uuid import UUID
from fastapi import Depends, FastAPI, HTTPException, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.types.json import Jsonb

from app.config import get_settings
from app.db import get_connection, init_db
from app.models import HealthResponse, ItemCreate, ItemResponse

bearer_scheme = HTTPBearer(auto_error=False)


def require_owner(
    credentials: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
) -> str:
    """Verify the owner Bearer token on every endpoint."""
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
    if not secrets.compare_digest(credentials.credentials, settings.owner_api_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token.",
        )
    return settings.owner_user_id


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Initialize database schema on startup when DATABASE_URL is set."""
    if get_settings().database_url:
        init_db()
    yield


app = FastAPI(title="Bingo AI", version="0.1.0", lifespan=lifespan)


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
