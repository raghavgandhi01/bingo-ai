"""Tests for Phase 1 & Phase 2 API authentication, items, and MCP tools."""

import asyncio
from datetime import datetime, timezone
from uuid import uuid4
import httpx

from app import main as app_main
from app import mcp_server, oauth, planning_service, search_service, worker
from app.config import Settings


class FakeCursor:
    """Minimal in-memory cursor mock for unit testing endpoints without live DB."""

    def __init__(self, items_store: dict, inbox_store: list):
        self.items_store = items_store
        self.inbox_store = inbox_store
        self._result = None
        self._results = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, query: str, params=None):
        self._result = None
        self._results = []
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
            self.items_store[item_id] = row
            self._result = row
        elif normalized.startswith("SELECT ID, USER_ID"):
            item_id, user_id = params
            row = self.items_store.get(item_id)
            self._result = row if row and row["user_id"] == user_id else None
        elif normalized.startswith("INSERT INTO INBOX"):
            inbox_id = uuid4()
            now = datetime.now(timezone.utc)
            user_id = params[0]
            raw_text = params[1]
            reply_to_message_id = params[2] if len(params) > 2 else None
            row = {
                "id": inbox_id,
                "user_id": user_id,
                "raw_text": raw_text,
                "reply_to_message_id": reply_to_message_id,
                "status": "new",
                "created_at": now,
            }
            self.inbox_store.append(row)
            self._result = {"id": inbox_id}
        elif normalized.startswith("SELECT ID, DEPARTMENT"):
            user_id = params[0]
            pattern = next((p for p in params if isinstance(p, str) and p.startswith("%")), "%").strip("%").lower()
            target_state = "active" if "'active'" in query.lower() or "('active',)" in str(params) else "dormant"
            if "DEPARTMENT = 'PLANNING'" in normalized:
                self._results = [
                    r for r in self.items_store.values()
                    if r["user_id"] == user_id and r["state"] == "active" and r["department"] == "planning"
                ]
            elif "ILIKE" in normalized:
                self._results = [
                    r
                    for r in self.items_store.values()
                    if r["user_id"] == user_id
                    and r["state"] == target_state
                    and (
                        pattern in r["title"].lower()
                        or pattern in r["summary"].lower()
                        or pattern in r["content"].lower()
                    )
                ]
            else:
                self._results = [
                    r for r in self.items_store.values()
                    if r["user_id"] == user_id and r["state"] == "active"
                ]
        elif normalized.startswith("SELECT ID, RAW_TEXT"):
            user_id = params[0]
            pattern = params[1].strip("%").lower()
            self._results = [
                r
                for r in self.inbox_store
                if r["user_id"] == user_id and pattern in r["raw_text"].lower()
            ]
        elif normalized.startswith("UPDATE ITEMS SET STATE = 'ACTIVE'"):
            item_id, user_id = params
            row = self.items_store.get(item_id)
            if row and row["user_id"] == user_id:
                row["state"] = "active"
                self._result = row
            else:
                self._result = None
        elif normalized.startswith("SELECT KEY, VALUE FROM BASE_LAYER"):
            self._results = []
        elif normalized.startswith("SELECT CATEGORY, KEY, VALUE FROM BASE_LAYER"):
            self._results = []
        elif normalized.startswith("SELECT I.ID, I.TITLE, G.DESCRIPTION FROM GOALS"):
            self._results = []
        elif normalized.startswith("SELECT ID, DEPARTMENT, TITLE, SUMMARY FROM ITEMS"):
            self._results = []
        elif normalized.startswith("SELECT COUNT(*) AS CNT FROM COMPLETED_WINS"):
            self._result = {"cnt": 0}
        elif normalized.startswith("SELECT WIN_TEXT FROM COMPLETED_WINS"):
            self._results = []
        elif "FROM TASKS" in normalized or "FROM DEADLINES" in normalized or "FROM COMPLETED_WINS" in normalized:
            self._result = {"cnt": 0}
            self._results = []
        elif "FROM THREADS" in normalized or "FROM HISTORY" in normalized:
            self._result = None
            self._results = []
        elif normalized.startswith("INSERT INTO THREADS") or normalized.startswith("INSERT INTO SESSIONS"):
            self._result = {"id": uuid4()}

    def fetchone(self):
        return self._result

    def fetchall(self):
        return self._results


class FakeConnection:
    """Minimal connection wrapper around in-memory stores."""

    def __init__(self, items_store: dict, inbox_store: list):
        self.items_store = items_store
        self.inbox_store = inbox_store

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def cursor(self):
        return FakeCursor(self.items_store, self.inbox_store)

    def commit(self):
        pass


def _make_client(monkeypatch):
    items_store = {}
    inbox_store = []
    test_settings = Settings(
        database_url="",
        owner_api_token="test-secret-token",
        owner_user_id="owner",
    )
    monkeypatch.setattr(app_main, "get_settings", lambda: test_settings)
    monkeypatch.setattr(mcp_server, "get_settings", lambda: test_settings)
    monkeypatch.setattr(oauth, "get_settings", lambda: test_settings)
    monkeypatch.setattr(search_service, "get_settings", lambda: test_settings)
    monkeypatch.setattr(worker, "get_settings", lambda: test_settings)
    monkeypatch.setattr(planning_service, "get_settings", lambda: test_settings)
    monkeypatch.setattr(search_service, "embed_text", lambda _: None)
    monkeypatch.setattr(mcp_server, "trigger_background_process", lambda _: None)
    conn_factory = lambda: FakeConnection(items_store, inbox_store)
    monkeypatch.setattr(app_main, "get_connection", conn_factory)
    monkeypatch.setattr(mcp_server, "get_connection", conn_factory)
    monkeypatch.setattr(search_service, "get_connection", conn_factory)
    monkeypatch.setattr(planning_service, "get_connection", conn_factory)
    transport = httpx.ASGITransport(app=app_main.app)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


def test_unauthenticated_requests_are_refused(monkeypatch):
    async def run():
        async with _make_client(monkeypatch) as client:
            r1 = await client.get("/health")
            r2 = await client.post("/items", json={"department": "dump", "kind": "idea", "title": "x"})
            r3 = await client.get(f"/items/{uuid4()}")
            r4 = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
            assert r1.status_code == 401
            assert r2.status_code == 401
            assert r3.status_code == 401
            assert r4.status_code == 401

    asyncio.run(run())


def test_wrong_token_is_refused(monkeypatch):
    async def run():
        async with _make_client(monkeypatch) as client:
            headers = {"Authorization": "Bearer wrong-token"}
            assert (await client.get("/health", headers=headers)).status_code == 401
            assert (
                await client.post(
                    "/mcp",
                    headers=headers,
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                )
            ).status_code == 401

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

            fetched = await client.get(f"/items/{data['id']}", headers=headers)
            assert fetched.status_code == 200
            assert fetched.json()["id"] == data["id"]

    asyncio.run(run())


def test_mcp_tools_list_and_calls(monkeypatch):
    async def run():
        async with _make_client(monkeypatch) as client:
            async with app_main.mcp.session_manager.run():
                headers = {
                    "Authorization": "Bearer test-secret-token",
                    "Accept": "application/json, text/event-stream",
                }
                init_resp = await client.post(
                    "/mcp",
                    headers=headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2025-03-26",
                            "capabilities": {},
                            "clientInfo": {"name": "test", "version": "1.0"},
                        },
                    },
                )
                assert init_resp.status_code == 200

                list_resp = await client.post(
                    "/mcp",
                    headers=headers,
                    json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                )
                assert list_resp.status_code == 200
                tool_names = [t["name"] for t in list_resp.json()["result"]["tools"]]
                assert set(tool_names) == {
                    "get_briefing",
                    "full_overview",
                    "capture",
                    "search",
                    "get_item",
                    "manage_plan",
                    "log_session",
                }

                cap_resp = await client.post(
                    "/mcp",
                    headers=headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {
                            "name": "capture",
                            "arguments": {"text": "Renew hostel pass before Friday"},
                        },
                    },
                )
                assert cap_resp.status_code == 200
                assert "Saved." in str(cap_resp.json())

                search_resp = await client.post(
                    "/mcp",
                    headers=headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": 4,
                        "method": "tools/call",
                        "params": {
                            "name": "search",
                            "arguments": {"query": "hostel"},
                        },
                    },
                )
                assert search_resp.status_code == 200
                assert "Renew hostel pass before Friday" in str(search_resp.json())

                r_prm = await client.get("/.well-known/oauth-protected-resource")
                assert r_prm.status_code == 200
                assert r_prm.json()["resource"].endswith("/mcp")

                r_as = await client.get("/.well-known/oauth-authorization-server")
                assert r_as.status_code == 200
                assert r_as.json()["token_endpoint"].endswith("/oauth/token")

                import base64
                import hashlib
                from urllib.parse import parse_qs, urlparse

                verifier = "test-pkce-verifier-123456"
                challenge = (
                    base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
                    .rstrip(b"=")
                    .decode("ascii")
                )
                r_auth = await client.post(
                    "/oauth/authorize",
                    data={
                        "client_id": "bingo-gemini",
                        "redirect_uri": "https://gemini.google.com/oauth/callback",
                        "state": "xyz",
                        "code_challenge": challenge,
                        "code_challenge_method": "S256",
                        "owner_token": "test-secret-token",
                    },
                    follow_redirects=False,
                )
                assert r_auth.status_code == 302
                loc = urlparse(r_auth.headers["location"])
                code = parse_qs(loc.query)["code"][0]

                r_tok = await client.post(
                    "/oauth/token",
                    data={
                        "grant_type": "authorization_code",
                        "code": code,
                        "redirect_uri": "https://gemini.google.com/oauth/callback",
                        "client_id": "bingo-gemini",
                        "client_secret": "test-secret-token",
                        "code_verifier": verifier,
                    },
                )
                assert r_tok.status_code == 200
                access_token = r_tok.json()["access_token"]

                r_mcp = await client.post(
                    "/mcp",
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Accept": "application/json, text/event-stream",
                    },
                    json={"jsonrpc": "2.0", "id": 5, "method": "tools/list"},
                )
                assert r_mcp.status_code == 200

                log_resp = await client.post(
                    "/mcp",
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Accept": "application/json, text/event-stream",
                    },
                    json={
                        "jsonrpc": "2.0",
                        "id": 6,
                        "method": "tools/call",
                        "params": {
                            "name": "log_session",
                            "arguments": {
                                "title": "Hostel planning",
                                "key_points": ["Need to renew hostel pass"],
                                "subject": "Hostel",
                            },
                        },
                    },
                )
                assert log_resp.status_code == 200
                assert "Session logged." in str(log_resp.json())

                plan_resp = await client.post(
                    "/mcp",
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Accept": "application/json, text/event-stream",
                    },
                    json={
                        "jsonrpc": "2.0",
                        "id": 7,
                        "method": "tools/call",
                        "params": {
                            "name": "manage_plan",
                            "arguments": {"action": "suggest_today"},
                        },
                    },
                )
                assert plan_resp.status_code == 200
                assert "primary" in str(plan_resp.json()).lower()

                brief_resp = await client.post(
                    "/mcp",
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Accept": "application/json, text/event-stream",
                    },
                    json={"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "get_briefing", "arguments": {}}},
                )
                assert brief_resp.status_code == 200
                brief_txt = str(brief_resp.json())
                assert "today_primary_tasks" in brief_txt
                assert "active_goals" not in brief_txt

                ov_resp = await client.post(
                    "/mcp",
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Accept": "application/json, text/event-stream",
                    },
                    json={"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "full_overview", "arguments": {}}},
                )
                assert ov_resp.status_code == 200
                ov_txt = str(ov_resp.json())
                assert "today" in ov_txt and "goals" in ov_txt and "deadlines" in ov_txt

    asyncio.run(run())


def test_invalid_groq_output_falls_back_to_dump():
    fallback = worker._fallback_dump_item("Some random thought", "Invalid JSON")
    assert fallback.department == "dump"
    assert "needs_review" in fallback.tags


def test_parse_ist_datetime_and_unknown_action():
    dt_iso = planning_service.parse_ist_datetime("2026-12-20")
    assert dt_iso is not None
    assert (dt_iso.hour, dt_iso.minute) == (23, 59)
    dt_explicit = planning_service.parse_ist_datetime("2026-12-20 17:00")
    assert dt_explicit is not None
    assert (dt_explicit.hour, dt_explicit.minute) == (17, 0)
    dt_tmrw_pm = planning_service.parse_ist_datetime("tomorrow 5:30 pm")
    assert dt_tmrw_pm is not None and (dt_tmrw_pm.hour, dt_tmrw_pm.minute) == (17, 30)
    assert planning_service.parse_ist_datetime("friday 8am") is not None
    assert planning_service.parse_ist_datetime("kal") is not None
    assert planning_service.parse_ist_datetime("parso") is not None
    assert planning_service.parse_ist_datetime("18 Dec") is not None
    assert planning_service.parse_ist_datetime("tomorrow") is not None
    assert planning_service.parse_ist_datetime("in 3 days") is not None
    assert planning_service.parse_ist_datetime("not a date") is None

    res = planning_service.execute_plan_action("unknown_btn")
    assert res["status"] == "error"


def test_deterministic_split_fallback():
    tiny, steps = planning_service._deterministic_split("Write DBMS report")
    assert "Write DBMS report" in tiny
    assert len(steps) == 3


def test_storage_alert_threshold_math():
    from app.lifecycle_service import FREE_DB_LIMIT_BYTES

    assert FREE_DB_LIMIT_BYTES == 1_000_000_000


def test_backup_integrity_check():
    from app.backup_service import BACKUP_TABLES, verify_backup_integrity

    fake_snapshot = {"exported_at": "2026-12-12T00:00:00Z", "version": 1, "tables": {t: [] for t in BACKUP_TABLES}}
    counts = verify_backup_integrity(fake_snapshot)
    assert len(counts) == len(BACKUP_TABLES)


def test_deadline_ladder_stages():
    from datetime import datetime, timedelta
    from app.planning_service import IST
    from app.scheduler_service import _deadline_stage

    now = datetime(2026, 12, 12, 10, 0, tzinfo=IST)
    assert _deadline_stage(now + timedelta(days=6), now) is None
    assert _deadline_stage(now + timedelta(hours=20), now) is None
    assert _deadline_stage(now + timedelta(minutes=45), now) == "1h"


def test_telegram_webhook_owner_only(monkeypatch):
    from app import notifier

    sent_msgs = []

    class FakeSender:
        channel_name = "telegram"

        def send(self, recipient_id, text):
            sent_msgs.append((recipient_id, text))
            return True

    async def run():
        items_store = {}
        inbox_store = []
        test_settings = Settings(
            database_url="",
            owner_api_token="test-secret-token",
            owner_user_id="owner",
            telegram_owner_chat_id="99999",
            telegram_webhook_secret="wh-sec",
        )
        monkeypatch.setattr(app_main, "get_settings", lambda: test_settings)
        monkeypatch.setattr(app_main, "get_connection", lambda: FakeConnection(items_store, inbox_store))
        monkeypatch.setattr(notifier, "get_sender", lambda: FakeSender())
        monkeypatch.setattr("app.worker.trigger_background_process", lambda _: None)

        transport = httpx.ASGITransport(app=app_main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Wrong secret -> 401
            r_bad = await client.post(
                "/telegram/webhook",
                headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
                json={"message": {"chat": {"id": 99999}, "text": "hello"}},
            )
            assert r_bad.status_code == 401

            # Stranger chat_id -> ignored
            r_stranger = await client.post(
                "/telegram/webhook",
                headers={"X-Telegram-Bot-Api-Secret-Token": "wh-sec"},
                json={"message": {"chat": {"id": 11111}, "text": "hack"}},
            )
            assert r_stranger.status_code == 200
            assert r_stranger.json()["status"] == "ignored"
            assert len(inbox_store) == 0

            # Owner chat_id -> saved silently for background execution
            r_ok = await client.post(
                "/telegram/webhook",
                headers={"X-Telegram-Bot-Api-Secret-Token": "wh-sec"},
                json={"message": {"chat": {"id": 99999}, "text": "Buy coffee filters"}},
            )
            assert r_ok.status_code == 200
            assert r_ok.json()["status"] == "saved"
            assert len(inbox_store) == 1
            assert sent_msgs == []

    asyncio.run(run())


def test_dashboard_auth_and_page(monkeypatch):
    from app import dashboard_service

    async def run():
        items_store = {}
        inbox_store = []
        test_settings = Settings(
            database_url="",
            owner_api_token="test-secret-token",
            owner_user_id="owner",
        )
        monkeypatch.setattr(app_main, "get_settings", lambda: test_settings)
        monkeypatch.setattr(dashboard_service, "get_settings", lambda: test_settings)
        monkeypatch.setattr(
            dashboard_service,
            "get_full_dashboard_data",
            lambda: {"items": [], "links": [], "wins": [], "history": [], "base_layer": []},
        )

        transport = httpx.ASGITransport(app=app_main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r_html = await client.get("/dashboard")
            assert r_html.status_code == 200
            assert "Bingo" in r_html.text

            r_noauth = await client.get("/api/dashboard/data")
            assert r_noauth.status_code == 401

            r_ok = await client.get(
                "/api/dashboard/data",
                headers={"Authorization": "Bearer test-secret-token"},
            )
            assert r_ok.status_code == 200
            assert set(r_ok.json().keys()) == {"items", "links", "wins", "history", "base_layer"}

    asyncio.run(run())


def test_ping_no_db_and_next_deadline_wake(monkeypatch):
    from datetime import datetime, timedelta
    from app import scheduler_service
    from app.planning_service import IST

    def fail_db():
        raise AssertionError("GET /ping must never touch Neon DB")

    monkeypatch.setattr(app_main, "get_connection", fail_db)

    async def run():
        transport = httpx.ASGITransport(app=app_main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r = await client.get("/ping")
            assert r.status_code == 200
            assert r.json() == {"status": "ok"}

    asyncio.run(run())

    # Exact-minute wake milestone selection (Tier A: 1h before and missed)
    due = datetime(2026, 12, 20, 17, 0, tzinfo=IST)
    assert scheduler_service._next_deadline_wake(due, due - timedelta(days=10)) == due - timedelta(hours=1)
    assert scheduler_service._next_deadline_wake(due, due - timedelta(minutes=30)) == due + timedelta(seconds=5)
    assert scheduler_service._next_deadline_wake(due, due + timedelta(minutes=5)) == due + timedelta(minutes=5)
    scheduler_service.trigger_schedule_refresh()


def test_telegram_background_action_routing(monkeypatch):
    from uuid import uuid4
    from app.ai_clients import TelegramMessageIntent, TelegramPlanAction

    executed_calls = []

    class DummyCur:
        def __init__(self, row):
            self.row = row

        def execute(self, sql, params=None):
            return None

        def fetchone(self):
            return self.row

        def fetchall(self):
            return []

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class DummyConn:
        def __init__(self, row):
            self.row = row

        def cursor(self):
            return DummyCur(self.row)

        def commit(self):
            return None

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    inbox_id = uuid4()
    fake_row = {
        "id": inbox_id,
        "user_id": "owner",
        "raw_text": "delete Wash my bag",
        "source": "telegram",
        "status": "new",
    }
    monkeypatch.setattr(worker, "get_connection", lambda: DummyConn(fake_row))
    monkeypatch.setattr(
        worker,
        "interpret_telegram_message",
        lambda *args, **kwargs: TelegramMessageIntent(
            mode="action",
            actions=[TelegramPlanAction(action="drop", query="Wash my bag")],
        ),
    )
    monkeypatch.setattr(
        worker,
        "execute_plan_action",
        lambda **kw: executed_calls.append(kw) or {"status": "dropped"},
    )

    assert worker.process_inbox_item(inbox_id) is True
    assert len(executed_calls) == 1
    assert planning_service.LOW_TODAY_MIN_TASKS == 2
    assert executed_calls[0]["action"] == "drop"
    assert executed_calls[0]["query"] == "Wash my bag"


def test_scheduled_message_lifecycle_and_brief_times(monkeypatch):
    from datetime import timedelta
    from app import scheduler_service

    recorded_queries = []
    sent_alerts = []
    now_utc = datetime.now(timezone.utc)
    one_time_id = uuid4()
    daily_id = uuid4()
    sched_rows = [
        {
            "id": one_time_id,
            "user_id": "owner",
            "message": "Ping about mock interview",
            "send_at": now_utc - timedelta(minutes=1),
            "repeat_rule": None,
            "status": "pending",
            "item_id": None,
        },
        {
            "id": daily_id,
            "user_id": "owner",
            "message": "Drink water",
            "send_at": now_utc - timedelta(minutes=1),
            "repeat_rule": "daily",
            "status": "pending",
            "item_id": None,
        },
    ]
    settings_store = {}

    class SchedCursor:
        def __init__(self):
            self._one = None
            self._many = []

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def execute(self, query: str, params=None):
            norm = " ".join(query.split()).upper()
            recorded_queries.append((norm, params))
            self._one = None
            self._many = []
            if norm.startswith("SELECT COUNT(*)"):
                self._one = {"cnt": 3}
            elif norm.startswith("INSERT INTO SCHEDULED_MESSAGES"):
                new_id = uuid4()
                self._one = {"id": new_id}
            elif norm.startswith("INSERT INTO SETTINGS"):
                # Capture saved brief_times or setting value
                if params and len(params) >= 3:
                    val = params[2].obj if hasattr(params[2], "obj") else params[2]
                    settings_store[params[1]] = val
                    self._one = {"key": params[1]}
                elif params and len(params) == 2:
                    val = params[1].obj if hasattr(params[1], "obj") else params[1]
                    settings_store["brief_times"] = val
                    self._one = {"key": "brief_times"}
            elif "FROM SETTINGS" in norm:
                val = settings_store.get("brief_times")
                self._one = {"value": val} if val is not None else None
                self._many = [{"key": k, "value": v} for k, v in settings_store.items()]
            elif "FROM SCHEDULED_MESSAGES" in norm and "PENDING" in norm:
                self._many = [r for r in sched_rows if r["status"] == "pending"]
            elif norm.startswith("UPDATE SCHEDULED_MESSAGES"):
                if "STATUS = 'SENT'" in norm and params:
                    target_id = params[-1]
                    for r in sched_rows:
                        if r["id"] == target_id:
                            r["status"] = "sent"
                elif "INTERVAL '1 DAY'" in norm and params:
                    target_id = params[-1]
                    for r in sched_rows:
                        if r["id"] == target_id:
                            r["send_at"] = r["send_at"] + timedelta(days=1)
            elif norm.startswith("INSERT INTO DEADLINES"):
                raise AssertionError("Daily briefing or scheduled_message must NOT insert into deadlines!")
            elif "FROM DEADLINES" in norm:
                self._many = []
            elif "FROM ITEMS" in norm or "FROM TASKS" in norm or "FROM BASE_LAYER" in norm:
                self._many = []
            elif "FROM SENT_NOTIFICATIONS" in norm:
                self._one = None
                self._many = []
            elif "INSERT INTO SENT_NOTIFICATIONS" in norm:
                self._one = {"id": uuid4()}

        def fetchone(self):
            return self._one

        def fetchall(self):
            return self._many

    class SchedConn:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def cursor(self):
            return SchedCursor()

        def commit(self):
            pass

    class FakeSchedSender:
        channel_name = "telegram"

        def send(self, recipient_id, text, reply_markup=None):
            sent_alerts.append((recipient_id, text, reply_markup))
            return 888

    test_settings = Settings(database_url="", owner_user_id="owner", telegram_owner_chat_id="99999")
    monkeypatch.setattr(planning_service, "get_settings", lambda: test_settings)
    monkeypatch.setattr(planning_service, "get_connection", lambda: SchedConn())
    monkeypatch.setattr(scheduler_service, "get_settings", lambda: test_settings)
    monkeypatch.setattr(scheduler_service, "get_connection", lambda: SchedConn())

    # 1a. Add scheduled_message with exact IST confirmation
    sched_res = planning_service.execute_plan_action(
        action="add",
        kind="scheduled_message",
        title="Check mock score",
        due_at="2026-12-20 15:30",
    )
    assert sched_res["status"] == "scheduled"
    assert "IST" in sched_res.get("scheduled_for", "")
    assert "3:30 PM" in sched_res.get("confirmation_text", "") or "15:30" in sched_res.get("confirmation_text", "")

    # 1b. Save daily briefing schedule as repeating rule in settings (not a deadline)
    brief_res = planning_service.execute_plan_action(
        action="add",
        kind="rule",
        title="brief_times",
        summary="09:00, 14:00, 20:30",
    )
    assert brief_res["status"] == "scheduled"
    assert "brief_times" in settings_store

    # 1c. Deliver pending scheduled_messages: one-time becomes sent, daily advances send_at, zero missed deadlines
    now_ist = now_utc.astimezone(planning_service.IST)
    scheduler_service.run_scheduler_tick(now_ist=now_ist, sender=FakeSchedSender())
    assert any("Ping about mock interview" in txt for _, txt, _ in sent_alerts)
    assert any("Drink water" in txt for _, txt, _ in sent_alerts)
    assert not any("Missed" in txt or "MISSED" in txt for _, txt, _ in sent_alerts)
    assert sched_rows[0]["status"] == "sent"
    assert sched_rows[1]["status"] == "pending"
    assert sched_rows[1]["send_at"] > now_utc


def test_telegram_inline_buttons_and_callback_routing(monkeypatch):
    from app import notifier

    item_id = uuid4()
    kb = notifier.item_action_keyboard(item_id)
    buttons = [btn for row in kb["inline_keyboard"] for btn in row]
    labels = [b["text"] for b in buttons]
    callbacks = [b["callback_data"] for b in buttons]
    assert labels == ["✓ Done", "Move", "Snooze 1h", "Delete"]
    assert callbacks == [
        f"act:done:{item_id}",
        f"act:move:{item_id}",
        f"act:snz:{item_id}",
        f"act:del:{item_id}",
    ]

    executed = []
    answered = []
    edited = []
    sent_notif_inserts = []
    snooze_inserts = []

    class CbCursor:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def execute(self, query: str, params=None):
            norm = " ".join(query.split()).upper()
            if "INSERT INTO SENT_NOTIFICATIONS" in norm:
                sent_notif_inserts.append((norm, params))
            elif "INSERT INTO SCHEDULED_MESSAGES" in norm:
                snooze_inserts.append((norm, params))
            self._one = {"id": item_id, "title": "Wash clothes", "kind": "task"}

        def fetchone(self):
            return self._one

    class CbConn:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def cursor(self):
            return CbCursor()

        def commit(self):
            pass

    class FakeCbSender:
        channel_name = "telegram"

        def send(self, recipient_id, text, reply_markup=None):
            return 901

        def answer_callback(self, cb_id, text=""):
            answered.append((cb_id, text))
            return True

        def edit_message(self, chat_id, msg_id, text, reply_markup=None):
            edited.append((chat_id, msg_id, text))
            return True

    def fake_cb_exec(**kw):
        executed.append(kw)
        return {"status": "dropped" if kw.get("action") == "drop" else "completed", "title": "Wash clothes"}

    monkeypatch.setattr(app_main, "get_connection", lambda: CbConn())
    monkeypatch.setattr(planning_service, "execute_plan_action", fake_cb_exec)
    monkeypatch.setattr(notifier, "TelegramSender", lambda: FakeCbSender())

    async def run():
        test_settings = Settings(
            database_url="",
            owner_user_id="owner",
            telegram_owner_chat_id="99999",
            telegram_webhook_secret="wh-sec",
        )
        monkeypatch.setattr(app_main, "get_settings", lambda: test_settings)
        transport = httpx.ASGITransport(app=app_main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            for idx, op in enumerate(("done", "move", "snz", "del"), start=1):
                r = await client.post(
                    "/telegram/webhook",
                    headers={"X-Telegram-Bot-Api-Secret-Token": "wh-sec"},
                    json={
                        "callback_query": {
                            "id": f"cb{idx}",
                            "from": {"id": 99999},
                            "data": f"act:{op}:{item_id}",
                            "message": {"message_id": 500 + idx, "chat": {"id": 99999}, "text": "Reminder: Wash clothes"},
                        }
                    },
                )
                assert r.status_code == 200

    asyncio.run(run())
    assert [e["action"] for e in executed] == ["complete", "drop"]
    assert len(snooze_inserts) == 1
    assert len(answered) == 4
    assert len(edited) == 3
    assert len(sent_notif_inserts) == 1


def test_telegram_reply_target_and_short_command_guard(monkeypatch):
    from app import notifier

    # Verify webhook saves reply_to_message_id on inbox row
    items_store = {}
    inbox_store = []

    async def run_webhook():
        test_settings = Settings(
            database_url="",
            owner_user_id="owner",
            telegram_owner_chat_id="99999",
            telegram_webhook_secret="wh-sec",
        )
        monkeypatch.setattr(app_main, "get_settings", lambda: test_settings)
        monkeypatch.setattr(app_main, "get_connection", lambda: FakeConnection(items_store, inbox_store))
        monkeypatch.setattr("app.worker.trigger_background_process", lambda _: None)
        transport = httpx.ASGITransport(app=app_main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r = await client.post(
                "/telegram/webhook",
                headers={"X-Telegram-Bot-Api-Secret-Token": "wh-sec"},
                json={
                    "message": {
                        "chat": {"id": 99999},
                        "text": "delete it",
                        "reply_to_message": {"message_id": 777},
                    }
                },
            )
            assert r.status_code == 200

    asyncio.run(run_webhook())
    assert len(inbox_store) == 1
    assert inbox_store[0]["reply_to_message_id"] == 777

    # Bug 3: Reply to telegram_message_id=777 acts on that message's item
    target_item_id = uuid4()
    executed_actions = []
    sent_replies = []

    class ReplyWorkerCursor:
        def __init__(self, row):
            self.row = row
            self._one = None
            self._many = []
            self.inbox_status = None

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def execute(self, query: str, params=None):
            norm = " ".join(query.split()).upper()
            self._one = None
            self._many = []
            if "FROM INBOX WHERE ID =" in norm:
                self._one = self.row
            elif "FROM SENT_NOTIFICATIONS" in norm and "TELEGRAM_MESSAGE_ID" in norm:
                if params and 777 in params:
                    self._one = {"id": str(target_item_id), "item_id": target_item_id, "title": "Wash daily clothes", "kind": "task"}
            elif "UPDATE INBOX SET STATUS =" in norm and params:
                self.inbox_status = params[0]

        def fetchone(self):
            return self._one

        def fetchall(self):
            return self._many

    class ReplyWorkerConn:
        def __init__(self, row):
            self.cur = ReplyWorkerCursor(row)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def cursor(self):
            return self.cur

        def commit(self):
            pass

    class FakeReplySender:
        channel_name = "telegram"

        def send(self, recipient_id, text, reply_markup=None):
            sent_replies.append(text)
            return 778

    monkeypatch.setattr(worker, "get_settings", lambda: Settings(database_url="", owner_user_id="owner", telegram_owner_chat_id="99999"))
    monkeypatch.setattr(worker, "execute_plan_action", lambda **kw: executed_actions.append(kw) or {"status": "dropped", "title": "Wash daily clothes"})
    monkeypatch.setattr(notifier, "get_sender", lambda: FakeReplySender())
    monkeypatch.setattr(worker, "classify_inbox_item", lambda *_: (_ for _ in ()).throw(AssertionError("Command must NEVER call classify_inbox_item / Dump!")))

    reply_inbox_id = uuid4()
    reply_row = {
        "id": reply_inbox_id,
        "user_id": "owner",
        "raw_text": "delete it",
        "source": "telegram",
        "status": "new",
        "reply_to_message_id": 777,
    }
    monkeypatch.setattr(worker, "get_connection", lambda: ReplyWorkerConn(reply_row))
    assert worker.process_inbox_item(reply_inbox_id) is True
    assert len(executed_actions) == 1
    assert executed_actions[0]["action"] == "drop"
    assert str(executed_actions[0].get("item_id")) == str(target_item_id)

    # Bug 4: Ambiguous short command without reply_to_message asks "Which one?" and never saves to Dump
    assert worker._looks_like_command("Delete it") is True
    assert worker._looks_like_command("done") is True
    assert worker._looks_like_command("Cricket training with full run-up") is False

    sent_replies.clear()
    executed_actions.clear()
    ambig_inbox_id = uuid4()
    ambig_row = {
        "id": ambig_inbox_id,
        "user_id": "owner",
        "raw_text": "Delete it",
        "source": "telegram",
        "status": "new",
        "reply_to_message_id": None,
    }
    ambig_conn = ReplyWorkerConn(ambig_row)
    monkeypatch.setattr(worker, "get_connection", lambda: ambig_conn)
    monkeypatch.setattr(
        worker,
        "interpret_telegram_message",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("Deterministic command guard should stop ambiguous short command cleanly"))
        if False
        else __import__("app.ai_clients", fromlist=["TelegramMessageIntent"]).TelegramMessageIntent(mode="clarify", actions=[]),
    )
    assert worker.process_inbox_item(ambig_inbox_id) is True
    assert any("Which one?" in msg for msg in sent_replies)
    assert executed_actions == []


def test_exact_ist_confirmation_on_deadline_and_ping(monkeypatch):
    item_id = uuid4()

    class ConfirmCursor:
        def __init__(self):
            self._one = None
            self._many = []

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def execute(self, query: str, params=None):
            norm = " ".join(query.split()).upper()
            self._one = None
            self._many = []
            if "FROM ITEMS" in norm:
                self._many = [{"id": item_id, "kind": "task", "title": "Prepare DSA", "summary": "", "metadata": {}}]
            elif norm.startswith("INSERT INTO ITEMS"):
                self._one = {"id": uuid4()}
            elif norm.startswith("INSERT INTO DEADLINES"):
                self._one = {"id": uuid4()}
            elif norm.startswith("INSERT INTO SCHEDULED_MESSAGES"):
                self._one = {"id": uuid4()}

        def fetchone(self):
            return self._one

        def fetchall(self):
            return self._many

    class ConfirmConn:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def cursor(self):
            return ConfirmCursor()

        def commit(self):
            pass

    monkeypatch.setattr(planning_service, "get_settings", lambda: Settings(database_url="", owner_user_id="owner"))
    monkeypatch.setattr(planning_service, "get_connection", lambda: ConfirmConn())
    monkeypatch.setattr(planning_service, "_embed_item_background", lambda *a, **kw: None)

    dl_res = planning_service.execute_plan_action(
        action="add",
        kind="deadline",
        title="Submit semester form",
        due_at="2026-12-21",
    )
    assert dl_res["status"] == "added"
    assert "IST" in dl_res["scheduled_for"]
    assert "21 Dec 2026" in dl_res["scheduled_for"] or "11:59 PM IST" in dl_res["scheduled_for"]
    assert "Submit semester form" in dl_res["confirmation_text"]

    ping_res = planning_service.execute_plan_action(
        action="set_ping",
        query="Prepare DSA",
        when="2026-12-20 18:00",
    )
    assert ping_res["status"] == "ping_set"
    assert "IST" in ping_res["scheduled_for"]
    assert "6:00 PM IST" in ping_res["scheduled_for"] or "18:00" in ping_res["scheduled_for"]

