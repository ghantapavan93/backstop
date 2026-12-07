"""A damaged cassette is one call's adapter error, not a crashed run (docs/RED-TEAM.md).

Before the red-team audit the cassette loader had no error handling: a truncated or
hand-edited JSON file raised out of `generate()`, failed the whole run, and reached the
API as a 422 carrying a JSON parser message.
"""

from __future__ import annotations

import shutil
from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backstop.core.rules_loader import load_rules
from backstop.db import Base
from backstop.harness import adapters as ad
from backstop.harness import runner

PROMPT_V2 = "e0cc00b5c6409648"
MODEL = "ollama/qwen2.5:7b-instruct"


def test_the_adapter_reports_an_unreadable_cassette_by_name(tmp_path):
    cassettes = tmp_path / PROMPT_V2 / "ollama_qwen2.5_7b-instruct"
    cassettes.mkdir(parents=True)
    (cassettes / "T001.generate.json").write_text('{"raw": {"extraction": ', encoding="utf-8")
    (cassettes / "T002.generate.json").write_text('{"latency_ms": 5}', encoding="utf-8")
    (cassettes / "T001.judge.json").write_text("[]", encoding="utf-8")
    adapter = ad.CassetteAdapter(tmp_path, PROMPT_V2, MODEL)

    truncated = adapter.generate("p", "t", "T001", {}, {})
    assert truncated.raw == {} and "T001.generate.json is unreadable" in truncated.error
    missing_field = adapter.generate("p", "t", "T002", {}, {})
    assert "expected a JSON object with raw" in missing_field.error
    scores, meta = adapter.judge("rubric", "note", "t", "T001", 3)
    assert scores == [] and "T001.judge.json is unreadable" in meta["error"]


def test_a_run_with_one_damaged_cassette_completes_and_counts_it(tmp_path, settings):
    fixtures = tmp_path / "fixtures"
    shutil.copytree(settings.fixtures_dir / "cassettes" / PROMPT_V2 / "ollama_qwen2.5_7b-instruct",
                    fixtures / "cassettes" / PROMPT_V2 / "ollama_qwen2.5_7b-instruct")
    for name in ("judge_canary.yaml", "simulated_profiles.yaml"):
        shutil.copy(settings.fixtures_dir / name, fixtures / name)
    (fixtures / "cassettes" / PROMPT_V2 / "ollama_qwen2.5_7b-instruct" / "T003.generate.json").write_text(
        "{ truncated", encoding="utf-8")

    engine = create_engine(f"sqlite:///{(tmp_path / 'cassette.db').as_posix()}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        with factory() as session:
            load_rules(session, settings.rules_dir, actor="tests")
            runner.seed_models(session)
            runner.seed_workflow(session)
            runner.seed_contracts(session, settings.contracts_dir)
            runner.seed_corpus(session)
            session.commit()
            run = runner.execute_run(session, settings.model_copy(update={"fixtures_dir": fixtures}),
                                     workflow_code="qa-handoff", prompt_version=2, model_id=MODEL,
                                     adapter_kind="cassette", rule_date=date(2026, 10, 1), trigger="MANUAL",
                                     actor="tests", limit=5).run
            assert run.status == "COMPLETE"
            assert run.stats["adapter_errors"] == 1
            damaged = [r for r in run.results if r.transcript.code == "T003"]
            assert damaged and {r.outcome for r in damaged} == {"ERROR"}
    finally:
        engine.dispose()
