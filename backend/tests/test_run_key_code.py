"""A run is reused only when the code that scored it is unchanged.

The run key used to hash ``contracts.yaml`` and nothing else. An independent review
weakened a check in memory and re-submitted an identical run: it came back
``deduplicated`` with the old verdicts, so a change to a check's logic could hide behind
a cache hit. The key's contract-set hash now also covers the source of the verdict code
(``runner.verdict_code_modules``).

These tests simulate "a developer edited the check and restarted": the check's behaviour
is replaced and its module path points at an edited copy of its source. Runs use a
throwaway SQLite database so the shared test database keeps its runs.
"""

from __future__ import annotations

import tempfile
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backstop.core.rules_loader import load_rules
from backstop.db import Base, install_append_only_guard
from backstop.harness import contracts as ct
from backstop.harness import runner

RULE_DATE = date(2026, 10, 1)


@pytest.fixture
def db(settings):
    path = Path(tempfile.mkdtemp(prefix="backstop-runkey-")) / "runkey.db"
    engine = create_engine(f"sqlite:///{path.as_posix()}", connect_args={"check_same_thread": False})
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
    yield factory
    engine.dispose()


def _run(session, settings):
    # sim-small leaks one Medicare number, so C-PII-01 fails exactly once under the real check.
    return runner.execute_run(session, settings, workflow_code="qa-handoff", prompt_version=2, model_id="sim-small",
                              adapter_kind="simulated", rule_date=RULE_DATE, trigger="MODEL", actor="tests")


def _pii_failures(run) -> int:
    return sum(1 for r in run.results if r.contract_version.contract.code == "C-PII-01" and r.outcome == "FAIL")


def _edit_contracts_source(monkeypatch, tmp_path) -> Path:
    """Point the hash at an edited copy of contracts.py, as if the file had been changed."""
    real = runner._module_path("backstop.harness.contracts")
    edited = tmp_path / "contracts.py"
    edited.write_text(real.read_text(encoding="utf-8").replace(
        "def pii_redacted(ctx: CheckContext) -> Verdict:",
        "def pii_redacted(ctx: CheckContext) -> Verdict:\n    return Verdict(\"PASS\")  # weakened", 1),
        encoding="utf-8")
    original = runner._module_path
    monkeypatch.setattr(runner, "_module_path",
                        lambda module: edited if module == "backstop.harness.contracts" else original(module))
    return edited


@pytest.fixture
def edited_contracts_source(monkeypatch, tmp_path):
    return _edit_contracts_source(monkeypatch, tmp_path)


def test_the_hash_follows_contracts_into_its_dependencies():
    modules = runner.verdict_code_modules()
    # contracts.py imports pii and workflow; runner holds the scoring loop and gate_for.
    assert {"backstop.harness.contracts", "backstop.core.pii", "backstop.harness.workflow",
            "backstop.harness.runner"} <= set(modules)
    # The runner's own imports (models, audit, adapters) do not judge and are not followed.
    assert "backstop.models" not in modules and "backstop.core.audit" not in modules


def test_editing_a_check_changes_the_contract_set_hash(settings, edited_contracts_source):
    before = runner.contract_set_hash(settings.contracts_dir)
    edited_contracts_source.write_text(edited_contracts_source.read_text(encoding="utf-8") + "\n# another edit\n",
                                       encoding="utf-8")
    assert runner.contract_set_hash(settings.contracts_dir) != before


def test_line_endings_do_not_change_the_hash(settings, edited_contracts_source):
    before = runner.contract_set_hash(settings.contracts_dir)
    text = edited_contracts_source.read_bytes().replace(b"\r\n", b"\n")
    edited_contracts_source.write_bytes(text.replace(b"\n", b"\r\n"))
    assert runner.contract_set_hash(settings.contracts_dir) == before


def test_a_weakened_check_is_rescored_not_served_from_cache(db, settings, monkeypatch, tmp_path):
    with db() as session:
        first = _run(session, settings)
        assert first.deduplicated is False and _pii_failures(first.run) == 1
        # Nothing changed: the identical request is served from the cache.
        again = _run(session, settings)
        assert again.deduplicated is True and again.run.id == first.run.id

        # Weaken C-PII-01: the behaviour (what the process runs) and the source (what the key hashes).
        monkeypatch.setattr(ct, "REGISTRY", {**ct.REGISTRY, "pii_redacted": lambda ctx: ct.Verdict("PASS")})
        _edit_contracts_source(monkeypatch, tmp_path)

        rescored = _run(session, settings)
        assert rescored.deduplicated is False, "a changed check must not be answered from the cache"
        assert rescored.run.id != first.run.id
        assert rescored.run.contract_set_hash != first.run.contract_set_hash
        assert _pii_failures(rescored.run) == 0  # scored by the new code
        assert _pii_failures(first.run) == 1  # the old run keeps its own verdicts
