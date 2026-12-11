"""Tests for Phase 1 API authentication and item persistence."""

import asyncio
from datetime import datetime, timezone
from uuid import uuid4
import httpx

from app import main as app_main
from app.config import Settings


class FakeCursor:
    """Minimal in-memory cursor mock for unit testing endpoints without live DB."""

    def __init__(self, store: dict):
        self.store = store
        self._result = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, query: str, params=None):
        normalized = " ".join(query.split()).upper()
        if normalized.startswith("SELECT 1"):
            self._result = {"ok": 1}
        elif normalized.startswith("INSERT INTO ITEMS"):
            item_id = uuid4()
            now = datetime.now(timezone.utc)
            user_id, dept, kind, title, summary, content, tags, labels, metadata = params
            row = {
                "id": item_id,
                "user_id": user_id,
                "department": dept,
                "kind": kind,
                "title": title,
                "summary": summary,
                "content": content,
                "state": "active",
                "created_at": now,
                "last_touched_at": now,
                "tags": tags,
                "labels": labels,
                "compressed": False,
                "drive_file_id": None,
                "metadata": metadata.obj if hasattr(metadata, "obj") else metadata,
            }
            self.store[item_id] = row
            self._result = row
        elif normalized.startswith("SELECT ID, USER_ID"):
            item_id, user_id = params
            row = self.store.get(item_id)
            self._result = row if row and row["user_id"] == user_id else None

    def fetchone(self):
        return self._result


class FakeConnection:
    """Minimal connection wrapper around an in-memory store."""

    def __init__(self, store: dict):
        self.store = store

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def cursor(self):
        return FakeCursor(self.store)

    def commit(self):
        pass


def _make_client(monkeypatch):
    store = {}
    test_settings = Settings(
        database_url="",
        owner_api_token="test-secret-token",
        owner_user_id="owner",
    )
    monkeypatch.setattr(app_main, "get_settings", lambda: test_settings)
    monkeypatch.setattr(app_main, "get_connection", lambda: FakeConnection(store))
    transport = httpx.ASGITransport(app=app_main.app)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


def test_unauthenticated_requests_are_refused(monkeypatch):
    async def run():
        async with _make_client(monkeypatch) as client:
            r1 = await client.get("/health")
            r2 = await client.post("/items", json={"department": "dump", "kind": "idea", "title": "x"})
            r3 = await client.get(f"/items/{uuid4()}")
            assert r1.status_code == 401
            assert r2.status_code == 401
            assert r3.status_code == 401

    asyncio.run(run())


def test_wrong_token_is_refused(monkeypatch):
    async def run():
        async with _make_client(monkeypatch) as client:
            headers = {"Authorization": "Bearer wrong-token"}
            r = await client.get("/health", headers=headers)
            assert r.status_code == 401

    asyncio.run(run())


def test_health_and_save_read_item(monkeypatch):
    async def run():
        async with _make_client(monkeypatch) as client:
            headers = {"Authorization": "Bearer test-secret-token"}

            health = await client.get("/health", headers=headers)
            assert health.status_code == 200
            assert health.json() == {"status": "ok", "database": "connected"}

            created = await client.post(
                "/items",
                headers=headers,
                json={
                    "department": "dump",
                    "kind": "idea",
                    "title": "Test memory item",
                    "summary": "First test item",
                    "content": "Full body of test item",
                    "tags": ["test"],
                },
            )
            assert created.status_code == 201
            data = created.json()
            assert data["title"] == "Test memory item"
            assert data["state"] == "active"

            fetched = await client.get(f"/items/{data['id']}", headers=headers)
            assert fetched.status_code == 200
            assert fetched.json()["id"] == data["id"]

    asyncio.run(run())
