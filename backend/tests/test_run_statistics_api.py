"""Compare statistics and contract metrics over HTTP, on the recorded 7B cassettes.

The headline lesson, computed by the product rather than asserted by the README: on
the disclaimer contract (C-TPMO-01), the v2 -> v3 prompt fix is a significant improvement
on the development calls it was written against (McNemar p = 0.00073) and a significant
regression on the held-out calls (p = 3.8e-06, Holm p = 3.1e-05).

With the stricter evidence and figure contracts (docs/RED-TEAM.md), v2 fails more held-out
calls on C-SPAN-01 and C-FACT-01, so the release-blocking contracts *combined* no longer
differ significantly on the held-out calls (combined p = 0.13). The held-out check must
still surface the disclaimer regression instead of hiding it behind the combined figure.
"""

from __future__ import annotations

import base64
from datetime import date

import pytest
from fastapi.testclient import TestClient

from backstop.core import permissions
from backstop.harness import adapters
from backstop.harness import corpus as cp
from backstop.harness.runner import execute_run, seed_corpus
from backstop.main import app

MODEL = "ollama/qwen2.5:7b-instruct"


def auth(user: str) -> dict[str, str]:
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{user}".encode()).decode()}


@pytest.fixture(scope="module")
def client(seeded):
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def runs_7b(seeded, settings):
    """The four recorded 7B runs: {(corpus, prompt version): run id}. Replayed, never live."""
    from backstop.db import SessionLocal

    mp = pytest.MonkeyPatch()
    mp.setattr(adapters, "_live_adapter", lambda *a, **k: None)
    ids = {}
    try:
        with SessionLocal() as session:
            seed_corpus(session, seed=cp.HOLDOUT_SEED, prefix=cp.HOLDOUT_PREFIX)
            session.commit()
            for corpus in ("synthetic", "holdout"):
                for version in (2, 3):
                    run = execute_run(session, settings, workflow_code="qa-handoff", prompt_version=version,
                                      model_id=MODEL, adapter_kind="cassette", rule_date=date(2026, 10, 1),
                                      actor="tests", corpus=corpus).run
                    if run.status != "COMPLETE" or run.stats.get("adapter_errors"):
                        pytest.fail(f"7B cassettes for v{version} on {corpus} are missing; they are committed")
                    ids[(corpus, version)] = run.id
            session.commit()
    finally:
        mp.undo()
    return ids


def _compare(client, a: str, b: str) -> dict:
    r = client.get(f"/api/runs/compare?a={a}&b={b}", headers=auth("analyst"))
    assert r.status_code == 200, r.text
    return r.json()


def _tpmo(body: dict) -> dict:
    return next(p for p in body["statistics"]["per_contract"] if p["contract_code"] == "C-TPMO-01")


def test_dev_compare_finds_a_significant_improvement(client, runs_7b):
    body = _compare(client, runs_7b[("synthetic", 2)], runs_7b[("synthetic", 3)])
    st = body["statistics"]
    assert st["mode"] == "paired" and st["alpha"] == 0.05
    row = _tpmo(body)
    assert row["paired"] == {"both_pass": 38, "a_only_fail": 17, "b_only_fail": 2, "both_fail": 3}
    assert (row["a"]["k"], row["b"]["k"], row["n_shared"]) == (20, 5, 60)
    assert row["a"]["ci_low"] == pytest.approx(0.2273, abs=1e-4) and row["a"]["ci_high"] == pytest.approx(0.4594, abs=1e-4)
    assert row["p_value"] == pytest.approx(7.286e-4, rel=1e-3)
    assert row["significant"] and row["direction"] == "better"
    assert row["verdict"] == "B is significantly better on this contract (p=0.00073)"
    assert row["p_holm"] < 0.05, "survives correction across the eight contracts"
    # The response says why this number is not enough on its own: the held-out
    # replay of the same change leads the cautions, with its own verdict.
    assert st["cautions"][0].startswith("Held-out check:")
    assert "trust the held-out result" in st["cautions"][0]
    assert "C-TPMO-01 worse (p=3.8e-06, Holm p=3.1e-05)" in st["cautions"][0], st["cautions"][0]
    # Structured, so the console can put it above the development verdict and link it.
    held = st["held_out"]
    assert (held["a_run_id"], held["b_run_id"]) == (runs_7b[("holdout", 2)], runs_7b[("holdout", 3)])
    assert held["direction"] == "none" and held["contradicts_development"] is True
    assert held["contract_directions"] == {"C-TPMO-01": "worse"}
    # The held-out counts per contract, so the page can set them beside the development
    # ones: the disclaimer check went 20 → 5 on development calls and 5 → 24 held out.
    held_tpmo = next(c for c in held["contracts"] if c["contract_code"] == "C-TPMO-01")
    assert (held_tpmo["a_failing"], held_tpmo["b_failing"], held_tpmo["n_shared"]) == (5, 24, 60)
    assert held_tpmo["direction"] == "worse" and held_tpmo["significant_holm"] is True
    assert held_tpmo["p_value"] == pytest.approx(3.815e-6, rel=1e-3)
    assert held_tpmo["p_holm"] == pytest.approx(3.05e-5, rel=1e-2)
    assert [c["contract_code"] for c in held["contracts"]] == [p["contract_code"] for p in st["per_contract"]]
    assert held["summary"] == (
        "On the 60 held-out calls, prompts v2 and v3 show no significant difference on the release-blocking "
        "contracts combined (combined p=0.13); per contract, v3 vs v2: C-TPMO-01 worse (p=3.8e-06, Holm p=3.1e-05).")
    # Legacy fields unchanged; ERROR now broken out and the definition stated.
    legacy = next(p for p in body["per_contract"] if p["contract_code"] == "C-TPMO-01")
    assert legacy["a_fail"] == 20 and legacy["b_fail"] == 5 and legacy["a_error"] == legacy["b_error"] == 0
    assert "ERROR" in body["failure_definition"]


def test_held_out_compare_finds_a_significant_regression(client, runs_7b):
    body = _compare(client, runs_7b[("holdout", 2)], runs_7b[("holdout", 3)])
    row = _tpmo(body)
    assert row["paired"] == {"both_pass": 36, "a_only_fail": 0, "b_only_fail": 19, "both_fail": 5}
    assert (row["a"]["k"], row["b"]["k"]) == (5, 24), "22 FAIL + 2 ERROR: ERROR counts as failure"
    assert row["p_value"] == pytest.approx(3.815e-6, rel=1e-3)
    assert row["direction"] == "worse" and row["verdict"] == "B is significantly worse on this contract (p=3.8e-06)"
    legacy = next(p for p in body["per_contract"] if p["contract_code"] == "C-TPMO-01")
    assert legacy["b_fail"] == 24 and legacy["b_error"] == 2
    overall = body["statistics"]["overall"]
    # Combined: v2 fails 18 held-out calls on some BLOCK contract, v3 fails 26; 7 vs 15 discordant.
    assert overall["contract_code"] == "ALL-BLOCK" and overall["direction"] == "none"
    assert overall["paired"] == {"both_pass": 27, "a_only_fail": 7, "b_only_fail": 15, "both_fail": 11}
    assert overall["p_value"] == pytest.approx(0.1338, abs=1e-4)
    # Small contracts do not get a verdict they cannot support.
    soa = next(p for p in body["statistics"]["per_contract"] if p["contract_code"] == "C-SOA-01")
    assert soa["direction"] == "none" and any("too few changed calls" in c for c in soa["cautions"])


def test_dev_versus_held_out_is_unpaired(client, runs_7b):
    body = _compare(client, runs_7b[("synthetic", 2)], runs_7b[("holdout", 2)])
    st = body["statistics"]
    assert st["mode"] == "unpaired" and "paired test is invalid" in st["cautions"][0]
    row = _tpmo(body)
    assert row["paired"] is None and row["test"] == "Fisher exact (two-sided)"
    assert row["p_value"] == pytest.approx(0.0013085, rel=1e-4)  # the two draws are not exchangeable


def test_contract_metrics_for_one_run_show_where_the_model_fails(client, runs_7b):
    run_id = runs_7b[("holdout", 3)]
    r = client.get(f"/api/contracts/C-TPMO-01/metrics?run_id={run_id}", headers=auth("analyst"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["metric_family"] == "judgment" and "violation" in body["positive_definition"]
    [m] = body["runs"]
    c = m["confusion"]
    assert (c["tp"], c["fn"], c["fp"], c["tn"], c["no_output"]) == (0, 8, 14, 36, 2)
    assert c["recall"]["k"] == 0 and c["recall"]["n"] == 8 and c["f1"] == 0.0
    assert m["failure"]["k"] == 24 and m["failure"]["n"] == 60
    scenario_c = next(s for s in m["slices"] if s["dimension"] == "scenario" and s["value"] == "C")
    assert scenario_c["fn"] == 4 and scenario_c["notable"]
    assert any(f.startswith("scenario C: 4/4 violations missed") for f in m["findings"])


def test_contract_metrics_default_to_latest_dev_run_per_model_and_prompt(client, runs_7b):
    body = client.get("/api/contracts/C-TPMO-01/metrics", headers=auth("analyst")).json()
    assert "corpus=synthetic" in body["selection"]
    keys = [(m["model_id"], m["prompt_version"]) for m in body["runs"]]
    assert len(keys) == len(set(keys)) and all(m["corpus"] == "synthetic" for m in body["runs"])
    v2 = next(m for m in body["runs"] if m["model_id"] == MODEL and m["prompt_version"] == 2)
    assert v2["run_id"] == runs_7b[("synthetic", 2)]
    assert (v2["confusion"]["fp"], v2["confusion"]["fn"]) == (18, 2), "v2 over-flags compliant calls in-sample"
    # The trend covers every corpus, oldest first, with a CI on each point.
    trend = {p["run_id"]: p for p in body["trend"]}
    assert trend[runs_7b[("holdout", 3)]]["failure"]["k"] == 24
    started = [p["started_at"] for p in body["trend"]]
    assert started == sorted(started)


def test_grounding_and_flag_contract_metrics(client, runs_7b):
    run_id = runs_7b[("synthetic", 3)]
    span = client.get(f"/api/contracts/C-SPAN-01/metrics?run_id={run_id}", headers=auth("analyst")).json()
    assert span["metric_family"] == "grounding" and span["runs"][0]["confusion"] is None
    assert span["runs"][0]["failure"]["n"] == 60
    sup = client.get(f"/api/contracts/C-SUP-01/metrics?run_id={run_id}", headers=auth("analyst")).json()
    assert sup["metric_family"] == "flags" and sup["runs"][0]["confusion"]["tn"] is None
    assert sup["runs"][0]["confusion"]["unit"] == "flagged phrase"


def test_contract_metrics_404s(client):
    assert client.get("/api/contracts/NOPE/metrics", headers=auth("analyst")).status_code == 404
    assert client.get("/api/contracts/C-TPMO-01/metrics?run_id=nope", headers=auth("analyst")).status_code == 404
    assert client.get("/api/contracts/C-TPMO-01/metrics").status_code == 401


# --- Held-out calls: aggregate results for everyone, the detail for admins only ---------------

HELD_OUT_DETAIL = ("/api/transcripts/H037", "/api/transcripts?corpus=holdout", "/api/transcripts?corpus=all")


@pytest.mark.parametrize("role", ["analyst", "engineer"])
def test_only_an_admin_may_open_a_held_out_call(client, runs_7b, role):
    run_id = runs_7b[("holdout", 3)]
    for path in (*HELD_OUT_DETAIL, f"/api/runs/{run_id}/transcripts/H037"):
        r = client.get(path, headers=auth(role))
        assert r.status_code == 403, path
        assert "restricted to admins" in r.json()["detail"], path
    # The development calls stay open to every role, through the same endpoints.
    dev = runs_7b[("synthetic", 3)]
    assert client.get("/api/transcripts/T001", headers=auth(role)).status_code == 200
    assert client.get(f"/api/runs/{dev}/transcripts/T001", headers=auth(role)).status_code == 200


def test_an_admin_may_open_a_held_out_call(client, runs_7b):
    run_id = runs_7b[("holdout", 3)]
    for path in HELD_OUT_DETAIL:
        assert client.get(path, headers=auth("admin")).status_code == 200, path
    body = client.get(f"/api/runs/{run_id}/transcripts/H037", headers=auth("admin")).json()
    assert body["transcript"]["code"] == "H037" and body["transcript"]["text"]


def test_held_out_results_keep_their_outcomes_but_not_their_evidence(client, runs_7b):
    run_id = runs_7b[("holdout", 3)]
    analyst = client.get(f"/api/runs/{run_id}/results", headers=auth("analyst")).json()
    admin = client.get(f"/api/runs/{run_id}/results", headers=auth("admin")).json()
    assert analyst and len(analyst) == len(admin)
    assert [(r["transcript_code"], r["contract_code"], r["outcome"]) for r in analyst] ==         [(r["transcript_code"], r["contract_code"], r["outcome"]) for r in admin]
    assert all(set(r["evidence"]) == {"restricted"} for r in analyst)
    assert not any("restricted" in r["evidence"] for r in admin)
    dev = client.get(f"/api/runs/{runs_7b[('synthetic', 3)]}/results", headers=auth("analyst")).json()
    assert dev and not any("restricted" in r["evidence"] for r in dev)


def test_a_held_out_evidence_bundle_withholds_per_call_evidence_from_non_admins(client, runs_7b):
    run_id = runs_7b[("holdout", 3)]
    analyst = client.get(f"/api/evidence/runs/{run_id}", headers=auth("analyst")).json()
    admin = client.get(f"/api/evidence/runs/{run_id}", headers=auth("admin")).json()
    assert analyst["findings"] and len(analyst["findings"]) == len(admin["findings"])
    assert all(set(f["evidence"]) == {"restricted"} for f in analyst["findings"])
    assert not any("restricted" in f["evidence"] for f in admin["findings"])


# Every route, classified by what it can return about a single call. A new route fails
# test_every_route_is_classified_for_held_out_detail until someone decides which list it
# belongs to; a route in CALL_DETAIL_ROUTES needs a held-out test below.
CALL_DETAIL_ROUTES = {
    ("GET", "/api/transcripts"),                        # 403 for corpus=holdout|all
    ("GET", "/api/transcripts/{code}"),                 # 403
    ("GET", "/api/runs/{run_id}/results"),              # evidence withheld
    ("GET", "/api/runs/{run_id}/transcripts/{code}"),   # 403
    ("GET", "/api/runs/{run_id}/export"),               # evidence withheld, every format
    ("GET", "/api/evidence/runs/{run_id}"),             # evidence withheld
    ("GET", "/api/evidence/tasks/{task_id}"),           # evidence withheld
    ("GET", "/api/test-cases"),                         # override evidence and fingerprint withheld
    ("POST", "/api/test-cases/{case_id}/approve"),      # same serializer as the list
}
# Routes that return no call text, labels, model output or evidence: aggregates, codes and
# outcomes, rules, artifacts, audit metadata, or only what the caller sent (sandbox, ingest).
NO_CALL_DETAIL_ROUTES = {
    ("GET", "/api/admin/access"), ("POST", "/api/admin/audit-checkpoints"), ("GET", "/api/admin/audit-checkpoints"),
    ("GET", "/api/assets"), ("GET", "/api/assets/{code}"), ("POST", "/api/scans"), ("GET", "/api/scans"),
    ("GET", "/api/scans/{scan_id}"), ("GET", "/api/audit/actors"), ("GET", "/api/audit/verify"),
    ("GET", "/api/audit"), ("GET", "/api/contracts/{code}/metrics"), ("GET", "/api/evidence/rules/{code}"),
    ("GET", "/api/health"), ("GET", "/api/meta"), ("GET", "/api/me"), ("GET", "/api/health/deep"),
    ("GET", "/api/status"), ("GET", "/api/evals/matchers"), ("GET", "/api/evals/matchers.md"),
    ("GET", "/api/rules/{code}/sources"), ("POST", "/api/sources/check"), ("GET", "/api/prompts/diff"),
    ("POST", "/api/ingest/transcripts"), ("GET", "/api/ingest/formats"), ("GET", "/api/readiness"),
    ("GET", "/api/review"), ("GET", "/api/review/{task_id}"), ("POST", "/api/review/{task_id}/transition"),
    ("GET", "/api/rules"), ("POST", "/api/rules/reload"), ("GET", "/api/rules/{code}"),
    ("GET", "/api/rules/{code}/impact"), ("POST", "/api/rules/{code}/impact/evaluate"),
    ("POST", "/api/rules/{code}/versions"), ("GET", "/api/workflows"), ("GET", "/api/workflows/{code}"),
    ("GET", "/api/prompts/{prompt_id}"), ("GET", "/api/models"), ("GET", "/api/models/board"),
    ("GET", "/api/contracts"), ("POST", "/api/runs"), ("GET", "/api/runs"), ("GET", "/api/runs/compare"),
    ("GET", "/api/runs/{run_id}"), ("GET", "/api/sandbox/samples"), ("POST", "/api/sandbox/artifact"),
    ("POST", "/api/sandbox/transcript"),
}


def test_every_route_is_classified_for_held_out_detail():
    from fastapi.routing import APIRoute

    routes = set()
    for router in (r.original_router for r in app.routes if hasattr(r, "original_router")):
        for route in router.routes:
            if isinstance(route, APIRoute):
                routes |= {(m, "/api" + route.path) for m in route.methods}
    assert not CALL_DETAIL_ROUTES & NO_CALL_DETAIL_ROUTES
    assert routes == CALL_DETAIL_ROUTES | NO_CALL_DETAIL_ROUTES, (
        f"unclassified: {sorted(routes - CALL_DETAIL_ROUTES - NO_CALL_DETAIL_ROUTES)}; "
        f"gone: {sorted((CALL_DETAIL_ROUTES | NO_CALL_DETAIL_ROUTES) - routes)}")


def _held_out_rows(rows: list[dict], code_key: str) -> list[dict]:
    held = [r for r in rows if str(r[code_key]).startswith(cp.HOLDOUT_PREFIX)]
    assert held, "expected held-out rows"
    return held


@pytest.mark.parametrize("role", ["analyst", "engineer"])
def test_a_held_out_export_withholds_evidence_in_every_format(client, runs_7b, role):
    import csv
    import io
    import json

    run_id = runs_7b[("holdout", 3)]
    restricted = {"restricted": permissions.HELD_OUT_RESTRICTED}
    bt = client.get(f"/api/runs/{run_id}/export?format=braintrust", headers=auth(role)).json()["records"]
    assert all(r["evidence"] == restricted for r in _held_out_rows([{**r, "t": r["input"]["transcript"]} for r in bt], "t"))
    ls = client.get(f"/api/runs/{run_id}/export?format=langsmith", headers=auth(role)).json()["examples"]
    for ex in _held_out_rows([{**e, "t": e["inputs"]["transcript"]} for e in ls], "t"):
        assert all(json.loads(f["comment"]) == restricted for f in ex["feedback"])
    rows = list(csv.DictReader(io.StringIO(client.get(f"/api/runs/{run_id}/export?format=csv", headers=auth(role)).text)))
    assert all(json.loads(r["evidence_json"]) == restricted for r in _held_out_rows(rows, "transcript"))
    # Outcomes stay: the same cells, the same verdicts as an admin's export.
    admin = client.get(f"/api/runs/{run_id}/export?format=braintrust", headers=auth("admin")).json()["records"]
    assert [(r["input"]["transcript"], r["output"]) for r in bt] == [(r["input"]["transcript"], r["output"]) for r in admin]


def test_an_admin_export_and_a_development_export_keep_their_evidence(client, runs_7b):
    held = client.get(f"/api/runs/{runs_7b[('holdout', 3)]}/export?format=braintrust", headers=auth("admin")).json()
    assert not any("restricted" in r["evidence"] for r in held["records"])
    dev = client.get(f"/api/runs/{runs_7b[('synthetic', 3)]}/export?format=braintrust", headers=auth("analyst")).json()
    assert dev["records"] and not any("restricted" in r["evidence"] for r in dev["records"])


@pytest.fixture(scope="module")
def held_out_task_and_case(runs_7b):
    """A review task and a test case on a held-out call. Held-out runs open no tasks
    (test_held_out_runs_open_nothing_for_reviewers), so these are made directly: the routes
    must withhold the detail even if one ever exists."""
    from datetime import timedelta

    from sqlalchemy import select

    from backstop.db import SessionLocal
    from backstop.models import ReviewTask, RunResult, TestCase
    from backstop.models import utcnow as now

    with SessionLocal() as session:
        rr = session.scalars(select(RunResult).where(RunResult.run_id == runs_7b[("holdout", 3)],
                                                    RunResult.outcome == "FAIL")).first()
        assert rr is not None and rr.transcript.code.startswith(cp.HOLDOUT_PREFIX) and rr.evidence
        task = ReviewTask(kind="FLAGGED_RESULT", dedupe_key=f"test:held-out:{rr.id}", state="open",
                          run_result_id=rr.id, reason="held-out route test", assignee_role="compliance",
                          payload={"run_id": rr.run_id, "transcript_id": rr.transcript_id})
        session.add(task)
        session.flush()
        case = TestCase(review_task_id=task.id, contract_id=rr.contract_version.contract_id,
                        transcript_id=rr.transcript_id, reason_code="OTHER", created_by="tests",
                        expected={"outcome": "PASS", "overrode": rr.outcome, "evidence_at_override": rr.evidence,
                                  "model_id": MODEL, "prompt_hash": rr.run.prompt_version.prompt_hash,
                                  "adapter": rr.run.adapter, "fingerprint": "f" * 64},
                        expires_at=now() + timedelta(days=30))
        session.add(case)
        session.commit()
        return task.id, case.id


@pytest.mark.parametrize("role", ["analyst", "engineer"])
def test_a_held_out_task_bundle_withholds_the_call_evidence(client, held_out_task_and_case, role):
    task_id, _ = held_out_task_and_case
    for fmt in ("json", "md"):
        r = client.get(f"/api/evidence/tasks/{task_id}?format={fmt}", headers=auth(role))
        assert r.status_code == 200
        if fmt == "json":
            assert r.json()["result"]["evidence"] == {"restricted": permissions.HELD_OUT_RESTRICTED}
        else:
            assert "restricted to admins" in r.text
    admin = client.get(f"/api/evidence/tasks/{task_id}", headers=auth("admin")).json()
    assert "restricted" not in admin["result"]["evidence"]


@pytest.mark.parametrize("role", ["analyst", "engineer"])
def test_a_held_out_test_case_withholds_the_override_evidence(client, held_out_task_and_case, role):
    _, case_id = held_out_task_and_case
    case = next(c for c in client.get("/api/test-cases", headers=auth(role)).json() if c["id"] == case_id)
    assert set(case["expected"]) == {"outcome", "overrode", "model_id", "prompt_hash", "adapter", "restricted"}
    assert case["expected"]["restricted"] == permissions.HELD_OUT_RESTRICTED
    admin = next(c for c in client.get("/api/test-cases", headers=auth("admin")).json() if c["id"] == case_id)
    assert admin["expected"]["evidence_at_override"] and admin["expected"]["fingerprint"] == "f" * 64


def test_approving_a_held_out_test_case_returns_it_without_the_evidence(client, held_out_task_and_case):
    _, case_id = held_out_task_and_case
    r = client.post(f"/api/test-cases/{case_id}/approve", headers=auth("engineer"))
    assert r.status_code == 200, r.text
    assert "evidence_at_override" not in r.json()["expected"] and "fingerprint" not in r.json()["expected"]
