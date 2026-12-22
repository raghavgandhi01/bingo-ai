"""Offline golden evaluation suite for deterministic Bingo AI components.

Runs fully offline with zero live database, LLM, or Telegram calls, and prints a
pass/fail summary grouped by failure_category (agent / tool / data).
Note: pgvector cosine filtering in `_check_duplicates` is simulated in-memory
using the SQL threshold (>= 0.85) and LIMIT parsed directly from the real query.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
from pathlib import Path
from uuid import uuid4

import httpx
from pydantic import ValidationError
import pytest

from app import main as app_main
from app import notifier, planning_service, worker
from app.ai_clients import TelegramMessageIntent, TelegramPlanAction
from app.config import Settings

GOLDEN_PATH = Path(__file__).with_name("golden_eval.json")
GOLDEN_CASES = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
VALID_CATEGORIES = ("agent", "tool", "data")

_CATEGORY_RESULTS: dict[str, dict[str, int]] = {
    cat: {"passed": 0, "failed": 0} for cat in VALID_CATEGORIES
}


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _parse_vec(vec_str: str) -> list[float]:
    return [float(part) for part in vec_str.strip("[]").split(",") if part.strip()]


@pytest.fixture(scope="module", autouse=True)
def _print_golden_summary(request):
    for cat in VALID_CATEGORIES:
        _CATEGORY_RESULTS[cat] = {"passed": 0, "failed": 0}
    yield
    total_pass = sum(v["passed"] for v in _CATEGORY_RESULTS.values())
    total_fail = sum(v["failed"] for v in _CATEGORY_RESULTS.values())
    lines = [
        "",
        "=== Golden Eval Summary (offline deterministic suite) ===",
    ]
    for cat in VALID_CATEGORIES:
        p = _CATEGORY_RESULTS[cat]["passed"]
        f = _CATEGORY_RESULTS[cat]["failed"]
        lines.append(f"  {cat:<6}: {p} passed, {f} failed (total {p + f})")
    lines.append(f"  TOTAL : {total_pass} passed, {total_fail} failed (total {total_pass + total_fail})")
    lines.append("=========================================================")
    reporter = request.config.pluginmanager.get_plugin("terminalreporter")
    if reporter is not None:
        for line in lines:
            reporter.write_line(line)
    else:
        print("\n".join(lines), flush=True)


def test_golden_dataset_schema_is_valid():
    assert 25 <= len(GOLDEN_CASES) <= 30
    seen_ids = set()
    for case in GOLDEN_CASES:
        assert {"id", "component", "input", "expected", "failure_category"}.issubset(case.keys())
        assert case["id"] not in seen_ids
        seen_ids.add(case["id"])
        assert case["failure_category"] in VALID_CATEGORIES


def _run_fallback_dump_case(case: dict) -> None:
    inp = case["input"]
    exp = case["expected"]
    if exp.get("raises") == "ValidationError":
        with pytest.raises(ValidationError) as exc_info:
            worker._fallback_dump_item(inp["raw_text"], inp["error_msg"])
        if "error_contains" in exp:
            assert exp["error_contains"] in str(exc_info.value)
        return
    res = worker._fallback_dump_item(inp["raw_text"], inp["error_msg"])
    assert res.department == exp["department"]
    assert res.kind == exp["kind"]
    assert res.tags == exp["tags"]
    assert res.labels == exp["labels"]
    assert res.due_date == exp["due_date"]
    assert res.people == exp["people"]
    assert res.goal_hint == exp["goal_hint"]
    if "title" in exp:
        assert res.title == exp["title"]
    if "title_len" in exp:
        assert len(res.title) == exp["title_len"]
    if "title_ends_with" in exp:
        assert res.title.endswith(exp["title_ends_with"])
    if "summary" in exp:
        assert res.summary == exp["summary"]
    if "summary_len" in exp:
        assert len(res.summary) == exp["summary_len"]


def _run_deterministic_split_case(case: dict) -> None:
    inp = case["input"]
    exp = case["expected"]
    tiny, steps = planning_service._deterministic_split(inp["title"])
    assert tiny == exp["tiny_first_step"]
    assert steps == exp["sub_steps"]


def _run_duplicate_detection_case(case: dict) -> None:
    inp = case["input"]
    exp = case["expected"]
    new_item_id = uuid4()
    id_map = {"self": new_item_id}
    candidates = []
    for row in inp["candidates"]:
        cid = id_map.get(row["id"]) or uuid4()
        candidates.append(
            {
                "id": cid,
                "user_id": row["user_id"],
                "title": row["title"],
                "embedding": row["embedding"],
            }
        )

    queries: list[str] = []
    proposals: list[dict] = []

    class FakeDupCursor:
        def __init__(self):
            self._rows: list[dict] = []

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def execute(self, query: str, params=None):
            norm = " ".join(query.split())
            queries.append(norm)
            upper = norm.upper()
            self._rows = []
            if upper.startswith("SELECT ID, TITLE"):
                assert "1 - (EMBEDDING <=> %S::VECTOR)" in upper
                assert "ID <> %S" in upper
                assert "EMBEDDING IS NOT NULL" in upper
                thresh_match = re.search(r">=\s*(\d+\.\d+)", norm)
                limit_match = re.search(r"LIMIT\s+(\d+)", upper)
                assert thresh_match and limit_match
                threshold = float(thresh_match.group(1))
                limit = int(limit_match.group(1))
                query_vec = _parse_vec(params[0])
                user_id = params[1]
                exclude_id = params[2]
                scored = []
                for c in candidates:
                    if c["user_id"] != user_id or c["id"] == exclude_id or c["embedding"] is None:
                        continue
                    sim = _cosine_similarity(query_vec, c["embedding"])
                    if sim >= threshold:
                        scored.append({"id": c["id"], "title": c["title"], "similarity": sim})
                scored.sort(key=lambda r: r["similarity"], reverse=True)
                self._rows = scored[:limit]
            elif upper.startswith("INSERT INTO DUPLICATE_PROPOSALS"):
                status_match = re.search(r"'(\w+)'\s*\)$", norm)
                proposals.append(
                    {
                        "user_id": params[0],
                        "item_a_id": params[1],
                        "item_b_id": params[2],
                        "similarity": params[3],
                        "reason": params[4],
                        "status": status_match.group(1) if status_match else None,
                    }
                )

        def fetchall(self):
            return self._rows

    class FakeDupConn:
        def cursor(self):
            return FakeDupCursor()

    vec_str = worker._vector_literal(inp["vec"])
    worker._check_duplicates(FakeDupConn(), inp["user_id"], new_item_id, vec_str)

    assert len(queries) == exp["query_count"] + len(proposals)
    expected_titles = exp["proposal_titles"]
    actual_titles = [
        p["reason"].split("'", 2)[1] for p in proposals
    ]
    assert actual_titles == expected_titles
    if exp["status"] is not None:
        assert all(p["status"] == exp["status"] for p in proposals)
    if "min_similarity" in exp:
        assert all(p["similarity"] >= exp["min_similarity"] for p in proposals)


def _run_command_guard_case(case: dict) -> None:
    assert worker._looks_like_command(case["input"]["raw_text"]) is case["expected"]["is_command"]


def _run_telegram_routing_case(case: dict, monkeypatch) -> None:
    inp = case["input"]
    exp = case["expected"]
    replied_item = None
    if inp.get("replied_item"):
        replied_item = {
            "id": str(uuid4()),
            "kind": inp["replied_item"]["kind"],
            "title": inp["replied_item"]["title"],
        }

    executed_calls: list[dict] = []
    scheduled_inserts: list[tuple] = []
    llm_called = {"value": False}

    class FakeRoutingCursor:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def execute(self, query: str, params=None):
            upper = " ".join(query.split()).upper()
            if upper.startswith("INSERT INTO SCHEDULED_MESSAGES"):
                scheduled_inserts.append((upper, params))

        def fetchall(self):
            return []

        def fetchone(self):
            return None

    class FakeRoutingConn:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def cursor(self):
            return FakeRoutingCursor()

        def commit(self):
            pass

    monkeypatch.setattr(worker, "_resolve_replied_item", lambda user_id, msg_id: replied_item)
    monkeypatch.setattr(worker, "get_connection", lambda: FakeRoutingConn())
    monkeypatch.setattr(
        worker,
        "execute_plan_action",
        lambda **kw: executed_calls.append(kw) or inp.get("exec_return", {"status": "error"}),
    )

    def fake_interpret(*args, **kwargs):
        llm_called["value"] = True
        if inp.get("llm_raises"):
            raise RuntimeError("Groq offline")
        intent_spec = inp["llm_intent"]
        return TelegramMessageIntent(
            mode=intent_spec["mode"],
            actions=[TelegramPlanAction(**a) for a in intent_spec.get("actions", [])],
        )

    monkeypatch.setattr(worker, "interpret_telegram_message", fake_interpret)

    reply_msg_id = 555 if replied_item else None
    outcome, reply_msg = worker._try_execute_telegram_actions("owner", inp["raw_text"], reply_msg_id)
    assert outcome == exp["outcome"]
    if exp["reply_contains"] is None:
        assert reply_msg is None
    else:
        assert reply_msg is not None and exp["reply_contains"] in reply_msg
    if "called_action" in exp:
        assert len(executed_calls) == 1
        assert executed_calls[0]["action"] == exp["called_action"]
    if "scheduled_insert_count" in exp:
        assert len(scheduled_inserts) == exp["scheduled_insert_count"]
    if "llm_called" in exp:
        assert llm_called["value"] is exp["llm_called"]


def _run_telegram_webhook_auth_case(case: dict, monkeypatch) -> None:
    inp = case["input"]
    exp = case["expected"]
    inbox_store: list[dict] = []

    class FakeAuthCursor:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def execute(self, query: str, params=None):
            inbox_store.append({"query": query, "params": params})

        def fetchone(self):
            return {"id": uuid4()}

    class FakeAuthConn:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def cursor(self):
            return FakeAuthCursor()

        def commit(self):
            pass

    class SilentSender:
        channel_name = "telegram"

        def send(self, *args, **kwargs):
            return True

        def answer_callback(self, *args, **kwargs):
            return True

        def edit_message(self, *args, **kwargs):
            return True

    test_settings = Settings(
        database_url="",
        owner_api_token="ci-dummy-token",
        owner_user_id="owner",
        telegram_owner_chat_id="99999",
        telegram_webhook_secret="wh-sec",
    )
    monkeypatch.setattr(app_main, "get_settings", lambda: test_settings)
    monkeypatch.setattr(app_main, "get_connection", lambda: FakeAuthConn())
    monkeypatch.setattr(notifier, "TelegramSender", lambda: SilentSender())
    monkeypatch.setattr(worker, "trigger_background_process", lambda _: None)

    async def invoke():
        transport = httpx.ASGITransport(app=app_main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(
                "/telegram/webhook",
                headers={"X-Telegram-Bot-Api-Secret-Token": inp["secret_header"]},
                json=inp["payload"],
            )

    resp = asyncio.run(invoke())
    assert resp.status_code == exp["status_code"]
    assert len(inbox_store) == exp["inbox_count"]
    if "body_status" in exp:
        assert resp.json().get("status") == exp["body_status"]
    if "body_reason" in exp:
        assert resp.json().get("reason") == exp["body_reason"]


_RUNNERS = {
    "fallback_dump": lambda c, m: _run_fallback_dump_case(c),
    "deterministic_split": lambda c, m: _run_deterministic_split_case(c),
    "duplicate_detection": lambda c, m: _run_duplicate_detection_case(c),
    "command_guard": lambda c, m: _run_command_guard_case(c),
    "telegram_routing": _run_telegram_routing_case,
    "telegram_webhook_auth": _run_telegram_webhook_auth_case,
}


@pytest.mark.parametrize("case", GOLDEN_CASES, ids=[c["id"] for c in GOLDEN_CASES])
def test_golden_eval_case(case: dict, monkeypatch):
    cat = case["failure_category"]
    runner = _RUNNERS[case["component"]]
    try:
        runner(case, monkeypatch)
    except Exception:
        _CATEGORY_RESULTS[cat]["failed"] += 1
        raise
    _CATEGORY_RESULTS[cat]["passed"] += 1
