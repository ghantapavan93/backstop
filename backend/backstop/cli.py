"""Command line: seed, scan, run, gate, demo, record.

    backstop seed                      # rules, contracts, workflow, models, corpus, inventory
    backstop scan [--live]             # crawl (snapshot by default), match, evaluate staleness
    backstop check-sources [--live]    # hash each rule's primary source; task on change
    backstop run --prompt 2 --model sim-large --rule-date 2026-10-01 [--gate]
    backstop demo                      # simulated runs + replay of every recorded cassette set
    backstop replay-check [--write]    # CI: replay real-model cassettes, compare with reviewed results
    backstop providers                 # which real-model providers are configured
    backstop record --model ollama/qwen2.5:7b-instruct --prompt 2   # real model → cassettes
    backstop eval-matchers · backstop ingest <csv> · backstop serve
"""

from __future__ import annotations

import json
import sys
from datetime import date

import typer

from backstop.config import get_settings
from backstop.core.clock import compliance_today
from backstop.db import SessionLocal, init_schema

app = typer.Typer(add_completion=False, no_args_is_help=True)


@app.callback()
def _invocation() -> None:
    """Every audit row one CLI invocation writes shares a correlation id."""
    import uuid

    from backstop.logging_setup import request_id_var

    request_id_var.set(f"cli-{uuid.uuid4().hex[:12]}")

# Provider notes and stats contain "≈", "→" and "—"; a Windows console defaults to cp1252
# and would crash on them. Output is UTF-8, with replacement rather than failure.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


@app.command()
def seed(rules_only: bool = False) -> None:
    """Load rules, contracts, workflow, models, corpus and the artifact inventory (idempotent)."""
    from backstop.core.rules_loader import RuleCorpusError, load_rules
    from backstop.harness import corpus as cp
    from backstop.harness import runner
    from backstop.scanner.service import load_inventory

    settings = get_settings()
    init_schema()
    with SessionLocal() as session:
        try:
            report = load_rules(session, settings.rules_dir, actor="system:rules-loader")
        except RuleCorpusError as exc:
            # The loader refuses history edited in place — by design. A database seeded
            # from older rule text needs a reset, not a traceback.
            typer.echo(f"rule corpus refused: {exc}", err=True)
            typer.echo("This database was seeded from different rule text. Reset it: "
                       "scripts/demo-up.ps1 -Fresh (or docker compose down -v), or delete backstop.db.", err=True)
            raise typer.Exit(code=1) from exc
        typer.echo(f"rules: +{report.rules_created} rules, +{report.versions_created} versions, "
                   f"{report.versions_updated} updated, {report.unchanged} unchanged")
        if rules_only:
            return
        runner.seed_models(session)
        runner.seed_workflow(session)
        contracts = runner.seed_contracts(session, settings.contracts_dir)
        chash = runner.seed_corpus(session)
        runner.seed_corpus(session, seed=cp.HOLDOUT_SEED, prefix=cp.HOLDOUT_PREFIX)
        assets = load_inventory(session, settings.fixtures_dir)
        session.commit()
        typer.echo(f"contracts: {len(contracts)} · corpus hash {chash[:16]} · artifacts: {len(assets)}")


@app.command()
def scan(live: bool = False, as_of: str | None = None, key: str | None = None, llm: bool = False) -> None:
    """Scan the artifact inventory and evaluate staleness. --llm adds span-verified model proposals (needs a key)."""
    from backstop.scanner.service import run_scan

    settings = get_settings()
    if live:
        settings.crawler_live = True
    init_schema()
    with SessionLocal() as session:
        outcome = run_scan(
            session, settings,
            idempotency_key=key or (f"cli:{compliance_today().isoformat()}:{as_of or 'today'}:"
                                    f"{'live' if live else 'snapshot'}{':llm' if llm else ''}"),
            live=live, as_of=date.fromisoformat(as_of) if as_of else None, actor="system:scanner", use_llm=llm,
        )
        typer.echo(("DEDUPLICATED " if outcome.deduplicated else "") + json.dumps(outcome.scan.stats, indent=2))


@app.command()
def run(prompt: int = 2, model: str = "sim-large", rule_date: str = "2026-10-01", adapter: str | None = None,
        trigger: str = "MANUAL", limit: int | None = None, gate: bool = False, corpus: str = "synthetic",
        judge_model: str | None = None, judge_n: int | None = None) -> None:
    """Execute the harness once. With --gate, exit 1 when the gate is RED (for CI).

    --adapter simulated|cassette|live · --corpus synthetic|holdout|ingested|all ·
    --judge-model <provider/model> (default: the run's model) · --judge-n 3 to spare free-tier quotas.
    """
    from backstop.harness.runner import execute_run

    settings = get_settings()
    init_schema()
    with SessionLocal() as session:
        try:
            outcome = execute_run(
                session, settings, workflow_code="qa-handoff", prompt_version=prompt, model_id=model,
                adapter_kind=adapter, rule_date=date.fromisoformat(rule_date), trigger=trigger, limit=limit,
                actor="system:runner", corpus=corpus, judge_model_id=judge_model, judge_n=judge_n,
            )
        except ValueError as exc:  # bad model / prompt / corpus / adapter: say so in one line
            typer.echo(f"run refused: {exc}", err=True)
            raise typer.Exit(code=2) from exc
        r = outcome.run
        typer.echo(f"run {r.id} {'(deduplicated) ' if outcome.deduplicated else ''}gate={r.gate} status={r.status}")
        typer.echo(json.dumps(r.stats.get("contracts", {}), indent=2))
        if gate and r.gate == "RED":
            raise typer.Exit(code=1)


@app.command()
def demo() -> None:
    """Seed, scan, and execute the demo's runs: four simulated acts, five recorded real-model replays, and two held-out replays.

    Then seed two labelled example test cases (one approved, one pending). Idempotent: a
    second invocation reuses every run and creates nothing new.
    """
    from backstop.harness.runner import execute_run
    from backstop.scanner.service import run_scan
    from backstop.scanner.sources import check_sources as _check_sources

    settings = get_settings()
    seed()
    with SessionLocal() as session:
        run_scan(session, settings, idempotency_key="demo:scan", live=False, as_of=date(2026, 10, 1), actor="system:scanner")
        _check_sources(session, settings, live=False, actor="system:source-watch")
        plan = [
            (1, "sim-large", date(2026, 9, 30), "MANUAL"),
            (1, "sim-large", date(2026, 10, 1), "RULE"),
            (2, "sim-large", date(2026, 10, 1), "PROMPT"),
            (2, "sim-small", date(2026, 10, 1), "MODEL"),
        ]
        for prompt, model, rd, trigger in plan:
            outcome = execute_run(session, settings, workflow_code="qa-handoff", prompt_version=prompt, model_id=model,
                                  adapter_kind="simulated", rule_date=rd, trigger=trigger, actor="system:runner",
                                  reuse_pre_override_run=True)
            typer.echo(f"v{prompt} {model} {rd} [{trigger}] → {outcome.run.gate} "
                       f"{json.dumps(outcome.run.stats.get('contracts', {}))}")

        # Real models: replay every recorded cassette set (no GPU, no network needed).
        from backstop.harness.replay import RULE_DATE, recorded_sets

        for rs in list(recorded_sets(session, settings)):
            outcome = execute_run(session, settings, workflow_code="qa-handoff", prompt_version=rs.prompt_version,
                                  model_id=rs.model_id, adapter_kind="cassette", rule_date=RULE_DATE,
                                  trigger=rs.trigger, actor="system:runner", judge_model_id=rs.judge_model_id,
                                  corpus=rs.corpus, reuse_pre_override_run=True)
            label = ("HELD-OUT, cassette" if rs.corpus == "holdout" else
                     f"{rs.trigger}, cassette" + (f", judge={rs.judge_model_id}" if rs.judge_model_id else ""))
            typer.echo(f"v{rs.prompt_version} {rs.model_id} {RULE_DATE} [{label}] → {outcome.run.gate} "
                       f"errors={outcome.run.stats.get('adapter_errors')} "
                       f"{json.dumps(outcome.run.stats.get('contracts', {}))}")

        # Last, after every run above has its numbers: two labelled example test cases so the
        # Test cases page shows the override → approval loop. Nothing above is re-scored.
        from backstop.harness.demo_examples import seed_example_test_cases

        for ex in seed_example_test_cases(session):
            typer.echo(f"seeded example test case: {ex['contract']} on {ex['transcript']} "
                       f"{ex['status']}{'' if ex['created'] else ' (already present)'}")


@app.command(name="replay-check")
def replay_check(write: bool = False) -> None:
    """Replay every recorded real-model cassette set; exit 1 unless each matches its reviewed result.

    The CI gate on real model output. Results are pinned in fixtures/cassettes/expected-results.json;
    --write regenerates that file after an intended change. Seeds, then replays: the cassette
    adapter never calls a live model, so a missing cassette is an adapter error and fails the check.
    """
    from backstop.harness.replay import (
        RULE_DATE,
        differences,
        load_expected,
        recorded_sets,
        summarize,
        write_expected,
    )
    from backstop.harness.runner import execute_run

    settings = get_settings()
    seed()
    actual: dict[str, dict] = {}
    with SessionLocal() as session:
        for rs in list(recorded_sets(session, settings)):
            run = execute_run(session, settings, workflow_code="qa-handoff", prompt_version=rs.prompt_version,
                              model_id=rs.model_id, adapter_kind="cassette", rule_date=RULE_DATE, trigger=rs.trigger,
                              actor="system:replay-check", judge_model_id=rs.judge_model_id, corpus=rs.corpus).run
            actual[rs.key] = summarize(run)
            failing = {c: v["FAIL"] + v["ERROR"] for c, v in run.stats.get("contracts", {}).items()}
            typer.echo(f"{rs.key}: gate={run.gate} adapter_errors={run.stats.get('adapter_errors')} "
                       f"FAIL+ERROR per contract {json.dumps(failing)}")
    if write:
        typer.echo(f"wrote {write_expected(settings, actual)}")
        return
    if not actual:
        typer.echo("replay-check: no recorded cassette sets found", err=True)
        raise typer.Exit(code=1)
    problems = differences(load_expected(settings), actual)
    errored = [k for k, v in actual.items() if v["adapter_errors"]]
    problems += [f"{k}: {actual[k]['adapter_errors']} transcript(s) did not replay from a cassette" for k in errored]
    if problems:
        typer.echo("replay-check FAILED: real-model results differ from the reviewed results", err=True)
        for line in problems:
            typer.echo(f"  {line}", err=True)
        raise typer.Exit(code=1)
    typer.echo(f"replay-check passed: {len(actual)} recorded real-model runs match their reviewed results")


@app.command()
def record(model: str = "ollama/qwen2.5:7b-instruct", prompt: int = 2, rule_date: str = "2026-10-01",
           limit: int | None = None, trigger: str = "MANUAL", judge_model: str | None = None,
           judge_n: int | None = None, corpus: str = "synthetic") -> None:
    """Run a real model through the cassette adapter: outputs are recorded under fixtures/cassettes and replayed offline afterwards.

    Works with any configured provider: ollama/<model> (local, free), groq/<model>,
    gemini/<model>, openrouter/<model> (free tiers; set the provider's API key), claude-* (paid).
    """
    from backstop.harness.runner import execute_run

    settings = get_settings()
    init_schema()
    with SessionLocal() as session:
        try:
            outcome = execute_run(session, settings, workflow_code="qa-handoff", prompt_version=prompt, model_id=model,
                                  adapter_kind="cassette", rule_date=date.fromisoformat(rule_date), trigger=trigger,
                                  limit=limit, actor="system:model-eval", judge_model_id=judge_model, judge_n=judge_n,
                                  corpus=corpus, record=True)
        except ValueError as exc:
            typer.echo(f"record refused: {exc}", err=True)
            raise typer.Exit(code=2) from exc
        r = outcome.run
        typer.echo(f"run {r.id} {'(deduplicated) ' if outcome.deduplicated else ''}gate={r.gate} status={r.status}")
        typer.echo(json.dumps({k: v for k, v in r.stats.items() if k in ("contracts", "adapter_errors", "cost")}, indent=2))


@app.command()
def providers() -> None:
    """Show which model providers are configured (keys / local Ollama) and their free-tier notes."""
    from backstop.harness import providers as pv
    from backstop.harness.openai_compat import probe_ollama

    for name, p in pv.PROVIDERS.items():
        ok = probe_ollama(p.base_url)["reachable"] if name == "ollama" else p.available()
        typer.echo(f"{name:11} {'READY' if ok else 'not configured':15} {p.notes}")
        for m in pv.MODELS:
            if m.provider == name:
                typer.echo(f"             - {m.model_id}  ({m.tier})")


@app.command(name="eval-matchers")
def eval_matchers(write: bool = True) -> None:
    """Evaluate the deterministic matchers against fixtures/matcher_golden.yaml; write docs/eval-report.md."""
    from backstop.config import REPO_ROOT
    from backstop.scanner import evaluate as ev

    settings = get_settings()
    golden = settings.fixtures_dir / "matcher_golden.yaml"
    report = ev.evaluate(golden)
    summary = report.to_dict()["summary"]
    typer.echo(json.dumps(summary))
    if write:
        out = REPO_ROOT / "docs" / "eval-report.md"
        out.write_text(ev.render_markdown(report, golden), encoding="utf-8")
        typer.echo(f"wrote {out}")


@app.command(name="check-sources")
def check_sources(live: bool = False) -> None:
    """Hash each rule's primary source page; open a RULE_SOURCE_CHANGED task when it changes."""
    from backstop.scanner.sources import check_sources as _check

    settings = get_settings()
    if live:
        settings.crawler_live = True
    init_schema()
    with SessionLocal() as session:
        typer.echo(json.dumps(_check(session, settings, live=live, actor="system:source-watch"), indent=2))


@app.command()
def ingest(path: str, fmt: str = "call-platform-csv") -> None:
    """Load transcripts from an export CSV (shape documented in fixtures/call_export_sample.csv)."""
    from pathlib import Path

    from backstop.harness.ingest import ingest_csv

    init_schema()
    with SessionLocal() as session:
        typer.echo(json.dumps(ingest_csv(session, Path(path).read_text(encoding="utf-8"), fmt=fmt, actor="system:ingest"), indent=2))


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8000, reload: bool = False,
          demo_today: str | None = typer.Option(None, help="Pin the compliance date, e.g. 2026-09-30 for the demo story "
                                                            "(sets BACKSTOP_DEMO_TODAY).")) -> None:
    import os

    import uvicorn

    if demo_today is not None:
        date.fromisoformat(demo_today)  # fail here, not on the first request
        os.environ["BACKSTOP_DEMO_TODAY"] = demo_today
        get_settings.cache_clear()
    uvicorn.run("backstop.main:app", host=host, port=port, reload=reload)


if __name__ == "__main__":
    app()
