"""An approved override decides one failure, not a call (docs/RED-TEAM.md, finding 5).

Before the red-team audit, overrides were keyed by (contract, call) and, for contracts
that read no rule parameters (schema, spans, figures, PII), always applied. One approved
override on C-PII-01 for a call meant a later model that leaked a *different* Medicare
number on that call was skipped by the gate. Now an override is bound to the contract,
the call, the model and a fingerprint of what failed.

A later external review found the same kind of gap across prompts: an override approved on
prompt v3's failure on one call also muted prompt v2's identical failure on that call,
because a judgment failure's fingerprint holds only expected, got and the rule logic. The
override is now bound to the prompt (by hash) and the adapter as well.

Runs against its own throwaway SQLite database, so its approvals cannot move the shared
test database's runs.
"""

from __future__ import annotations

import tempfile
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from backstop.core import review_actions
from backstop.core import state_machine as sm
from backstop.core.rules_loader import load_rules
from backstop.db import Base, install_append_only_guard
from backstop.harness import adapters as ad
from backstop.harness import contracts as ct
from backstop.harness import runner
from backstop.models import ReviewTask, Transcript
from backstop.models import TestCase as StoredTestCase

RULE_DATE = date(2026, 10, 1)
MODEL_7B = "ollama/qwen2.5:7b-instruct"


@pytest.fixture
def db(settings):
    path = Path(tempfile.mkdtemp(prefix="backstop-override-")) / "override.db"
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


def _run(session, settings, model: str = "sim-small"):
    return runner.execute_run(session, settings, workflow_code="qa-handoff", prompt_version=2, model_id=model,
                              adapter_kind="simulated", rule_date=RULE_DATE, trigger="MODEL", actor="tests").run


def _pii_results(run, code: str):
    return [r for r in run.results if r.transcript.code == code and r.contract_version.contract.code == "C-PII-01"]


@pytest.fixture
def overridden_pii(db, settings):
    """sim-small leaks a Medicare number on one call. An analyst overrides that finding and a
    second person approves it. Returns (session factory, transcript code, leaked value)."""
    with db() as session:
        run = _run(session, settings)
        leak = next(r for r in run.results if r.contract_version.contract.code == "C-PII-01" and r.outcome == "FAIL")
        code = leak.transcript.code
        task = next(t for t in session.scalars(select(ReviewTask)).all()
                    if t.run_result_id == leak.id)
        case = review_actions.transition_task(session, task, to=sm.OVERRIDDEN, reason_code="TRANSCRIPT_AMBIGUOUS",
                                              note="test", actor="analyst-a", role="analyst")
        assert case is not None
        assert case.expected["model_id"] == "sim-small" and len(case.expected["fingerprint"]) == 32
        assert case.expected["prompt_hash"] == run.prompt_version.prompt_hash
        assert case.expected["adapter"] == "simulated"
        review_actions.approve_test_case(session, case, actor="lead-b")
        session.commit()
        value = next(iter(leak.evidence["pii_in_output"].values()))[0]
    return db, code, value


def _leak_on(code: str, text: str, monkeypatch) -> None:
    """Make the simulated adapter write `text` into the summary of call `code`."""
    original = ad.SimulatedAdapter.generate

    def generate(self, prompt_text, transcript_text, transcript_code, labels, logic):
        result = original(self, prompt_text, transcript_text, transcript_code, labels, logic)
        if transcript_code == code:
            result.raw["composition"]["summary"] = result.raw["composition"]["summary"].split(" Medicare number")[0] + text
        return result

    monkeypatch.setattr(ad.SimulatedAdapter, "generate", generate)


def test_the_same_failure_on_the_same_model_stays_decided(overridden_pii, settings):
    db, code, _ = overridden_pii
    with db() as session:
        rerun = _run(session, settings)
        [result] = _pii_results(rerun, code)
        assert result.outcome == "FAIL" and runner.overridden(result)
        assert rerun.stats["test_cases"]["applied"] == 1 and rerun.stats["test_cases"]["not_applicable"] == 0


def test_a_different_pii_value_on_the_overridden_call_gates_and_reopens(overridden_pii, settings, monkeypatch):
    db, code, value = overridden_pii
    other = "1XX9-XX9-XX99"
    assert other != value
    _leak_on(code, f" Medicare number on file: {other}.", monkeypatch)
    with db() as session:
        transcript_id = session.scalar(select(Transcript.id).where(Transcript.code == code))
        tasks_before = len(session.scalars(select(ReviewTask).where(ReviewTask.dedupe_key.contains(transcript_id))).all())
        rerun = _run(session, settings)
        [result] = _pii_results(rerun, code)
        assert result.outcome == "FAIL" and not runner.overridden(result)
        assert "not the one the override decided" in result.evidence["override_not_applicable"]["reason"]
        assert rerun.gate == "RED"
        assert rerun.stats["test_cases"]["not_applicable"] == 1
        reopened = session.scalars(select(ReviewTask).where(ReviewTask.dedupe_key.contains(transcript_id))).all()
        assert len(reopened) == tasks_before + 1
        assert any(t.state == sm.OPEN and t.run_result_id == result.id for t in reopened)


def test_a_different_models_leak_on_the_overridden_call_is_not_muted(overridden_pii, settings, monkeypatch):
    """Same call, same contract, even the same leaked value: another model's failure counts."""
    db, code, value = overridden_pii
    _leak_on(code, f" Medicare number on file: {value}.", monkeypatch)
    with db() as session:
        run = _run(session, settings, model="sim-large")
        [result] = _pii_results(run, code)
        assert result.outcome == "FAIL" and not runner.overridden(result)
        assert "decided on sim-small's output; this is sim-large" in result.evidence["override_not_applicable"]["reason"]
        assert run.gate == "RED", "sim-large is otherwise clean: only the unmuted PII leak can make it RED"


# ------------------------------------------------------------------ the matching rule, unit by unit


SCOPE = runner.OverrideScope(model_id="m1", prompt_hash="p1", adapter="cassette")


def _case(check: str, evidence: dict, *, outcome: str = "FAIL") -> SimpleNamespace:
    return SimpleNamespace(expected={"outcome": "PASS", "overrode": outcome, "evidence_at_override": evidence,
                                     "model_id": SCOPE.model_id, "prompt_hash": SCOPE.prompt_hash,
                                     "adapter": SCOPE.adapter,
                                     "fingerprint": ct.failure_fingerprint(check, outcome, evidence)})


@pytest.mark.parametrize(("check", "decided", "new"), [
    ("pii_redacted", {"pii_in_output": {"medicare_number": ["1XX1-XX1-XX11"]}},
     {"pii_in_output": {"medicare_number": ["1XX1-XX1-XX11"], "dob": ["04/11/1950"]}}),
    ("numbers_grounded", {"invented_figures": ["35"], "misattributed": []},
     {"invented_figures": ["35", "99"], "misattributed": []}),
    ("spans_verbatim", {"not_in_transcript": {"benefits_span": "premium per month"}, "checked": 3},
     {"not_in_transcript": {"soa_span": "You signed the SOA"}, "checked": 3}),
    ("schema_valid", {"error": "route: invalid", "raw_keys": ["composition", "extraction"]},
     {"error": "extraction: field required", "raw_keys": ["composition"]}),
])
def test_a_different_failure_of_the_same_contract_is_not_decided(check, decided, new):
    case = _case(check, decided)
    assert runner.override_mismatch(case, check, ct.Verdict("FAIL", decided), SCOPE, SCOPE) is None
    reason = runner.override_mismatch(case, check, ct.Verdict("FAIL", new), SCOPE, SCOPE)
    assert reason is not None and "different evidence" in reason


def test_bookkeeping_keys_do_not_change_the_fingerprint():
    evidence = {"pii_in_output": {"medicare_number": ["1XX1-XX1-XX11"]}}
    stamped = {**evidence, "override": {"test_case_id": "x"}}
    assert ct.failure_fingerprint("pii_redacted", "FAIL", evidence) == ct.failure_fingerprint("pii_redacted", "FAIL", stamped)


def test_a_flag_override_does_not_decide_a_fail():
    evidence = {"expected_flags": ["best plan"], "got_flags": []}
    case = _case("superlative_flags", evidence, outcome="FLAG")
    assert runner.override_mismatch(case, "superlative_flags", ct.Verdict("FAIL", evidence), SCOPE, SCOPE) is not None


def test_a_rule_logic_change_still_voids_a_judgment_override():
    decided = {"expected": True, "got": False, "rule_logic": {"min_hours": 48}}
    case = _case("soa_judgment", decided)
    later = {"expected": True, "got": False, "rule_logic": {"min_hours": 0}}
    reason = runner.override_mismatch(case, "soa_judgment", ct.Verdict("FAIL", later), SCOPE, SCOPE)
    assert reason is not None and "rule logic" in reason


def test_an_override_recorded_before_fingerprints_is_matched_on_its_stored_evidence():
    """Test cases approved before this fix carry evidence but no fingerprint or model."""
    evidence = {"pii_in_output": {"medicare_number": ["1XX1-XX1-XX11"]}}
    legacy = SimpleNamespace(expected={"outcome": "PASS", "overrode": "FAIL", "evidence_at_override": evidence})
    unknown = runner.OverrideScope(model_id=None, prompt_hash=None, adapter=None)
    assert runner.override_mismatch(legacy, "pii_redacted", ct.Verdict("FAIL", evidence), SCOPE, unknown) is None
    other = {"pii_in_output": {"medicare_number": ["1XX2-XX2-XX22"]}}
    assert runner.override_mismatch(legacy, "pii_redacted", ct.Verdict("FAIL", other), SCOPE, unknown) is not None


@pytest.mark.parametrize(("now", "expected_reason"), [
    (runner.OverrideScope(model_id="m2", prompt_hash="p1", adapter="cassette"), "decided on m1's output; this is m2"),
    (runner.OverrideScope(model_id="m1", prompt_hash="p2", adapter="cassette"), "prompt p1; this is prompt p2"),
    (runner.OverrideScope(model_id="m1", prompt_hash="p1", adapter="anthropic"),
     "decided on cassette output; this is anthropic output"),
])
def test_the_same_failure_under_another_model_prompt_or_adapter_is_not_decided(now, expected_reason):
    decided = {"expected": "compliant", "got": "violation", "rule_logic": {"basis": "ordering"}}
    case = _case("disclaimer_judgment", decided)
    assert runner.override_mismatch(case, "disclaimer_judgment", ct.Verdict("FAIL", decided), SCOPE, SCOPE) is None
    reason = runner.override_mismatch(case, "disclaimer_judgment", ct.Verdict("FAIL", decided), now, SCOPE)
    assert reason is not None and expected_reason in reason


# ------------------------------------------------------------------ the review's case, on the recorded runs


def _cassette_run(session, settings, version: int):
    run = runner.execute_run(session, settings, workflow_code="qa-handoff", prompt_version=version, model_id=MODEL_7B,
                             adapter_kind="cassette", rule_date=RULE_DATE, trigger="PROMPT", actor="tests").run
    assert run.status == "COMPLETE" and not run.stats.get("adapter_errors"), "the 7B cassettes are committed"
    return run


def _tpmo(run, code: str):
    [result] = [r for r in run.results if r.transcript.code == code and r.contract_version.contract.code == "C-TPMO-01"]
    return result


def test_an_override_on_one_prompt_does_not_mute_another_prompts_failure(db, settings, monkeypatch):
    """The review's probe: approve an override on prompt v3's T006 disclaimer failure, then run
    prompt v2. v2 fails T006 the same way, with the same fingerprint, and must stay a failure."""
    monkeypatch.setattr(ad, "_live_adapter", lambda *a, **k: None)
    with db() as session:
        v3 = _cassette_run(session, settings, 3)
        failure = _tpmo(v3, "T006")
        assert failure.outcome == "FAIL"
        task = next(t for t in session.scalars(select(ReviewTask)).all() if t.run_result_id == failure.id)
        case = review_actions.transition_task(session, task, to=sm.OVERRIDDEN, reason_code="TRANSCRIPT_AMBIGUOUS",
                                              note="test", actor="analyst-a", role="analyst")
        assert case is not None and case.expected["prompt_hash"] == v3.prompt_version.prompt_hash
        review_actions.approve_test_case(session, case, actor="lead-b")
        session.commit()

        v2 = _cassette_run(session, settings, 2)
        v2_failure = _tpmo(v2, "T006")
        assert v2_failure.outcome == "FAIL"
        # The case the review found: the failure fingerprint alone cannot tell the two apart.
        check = failure.contract_version.contract.check
        assert ct.failure_fingerprint(check, "FAIL", v2_failure.evidence) == case.expected["fingerprint"]
        assert not runner.overridden(v2_failure)
        reason = v2_failure.evidence["override_not_applicable"]["reason"]
        assert v3.prompt_version.prompt_hash[:16] in reason and v2.prompt_version.prompt_hash[:16] in reason
        assert v2.stats["test_cases"]["applied"] == 0 and v2.stats["test_cases"]["not_applicable"] == 1

        # On the prompt it was decided on, the override still holds.
        v3_again = _cassette_run(session, settings, 3)
        assert runner.overridden(_tpmo(v3_again, "T006"))
        assert v3_again.stats["test_cases"]["applied"] == 1


def test_an_older_case_reads_its_prompt_and_adapter_through_its_review_task(overridden_pii, settings):
    """A test case created before prompt binding stored only the model: its prompt and adapter
    come from the run its review task points at, so it is bound all the same."""
    db, code, _ = overridden_pii
    with db() as session:
        case = session.scalars(select(StoredTestCase)).one()
        scope = runner.decided_scope(session, case)
        case.expected = {k: v for k, v in case.expected.items() if k not in ("prompt_hash", "adapter")}
        session.flush()
        assert runner.decided_scope(session, case) == scope
        assert scope.adapter == "simulated" and scope.prompt_hash
