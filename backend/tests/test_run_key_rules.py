"""A run is reused only when the rules it was scored under are unchanged.

The run key used to carry the rule *date* and nothing about the rules in force on it. An
independent review ran prompt v3 on the recorded 7B outputs at rule date 2027-01-15
(C-TPMO-01: 55 pass, 5 fail), closed v2 of ``tpmo-disclaimer-timing`` on 2026-12-31,
added a v3 with a 10-second timer from 2027-01-01, reloaded the rules, and sent the same
request again. It came back ``deduplicated`` with the old 55/5. The key now carries
``runner.rule_set_hash``: the versions in force at the rule date and the versions the
prompt declares, with their content.

Runs use a throwaway SQLite database and a copy of the rules directory, so the shared
test database and the committed rules are untouched.
"""

from __future__ import annotations

import shutil
import tempfile
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from backstop.core.rules_loader import load_rules
from backstop.db import Base, install_append_only_guard
from backstop.harness import adapters, runner
from backstop.models import PromptVersion

RULE_DATE = date(2027, 1, 15)
MODEL = "ollama/qwen2.5:7b-instruct"
RULE_FILE = "tpmo-disclaimer-timing.yaml"

# v2 closes the day before v3 starts; v3 goes back to a clock, with a 10-second window.
CLOSE_V2 = ("    effective_to: null\n    change_classification: MODIFIES",
            "    effective_to: 2026-12-31\n    change_classification: MODIFIES")
V3 = """  - version: 3
    status: in_force
    effective_from: 2027-01-01
    effective_to: null
    change_classification: MODIFIES
    clause_text: >
      [Test-only version] The TPMO disclaimer must be conveyed within the first
      10 seconds of a sales call.
    summary: Timer basis, 10 seconds (written for this test).
    params:
      basis: timer
      window_seconds: 10
    source_url: https://www.law.cornell.edu/cfr/text/42/422.2267
"""


@pytest.fixture
def rules_dir(settings):
    path = Path(tempfile.mkdtemp(prefix="backstop-rulekey-rules-")) / "rules"
    shutil.copytree(settings.rules_dir, path)
    return path


@pytest.fixture
def db(settings, rules_dir, monkeypatch):
    monkeypatch.setattr(adapters, "_live_adapter", lambda *a, **k: None)  # replay only, never a live call
    path = Path(tempfile.mkdtemp(prefix="backstop-rulekey-")) / "rulekey.db"
    engine = create_engine(f"sqlite:///{path.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        install_append_only_guard(conn)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        load_rules(session, rules_dir, actor="tests")
        runner.seed_models(session)
        runner.seed_workflow(session)
        runner.seed_contracts(session, settings.contracts_dir)
        runner.seed_corpus(session)
        session.commit()
    yield factory
    engine.dispose()


def _run(session, settings):
    return runner.execute_run(session, settings, workflow_code="qa-handoff", prompt_version=3, model_id=MODEL,
                              adapter_kind="cassette", rule_date=RULE_DATE, trigger="RULE", actor="tests")


def _tpmo(run) -> tuple[int, int]:
    cells = [r.outcome for r in run.results if r.contract_version.contract.code == "C-TPMO-01"]
    return cells.count("PASS"), cells.count("FAIL")


def _change_the_rule(rules_dir: Path) -> None:
    path = rules_dir / RULE_FILE
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert text.count(CLOSE_V2[0]) == 1, "the committed rule changed; update this test"
    text = text.replace(*CLOSE_V2)
    marker = "    git_commit: seed\n"
    assert text.endswith(marker)
    path.write_text(text + V3, encoding="utf-8")


def test_a_rule_change_is_a_new_run_not_a_cache_hit(db, settings, rules_dir):
    with db() as session:
        first = _run(session, settings)
        assert first.run.status == "COMPLETE" and not first.run.stats.get("adapter_errors")
        before = _tpmo(first.run)
        assert sum(before) == 60
        # Unchanged rules: the same request is the same run.
        again = _run(session, settings)
        assert again.deduplicated and again.run.id == first.run.id

        _change_the_rule(rules_dir)
        report = load_rules(session, rules_dir, actor="tests")
        session.commit()
        assert report.versions_created == 1

        after = _run(session, settings)
        assert not after.deduplicated, "a changed rule set was served from the cache"
        assert after.run.id != first.run.id and after.run.run_key != first.run.run_key
        assert after.run.stats["rule_set_sha256"] != first.run.stats["rule_set_sha256"]
        assert after.run.stats["logic_in_force"] != first.run.stats["logic_in_force"]
        # The same recordings, scored under a 10-second timer: far more disclaimers are late.
        assert _tpmo(after.run)[1] > before[1]
        # And the new run is now the cached one for this request.
        assert _run(session, settings).run.id == after.run.id


def test_a_proposed_version_does_not_change_the_key(db, settings, rules_dir):
    """Only what the run reads goes into the key: a proposed version is never in force,
    so adding one leaves the key, and the cached run, alone."""
    with db() as session:
        pv = session.scalar(select(PromptVersion).where(PromptVersion.version == 3))
        before = runner.rule_set_hash(session, RULE_DATE, pv)
        path = rules_dir / RULE_FILE
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        path.write_text(text + V3.replace("status: in_force", "status: proposed"), encoding="utf-8")
        assert load_rules(session, rules_dir, actor="tests").versions_created == 1
        session.commit()
        assert runner.rule_set_hash(session, RULE_DATE, pv) == before
