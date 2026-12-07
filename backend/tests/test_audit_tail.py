"""Deleting the newest audit rows fails verification (docs/RED-TEAM.md, audit-log finding).

Before the red-team audit, the hash chain caught an edited or re-linked row but not a
deleted tail: drop the newest N rows and what is left still links from genesis, so
GET /api/audit/verify said ok. The head anchor, written outside the database after every
commit that appends audit rows, now records the newest (row id, row hash); verification
requires the chain to still contain it.

Each test uses its own SQLite file with no append-only triggers: the attacker already
dropped them, which is the threat the anchor exists for.
"""

from __future__ import annotations

import base64
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from backstop.api import audit as audit_api
from backstop.api.ratelimit import TokenBucket
from backstop.core import audit
from backstop.db import Base, get_session
from backstop.main import app


def auth(user: str) -> dict[str, str]:
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{user}".encode()).decode()}


def _append(session, n: int, start: int = 0) -> None:
    for i in range(start, start + n):
        audit.record(session, actor="system:tests", event_type="task.opened", entity_type="review_task",
                     entity_id=f"t{i}", payload={"i": i})
    session.commit()


def _new_db(path):
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    Base.metadata.create_all(engine)
    return engine, sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
def unguarded(tmp_path):
    engine, factory = _new_db(tmp_path / "chain.db")
    yield factory, tmp_path / "chain.db.audit-head.json"
    engine.dispose()


def _full(session) -> dict:
    return audit.verify_chain(session, head=audit.head_anchor(session))


def test_every_commit_that_appends_audit_rows_moves_the_anchor(unguarded):
    factory, anchor_file = unguarded
    with factory() as session:
        _append(session, 5)
        doc = json.loads(anchor_file.read_text(encoding="utf-8"))
        tip = audit.verify_chain(session)
        assert (doc["head_id"], doc["head_hash"]) == (tip["tip_id"], tip["tip"])
        _append(session, 3, start=5)
        assert json.loads(anchor_file.read_text(encoding="utf-8"))["head_id"] == tip["tip_id"] + 3


def test_deleting_the_newest_rows_fails_verification(unguarded):
    factory, _ = unguarded
    with factory() as session:
        _append(session, 40)
        assert _full(session)["ok"]
        session.execute(text("DELETE FROM audit_events WHERE id > 10"))
        session.commit()

        # The links alone still hold: this is the gap the anchor closes.
        assert audit.verify_chain(session)["ok"] is True
        result = _full(session)
        assert result["ok"] is False and result["checked"] == 10
        assert "the newest audit rows were deleted" in result["reason"]
        assert result["head_anchor"]["through_id"] == 40


def test_rows_appended_after_a_deletion_do_not_hide_it(unguarded):
    """SQLite reuses the deleted ids, so the anchored id exists again with a different hash."""
    factory, anchor_file = unguarded
    with factory() as session:
        _append(session, 20)
        session.execute(text("DELETE FROM audit_events WHERE id > 15"))
        session.commit()
        _append(session, 10, start=100)
        assert json.loads(anchor_file.read_text(encoding="utf-8"))["head_id"] == 20, "the anchor must not move past the gap"
        result = _full(session)
        assert result["ok"] is False and "row 20 no longer carries the hash" in result["reason"]


def test_wiping_the_whole_log_fails_verification(unguarded):
    factory, _ = unguarded
    with factory() as session:
        _append(session, 5)
        session.execute(text("DELETE FROM audit_events"))
        session.commit()
        result = _full(session)
        assert result["ok"] is False and result["checked"] == 0


def test_a_fresh_database_replaces_an_anchor_from_an_old_chain(tmp_path):
    """Recreating the database (a new chain, new first row) is not tampering."""
    path = tmp_path / "reset.db"
    engine, factory = _new_db(path)
    with factory() as session:
        _append(session, 5)
    engine.dispose()
    path.unlink()
    engine, factory = _new_db(path)
    with factory() as session:
        _append(session, 2, start=50)
        result = _full(session)
        assert result["ok"] is True and result["head_anchor"]["through_id"] == 2
    engine.dispose()


def test_the_full_verify_endpoint_reports_a_deleted_tail(seeded, unguarded):
    factory, _ = unguarded
    with factory() as session:
        _append(session, 12)
        session.execute(text("DELETE FROM audit_events WHERE id > 4"))
        session.commit()

    def private_session():
        with factory() as s:
            yield s

    app.dependency_overrides[get_session] = private_session
    try:
        with TestClient(app) as client:
            body = client.get("/api/audit/verify", headers=auth("analyst")).json()
    finally:
        app.dependency_overrides.pop(get_session, None)
    assert body["ok"] is False and "the newest audit rows were deleted" in body["reason"]


def test_full_verification_is_rate_limited_per_user(seeded, monkeypatch):
    monkeypatch.setattr(audit_api, "VERIFY_LIMIT", TokenBucket(capacity=6, per_seconds=60, clock=lambda: 0.0))
    with TestClient(app) as client:
        codes = [client.get("/api/audit/verify", headers=auth("analyst")).status_code for _ in range(7)]
        assert codes == [200] * 6 + [429]
        refused = client.get("/api/audit/verify", headers=auth("analyst"))
        assert refused.headers["Retry-After"] == "10" and "6 per minute" in refused.json()["detail"]
        assert client.get("/api/audit/verify", headers=auth("engineer")).status_code == 200
