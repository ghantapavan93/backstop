"""A run is scored only under the contract set it claims.

The run key hashes ``contracts.yaml`` on disk, but scoring reads the contracts seeded into
the database. An outside review found that editing the YAML without ``backstop seed`` gave a
run whose key named the new contract set while it was gated by the old one, and that a run
with no contracts gated GREEN. ``execute_run`` now refuses both.
"""

from __future__ import annotations

import re
import shutil
import tempfile
from datetime import date
from pathlib import Path

import pytest
import yaml
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backstop.core.rules_loader import load_rules
from backstop.db import Base, install_append_only_guard
from backstop.harness import runner

RULE_DATE = date(2026, 10, 1)


def _make_db(settings, *, with_contracts: bool):
    path = Path(tempfile.mkdtemp(prefix="backstop-seedcheck-")) / "seedcheck.db"
    engine = create_engine(f"sqlite:///{path.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        install_append_only_guard(conn)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        load_rules(session, settings.rules_dir, actor="tests")
        runner.seed_models(session)
        runner.seed_workflow(session)
        if with_contracts:
            runner.seed_contracts(session, settings.contracts_dir)
        runner.seed_corpus(session)
        session.commit()
    return engine, factory


@pytest.fixture
def db(settings):
    engine, factory = _make_db(settings, with_contracts=True)
    yield factory
    engine.dispose()


@pytest.fixture
def db_without_contracts(settings):
    engine, factory = _make_db(settings, with_contracts=False)
    yield factory
    engine.dispose()


@pytest.fixture
def edited_settings(settings, tmp_path):
    """Settings whose contracts.yaml raises the first FLAG contract to BLOCK, not yet seeded."""
    contracts_dir = tmp_path / "contracts"
    shutil.copytree(settings.contracts_dir, contracts_dir)
    yaml_path = contracts_dir / "contracts.yaml"
    text = yaml_path.read_text(encoding="utf-8")
    assert "severity: FLAG" in text, "the fixture needs a FLAG contract to raise"
    yaml_path.write_text(text.replace("severity: FLAG", "severity: BLOCK", 1), encoding="utf-8")
    return settings.model_copy(update={"contracts_dir": contracts_dir})


def _run(session, settings):
    return runner.execute_run(session, settings, workflow_code="qa-handoff", prompt_version=2, model_id="sim-small",
                              adapter_kind="simulated", rule_date=RULE_DATE, trigger="MODEL", actor="tests")


def test_a_seeded_contract_set_runs(db, settings):
    with db() as session:
        assert _run(session, settings).run is not None


def test_an_unseeded_yaml_edit_is_refused(db, edited_settings):
    with db() as session, pytest.raises(ValueError, match="differs from the seeded version"):
        _run(session, edited_settings)


def test_seeding_the_edit_lets_the_run_proceed(db, edited_settings):
    with db() as session:
        runner.seed_contracts(session, edited_settings.contracts_dir)
        session.commit()
        assert _run(session, edited_settings).run is not None


def test_a_run_with_no_seeded_contracts_is_refused(db_without_contracts, settings):
    with db_without_contracts() as session, pytest.raises(ValueError, match="no contracts to score against"):
        _run(session, settings)


def test_a_contract_removed_from_the_yaml_names_the_way_out(db, settings, tmp_path):
    contracts_dir = tmp_path / "contracts"
    shutil.copytree(settings.contracts_dir, contracts_dir)
    doc = yaml.safe_load((contracts_dir / "contracts.yaml").read_text(encoding="utf-8"))
    removed = doc["contracts"].pop()["code"]
    (contracts_dir / "contracts.yaml").write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    edited = settings.model_copy(update={"contracts_dir": contracts_dir})
    with db() as session, pytest.raises(ValueError, match=re.escape(f"missing from contracts.yaml: ['{removed}']")):
        _run(session, edited)
