"""Parallel writes on SQLite wait their turn or answer 503, never 500 (docs/RED-TEAM.md).

Before the red-team audit, six parallel identical POST /api/runs gave one 500:
`sqlite3.OperationalError: database is locked`. A transaction that read first and wrote
later could not wait for SQLite's single write lock; it failed at once. Now a request
that may write takes the lock up front (BEGIN IMMEDIATE) and waits for it, and a wait
that runs out is a 503 with Retry-After.

Runs against a private SQLite file built by the app's own engine factory, so these runs
do not land in the shared test database.
"""

from __future__ import annotations

import base64
import collections
import sqlite3
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from backstop import db
from backstop.core import audit
from backstop.core.rules_loader import load_rules
from backstop.db import Base, get_session, install_append_only_guard
from backstop.harness import runner
from backstop.main import app


def auth(user: str) -> dict[str, str]:
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{user}".encode()).decode()}


def _private_app_db(path, settings):
    engine = db._make_engine(f"sqlite:///{path.as_posix()}")
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        install_append_only_guard(conn)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        load_rules(session, settings.rules_dir, actor="tests")
        runner.seed_models(session)
        runner.seed_workflow(session)
        runner.seed_contracts(session, settings.contracts_dir)
        runner.seed_corpus(session)
        session.commit()
    return engine, factory


@pytest.fixture
def private_db(tmp_path, settings):
    engine, factory = _private_app_db(tmp_path / "parallel.db", settings)

    def private_session():
        with factory() as s:
            yield s

    app.dependency_overrides[get_session] = private_session
    yield tmp_path / "parallel.db", factory
    app.dependency_overrides.pop(get_session, None)
    engine.dispose()


@contextmanager
def _client() -> Iterator[TestClient]:
    """A client that skips the app's startup: entering a TestClient runs it (schema checks
    on the shared test database), and parallel threads must not race on that."""
    yield TestClient(app)


def _start_run(day: int):
    with _client() as client:
        r = client.post("/api/runs", headers=auth("engineer"),
                        json={"prompt_version": 2, "model_id": "sim-small", "rule_date": f"2026-11-{day:02d}",
                              "trigger": "MANUAL", "adapter": "simulated", "limit": 10})
        return r.status_code, r.json()


def test_parallel_run_requests_all_complete(private_db):
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(_start_run, range(2, 10)))
    assert collections.Counter(code for code, _ in results) == {200: 8}, results
    _, factory = private_db
    with factory() as session:
        assert audit.verify_chain(session, head=audit.head_anchor(session))["ok"]


def test_parallel_identical_run_requests_run_once(private_db):
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(_start_run, [20] * 6))
    assert [code for code, _ in results] == [200] * 6, results
    assert len({body["id"] for _, body in results}) == 1
    assert sorted(body["deduplicated"] for _, body in results) == [False] + [True] * 5


def test_a_write_lock_held_too_long_is_a_503_with_retry_after(tmp_path, settings, monkeypatch):
    """Someone else holds SQLite's write lock past the busy timeout: the request is refused
    cleanly and can be retried, instead of a 500 with a driver traceback."""
    monkeypatch.setattr(db, "SQLITE_BUSY_TIMEOUT_S", 0.3)
    path = tmp_path / "held.db"
    engine, factory = _private_app_db(path, settings)

    def private_session():
        with factory() as s:
            yield s

    app.dependency_overrides[get_session] = private_session
    holder = sqlite3.connect(path, isolation_level=None)
    try:
        holder.execute("BEGIN IMMEDIATE")
        with _client() as client:
            refused = client.post("/api/admin/audit-checkpoints", headers=auth("admin"))
            assert refused.status_code == 503
            assert refused.headers["Retry-After"] == "5"
            assert "busy with another write" in refused.json()["detail"]
            # A GET that writes an audit row (the access review) is refused the same way.
            assert client.get("/api/admin/access", headers=auth("admin")).status_code == 503
            # Pure reads are not blocked by a writer (WAL).
            assert client.get("/api/runs", headers=auth("analyst")).status_code == 200
            holder.execute("ROLLBACK")
            assert client.post("/api/admin/audit-checkpoints", headers=auth("admin")).status_code == 201
    finally:
        holder.close()
        app.dependency_overrides.pop(get_session, None)
        engine.dispose()


def test_an_audit_append_that_cannot_get_the_chain_lock_is_refused_not_forked(private_db, monkeypatch):
    """Before: after a 10 s wait the append went ahead unlocked, so two writers could read
    the same tip and fork the chain. Now it is refused with a 503."""
    monkeypatch.setattr(audit, "_SQLITE_LOCK_TIMEOUT_S", 0.2)
    taken = audit._SQLITE_CHAIN_LOCK.acquire(timeout=5)
    assert taken
    try:
        with _client() as client:
            r = client.post("/api/admin/audit-checkpoints", headers=auth("admin"))
            assert r.status_code == 503 and "busy with another write" in r.json()["detail"]
    finally:
        audit._SQLITE_CHAIN_LOCK.release()
    with _client() as client:
        assert client.post("/api/admin/audit-checkpoints", headers=auth("admin")).status_code == 201


def test_a_get_that_audits_waits_for_the_write_lock_instead_of_failing(private_db):
    """An access review (a GET that writes its own audit row) racing a stream of writers."""
    stop = threading.Event()

    def writer():
        with _client() as client:
            while not stop.is_set():
                client.post("/api/admin/audit-checkpoints", headers=auth("admin"))

    threads = [threading.Thread(target=writer) for _ in range(3)]
    for t in threads:
        t.start()
    try:
        with _client() as client:
            codes = [client.get("/api/admin/access", headers=auth("admin")).status_code for _ in range(15)]
    finally:
        stop.set()
        for t in threads:
            t.join()
    assert codes == [200] * 15
