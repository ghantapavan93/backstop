"""The status rail's chain badge runs the full check (third external review).

The badge used to re-hash only rows appended since its last poll. A reviewer dropped the
append-only trigger, changed the actor on row 500, and the badge still said verified while
GET /api/audit/verify said broken at row 500. The badge now runs the same full check as
that endpoint, so the two cannot disagree.

Each test uses its own SQLite file with no append-only triggers: the attacker already
dropped them.
"""

from __future__ import annotations

import base64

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


def _append(session, n: int) -> None:
    for i in range(n):
        audit.record(session, actor="system:tests", event_type="task.opened", entity_type="review_task",
                     entity_id=f"t{i}", payload={"i": i})
    session.commit()


@pytest.fixture
def unguarded_db(tmp_path):
    """A database without the append-only triggers."""
    engine = create_engine(f"sqlite:///{(tmp_path / 'chain.db').as_posix()}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    yield factory
    engine.dispose()


@pytest.fixture
def client_on(seeded, unguarded_db, monkeypatch):
    """A test client whose requests read the unguarded database."""
    monkeypatch.setattr(audit_api, "VERIFY_LIMIT", TokenBucket(capacity=100, per_seconds=60))

    def private_session():
        with unguarded_db() as s:
            yield s

    app.dependency_overrides[get_session] = private_session
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_session, None)


def _badge(client) -> dict:
    r = client.get("/api/status", headers=auth("analyst"))
    assert r.status_code == 200, r.text
    return r.json()["audit_chain"]


def _verify(client) -> dict:
    r = client.get("/api/audit/verify", headers=auth("analyst"))
    assert r.status_code == 200, r.text
    return r.json()


def test_the_badge_says_broken_after_row_500_is_edited(unguarded_db, client_on):
    """The review's probe: the badge has already verified the chain, then row 500 changes."""
    with unguarded_db() as session:
        _append(session, 600)
    before = _badge(client_on)
    assert before["verified"] is True and before["rows"] == 600

    with unguarded_db() as session:
        session.execute(text("UPDATE audit_events SET actor = 'someone-else' WHERE id = 500"))
        session.commit()

    full = _verify(client_on)
    assert full["ok"] is False and full["first_broken_id"] == 500 and full["reason"] == "row content changed"
    badge = _badge(client_on)
    assert badge["verified"] is False, "the badge must not say verified while the full check says broken"
    assert badge["first_broken_id"] == 500 and badge["rows"] == 499


def test_the_badge_and_the_full_check_agree_on_a_deleted_tail(unguarded_db, client_on):
    with unguarded_db() as session:
        _append(session, 40)
    assert _badge(client_on)["verified"] is True
    with unguarded_db() as session:
        session.execute(text("DELETE FROM audit_events WHERE id > 30"))
        session.commit()
    full = _verify(client_on)
    assert full["ok"] is False and "the newest audit rows were deleted" in full["reason"]
    assert _badge(client_on)["verified"] is False


def test_the_badge_counts_rows_appended_after_a_check(unguarded_db, client_on):
    with unguarded_db() as session:
        _append(session, 5)
    assert _badge(client_on)["rows"] == 5
    with unguarded_db() as session:
        _append(session, 2)
    assert _badge(client_on) == {"verified": True, "rows": 7, "first_broken_id": None}
