"""The CI gate on real model output: every recorded cassette set, replayed, must score
exactly as `fixtures/cassettes/expected-results.json` says (docs/RED-TEAM.md, finding 4).

Before the red-team audit, CI's only gate ran `sim-large`, a stand-in that builds its
output from the ground-truth labels. A green gate said nothing about a real model.
"""

from __future__ import annotations

import copy

from typer.testing import CliRunner

from backstop.harness import corpus as cp
from backstop.harness.replay import RULE_DATE, differences, load_expected, recorded_sets, summarize
from backstop.harness.runner import execute_run, seed_corpus


def test_every_recorded_set_replays_to_its_reviewed_result(session, settings):
    expected = load_expected(settings)
    assert expected, "fixtures/cassettes/expected-results.json is missing"
    seed_corpus(session, seed=cp.HOLDOUT_SEED, prefix=cp.HOLDOUT_PREFIX)
    session.commit()
    actual = {}
    for rs in list(recorded_sets(session, settings)):
        run = execute_run(session, settings, workflow_code="qa-handoff", prompt_version=rs.prompt_version,
                          model_id=rs.model_id, adapter_kind="cassette", rule_date=RULE_DATE, trigger=rs.trigger,
                          actor="tests", judge_model_id=rs.judge_model_id, corpus=rs.corpus).run
        actual[rs.key] = summarize(run)
    assert differences(expected, actual) == []
    assert len(actual) == 7
    # No recorded model passes the contracts: the pinned verdict for every real model is RED.
    assert {v["gate"] for v in actual.values()} == {"RED"}
    assert all(v["adapter_errors"] == 0 for v in actual.values())


def test_differences_catch_a_moved_count_a_new_gate_and_a_missing_set(settings):
    expected = load_expected(settings)
    key = "v2 ollama/qwen2.5:7b-instruct synthetic"
    actual = copy.deepcopy(expected)
    actual[key]["contracts"]["C-TPMO-01"]["FAIL"] -= 1
    actual[key]["gate"] = "GREEN"
    del actual["v3 ollama/qwen2.5:7b-instruct holdout"]
    actual["v4 some/new-model synthetic"] = actual[key]
    problems = differences(expected, actual)
    assert any(p.startswith(f"{key}: C-TPMO-01 expected") for p in problems)
    assert f"{key}: gate expected 'RED', got 'GREEN'" in problems
    assert any("v3 ollama/qwen2.5:7b-instruct holdout: expected a recorded set" in p for p in problems)
    assert any("v4 some/new-model synthetic: recorded set has no reviewed result" in p for p in problems)


def test_replay_check_cli_fails_when_a_reviewed_count_differs(settings, seeded, tmp_path, monkeypatch):
    """End to end through the CLI: a pinned count that disagrees with the replay exits 1."""
    from backstop import cli
    from backstop.harness import replay

    expected = load_expected(settings)
    tampered = copy.deepcopy(expected)
    tampered["v2 ollama/qwen2.5:7b-instruct synthetic"]["contracts"]["C-TPMO-01"]["FAIL"] = 19
    monkeypatch.setattr(replay, "load_expected", lambda _settings: tampered)
    result = CliRunner().invoke(cli.app, ["replay-check"])
    assert result.exit_code == 1, result.output
    assert "C-TPMO-01 expected" in result.output

    monkeypatch.setattr(replay, "load_expected", lambda _settings: expected)
    result = CliRunner().invoke(cli.app, ["replay-check"])
    assert result.exit_code == 0, result.output
    assert "7 recorded real-model runs match" in result.output
