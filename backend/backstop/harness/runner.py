"""Harness runner: seed the workflow/contracts/corpus, execute idempotent runs.

A run is keyed by everything that could change its outcome:

    run_key = workflow : prompt_hash : model : adapter : corpus_hash : contract_set_hash : rule_date
              : rule_set_hash

``contract_set_hash`` covers contracts.yaml and the source of the code that scores
outputs against it (see ``verdict_code_modules``), so editing a check re-scores.
``rule_set_hash`` covers the rule versions in force at ``rule_date`` and the versions the
prompt declares, with their content (see ``rule_set_hash``), so a rule change re-scores too.

Submitting the same key twice returns the first run (`deduplicated=True`) and
writes a `run.deduplicated` audit event. Runs are not resumed: a run that fails,
or that a crashed process left RUNNING for longer than ABANDONED_AFTER, gives
up its key, and the next identical request scores from scratch.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from backstop.config import Settings
from backstop.core import audit
from backstop.core.clock import compliance_today
from backstop.core.impact import in_force_version
from backstop.harness import adapters as ad
from backstop.harness import canary, cost, providers
from backstop.harness import contracts as ct
from backstop.harness import corpus as cp
from backstop.harness import workflow as wf
from backstop.models import (
    Asset,
    AssetVersion,
    Contract,
    ContractVersion,
    Model,
    PromptVersion,
    ReviewTask,
    Rule,
    RuleAssetEdge,
    RuleVersion,
    Run,
    RunResult,
    TestCase,
    Transcript,
    Workflow,
    WorkflowOutput,
    utcnow,
)

WORKFLOW_CODE = "qa-handoff"

log = logging.getLogger("backstop.runner")

MODELS = [
    {"provider": "simulated", "model_id": "sim-large", "label": "Simulated — large (clean profile)", "pinned": True,
     "notes": "Deterministic stand-in. Defect profile in fixtures/simulated_profiles.yaml."},
    {"provider": "simulated", "model_id": "sim-small", "label": "Simulated — small (defect-prone profile)", "pinned": True,
     "notes": "Deterministic stand-in with declared defects (numeric hallucination, span paraphrase, PII leak, timestamp misread)."},
    {"provider": "anthropic", "model_id": "claude-sonnet-5", "label": "Claude Sonnet 5 (paid)", "pinned": True,
     "notes": "Optional paid model; needs ANTHROPIC_API_KEY. Never run in this build — no cassettes exist for it."},
    {"provider": "anthropic", "model_id": "claude-haiku-4-5-20251001", "label": "Claude Haiku 4.5 (paid)", "pinned": True,
     "notes": "Optional paid model; needs ANTHROPIC_API_KEY. Never run in this build — no cassettes exist for it."},
] + [
    {"provider": spec.provider, "model_id": spec.model_id, "label": spec.label, "pinned": True,
     "notes": f"{spec.tier}. {spec.notes}"}
    for spec in providers.MODELS
]


# ------------------------------------------------------------------ seeding


def seed_models(session: Session) -> None:
    for spec in MODELS:
        if session.scalar(select(Model).where(Model.model_id == spec["model_id"])) is None:
            session.add(Model(**spec))
    session.flush()


def seed_workflow(session: Session) -> Workflow:
    workflow = session.scalar(select(Workflow).where(Workflow.code == WORKFLOW_CODE))
    if workflow is None:
        workflow = Workflow(
            code=WORKFLOW_CODE,
            name="Post-call QA & handoff record",
            description="transcript → extract (model) → check (contracts) → compose (model) → route (deterministic)",
        )
        session.add(workflow)
        session.flush()
    for version, spec in wf.PROMPTS.items():
        pv = session.scalar(
            select(PromptVersion).where(PromptVersion.workflow_id == workflow.id, PromptVersion.version == version)
        )
        if pv is None:
            asset_code = f"prompt-{WORKFLOW_CODE}-v{version}"
            asset = session.scalar(select(Asset).where(Asset.code == asset_code))
            if asset is None:
                asset = Asset(
                    code=asset_code,
                    type="workflow_prompt",
                    name=f"Workflow prompt {WORKFLOW_CODE} {spec['label']}",
                    url=None,
                    source_system="backstop-repo",
                    owner_role="ai-enablement",
                    is_synthetic=False,
                )
                session.add(asset)
                session.flush()
            pv = PromptVersion(
                workflow_id=workflow.id,
                version=version,
                label=spec["label"],
                prompt_hash=wf.prompt_hash(spec["text"]),
                text=spec["text"],
                author=spec["author"],
                notes=spec["notes"],
                encodes_rule_versions=spec["encodes_rule_versions"],
                asset_id=asset.id,
            )
            session.add(pv)
            session.flush()
            _declare_prompt_edges(session, pv, asset)
    session.flush()
    return workflow


def _prompt_asset_version(session: Session, pv: PromptVersion, asset: Asset) -> AssetVersion:
    """A prompt is an artifact like any page: its text gets a content-hashed version,
    so evidence bundles can pin exactly which prompt text an edge was drawn from."""
    digest = hashlib.sha256(pv.text.encode("utf-8")).hexdigest()
    version = session.scalar(select(AssetVersion).where(AssetVersion.asset_id == asset.id,
                                                        AssetVersion.content_hash == digest))
    if version is None:
        version = AssetVersion(asset_id=asset.id, content_hash=digest, content_text=pv.text, fetch_mode="repo")
        session.add(version)
        session.flush()
    return version


def _declare_prompt_edges(session: Session, pv: PromptVersion, asset: Asset) -> None:
    """Manual edges from the prompt's declared rule dependencies (span = the encoding sentence)."""
    version = _prompt_asset_version(session, pv, asset)
    for dep in pv.encodes_rule_versions:
        rule = session.scalar(select(Rule).where(Rule.code == dep["rule"]))
        if rule is None:
            continue
        rv = next((v for v in rule.versions if v.version == dep["version"]), None)
        if rv is None:
            continue
        span = _encoding_sentence(pv.text, dep["rule"])
        exists = session.scalar(
            select(RuleAssetEdge).where(
                RuleAssetEdge.rule_version_id == rv.id,
                RuleAssetEdge.asset_id == asset.id,
                RuleAssetEdge.evidence_span == span,
            )
        )
        if exists is None:
            session.add(
                RuleAssetEdge(
                    rule_version_id=rv.id,
                    asset_id=asset.id,
                    asset_version_id=version.id,
                    polarity="ENFORCES",
                    evidence_span=span,
                    span_offset=max(0, pv.text.find(span)),
                    detection="manual",
                    matcher="declared-dependency",
                    confidence=1.0,
                    status="confirmed",
                    confirmed_by=pv.author or "ai-enablement",
                )
            )


def _encoding_sentence(text: str, rule_code: str) -> str:
    key = {
        "tpmo-disclaimer-timing": "disclaimer",
        "soa-48h-wait": "Scope of Appointment",
        "superlatives": "Superlatives",
    }.get(rule_code, rule_code)
    for line in text.splitlines():
        if key.lower() in line.lower() and line.strip().startswith(("1.", "2.", "3.")):
            return line.strip()
    return f"[declared dependency on {rule_code}]"


# The code that turns a model output into a verdict and a run into a gate. Its source is
# part of the run key: a run is reused only when both the contract definitions and the
# code that applies them are unchanged. ``contracts`` is followed through its backstop
# imports (pii, workflow), so a new dependency joins the hash without a list to update;
# this module is hashed as one file because it holds the scoring loop, the override
# rules and gate_for, while its own imports (models, audit, adapters) do not judge.
_VERDICT_CODE_ROOTS = ("backstop.harness.contracts",)
_VERDICT_CODE_FILES = ("backstop.harness.runner",)


def _module_path(module: str) -> Path:
    spec = importlib.util.find_spec(module)
    if spec is None or spec.origin is None:
        raise RuntimeError(f"cannot locate the source of {module}")
    return Path(spec.origin)


def _backstop_imports(path: Path) -> set[str]:
    """Every ``backstop.*`` module a source file imports, at any depth in the file."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names if a.name.startswith("backstop."))
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("backstop"):
            for alias in node.names:
                # ``from backstop.harness import workflow`` imports a module; ``from
                # backstop.core.pii import find`` imports a name from one.
                child = f"{node.module}.{alias.name}"
                names.add(child if importlib.util.find_spec(child) is not None else node.module)
    return names


def verdict_code_modules() -> list[str]:
    """The modules whose source is hashed into every run key, sorted."""
    seen: set[str] = set()
    todo = list(_VERDICT_CODE_ROOTS)
    while todo:
        module = todo.pop()
        if module in seen:
            continue
        seen.add(module)
        todo.extend(_backstop_imports(_module_path(module)))
    return sorted(seen | set(_VERDICT_CODE_FILES))


def verdict_code_hash() -> str:
    """SHA-256 over the verdict code's source, line endings normalised so a Windows
    checkout and a Linux one produce the same run key."""
    digest = hashlib.sha256()
    for module in verdict_code_modules():
        source = _module_path(module).read_bytes().replace(b"\r\n", b"\n")
        digest.update(module.encode() + b"\0" + source + b"\0")
    return digest.hexdigest()


def contract_set_hash(contracts_dir) -> str:
    """Identity of the contract set a run was scored under: ``contracts.yaml`` *and* the
    code that applies it. Hashing the YAML alone let a changed check hide behind a cache
    hit: an identical request returned the run scored by the old code."""
    digest = hashlib.sha256((contracts_dir / "contracts.yaml").read_bytes().replace(b"\r\n", b"\n"))
    digest.update(b"\0verdict-code\0" + verdict_code_hash().encode())
    return digest.hexdigest()[:16]


# Contract fields whose change alters what a verdict means. A YAML edit to any of
# them appends a ContractVersion; the Contract row mirrors the latest definition.
_CONTRACT_ROW_FIELDS = ("title", "description", "severity", "kind", "check", "owner_role")


def _contract_definition(spec: dict, rule: Rule | None) -> dict[str, Any]:
    """The YAML entry reduced to the fields that define a contract version."""
    return {
        "title": spec["title"],
        "description": (spec.get("description") or "").strip(),
        "severity": spec["severity"],
        "kind": spec["kind"],
        "check": spec["check"],
        "owner_role": spec.get("owner_role", "ai-enablement"),
        "rule_id": rule.id if rule else None,
        "spec": dict(spec.get("spec") or {}, n_runs=spec.get("n_runs")),
        "judge_model_id": spec.get("judge_model_id"),
        "n_runs": spec.get("n_runs"),
    }


def _snapshot(definition: dict[str, Any]) -> dict[str, Any]:
    """The row fields a version keeps in its spec, so it keeps its meaning (e.g. its
    severity) after a later edit moves the Contract row. Read by `models.version_severity`."""
    return {f: definition[f] for f in _CONTRACT_ROW_FIELDS}


def _stored_definition(contract: Contract) -> dict[str, Any]:
    latest = contract.versions[-1]
    return {
        **{f: getattr(contract, f) for f in _CONTRACT_ROW_FIELDS},
        "rule_id": contract.rule_id,
        # "_"-prefixed keys are bookkeeping written below, not part of the check's spec.
        "spec": {k: v for k, v in (latest.spec or {}).items() if not k.startswith("_")},
        "judge_model_id": latest.judge_model_id,
        "n_runs": latest.n_runs,
    }


def check_contracts_seeded(session: Session, contracts_dir) -> None:
    """Refuse to score under a contract set the database does not hold.

    The run key hashes ``contracts.yaml`` on disk, but scoring reads the seeded contracts. If
    the YAML was edited without ``backstop seed``, a run would claim the new set while being
    gated by the old one. A run with no contracts at all would gate GREEN on nothing."""
    doc = yaml.safe_load((contracts_dir / "contracts.yaml").read_text(encoding="utf-8"))
    specs = {spec["code"]: spec for spec in doc.get("contracts") or []}
    stored = {c.code: c for c in session.scalars(select(Contract)).all()}
    if not specs or not stored:
        raise ValueError("no contracts to score against; run `backstop seed`")
    missing = sorted(set(specs) - set(stored))
    if missing:
        raise ValueError(f"contracts in contracts.yaml are not seeded: {missing}; run `backstop seed`")
    extra = sorted(set(stored) - set(specs))
    if extra:
        # Seeding never deletes a contract (past runs point at its versions), so reseeding cannot
        # clear this; say what can.
        raise ValueError(f"seeded contracts are missing from contracts.yaml: {extra}; restore them in "
                         "contracts.yaml, or start from a fresh database")
    for code, spec in specs.items():
        contract = stored[code]
        rule = session.scalar(select(Rule).where(Rule.code == spec["rule"])) if spec.get("rule") else None
        if not contract.versions or _stored_definition(contract) != _contract_definition(spec, rule):
            raise ValueError(f"contract {code} in contracts.yaml differs from the seeded version; "
                             "run `backstop seed`")


def seed_contracts(session: Session, contracts_dir, *, actor: str = "system:seed") -> list[Contract]:
    """Sync contracts/contracts.yaml into the database.

    New contracts get v1. For an existing contract, a changed definition (title, description,
    severity, kind, check, owner, rule, spec, judge, n_runs) appends version N+1 effective today,
    updates the Contract row, and writes a ``contract.version_created`` audit event with the
    before/after of every changed field. Unchanged YAML is a no-op. Past runs keep pointing at
    the version they used; nothing is rewritten.
    """
    doc = yaml.safe_load((contracts_dir / "contracts.yaml").read_text(encoding="utf-8"))
    out: list[Contract] = []
    for spec in doc["contracts"]:
        contract = session.scalar(select(Contract).where(Contract.code == spec["code"]))
        rule = session.scalar(select(Rule).where(Rule.code == spec["rule"])) if spec.get("rule") else None
        wanted = _contract_definition(spec, rule)
        if contract is None:
            contract = Contract(code=spec["code"], rule_id=wanted["rule_id"],
                                **{f: wanted[f] for f in _CONTRACT_ROW_FIELDS})
            session.add(contract)
            session.flush()
        if not contract.versions:
            session.add(
                ContractVersion(
                    contract_id=contract.id,
                    version=1,
                    spec={**wanted["spec"], "_definition": _snapshot(wanted)},
                    effective_from=date(2026, 9, 1),
                    judge_model_id=wanted["judge_model_id"],
                    n_runs=wanted["n_runs"],
                )
            )
            session.flush()
            session.refresh(contract, ["versions"])
        else:
            stored = _stored_definition(contract)
            if stored != wanted:
                changed = sorted(k for k in wanted if stored[k] != wanted[k])
                previous = contract.versions[-1]
                if "_definition" not in (previous.spec or {}):
                    # Seeded before versions carried a snapshot. Until this edit the row still
                    # describes it, so record that now; afterwards the row describes the new one.
                    previous.spec = {**(previous.spec or {}), "_definition": _snapshot(stored)}
                for f in _CONTRACT_ROW_FIELDS:
                    setattr(contract, f, wanted[f])
                contract.rule_id = wanted["rule_id"]
                cv = ContractVersion(
                    contract_id=contract.id,
                    version=previous.version + 1,
                    spec={**wanted["spec"], "_definition": _snapshot(wanted)},
                    effective_from=compliance_today(),
                    judge_model_id=wanted["judge_model_id"],
                    n_runs=wanted["n_runs"],
                )
                session.add(cv)
                session.flush()
                session.refresh(contract, ["versions"])
                audit.record(
                    session,
                    actor=actor,
                    event_type="contract.version_created",
                    entity_type="contract",
                    entity_id=contract.id,
                    payload={
                        "contract": contract.code,
                        "version": cv.version,
                        "previous_version": previous.version,
                        "changed": changed,
                        "before": {k: stored[k] for k in changed},
                        "after": {k: wanted[k] for k in changed},
                        "source": "contracts.yaml",
                    },
                )
        out.append(contract)
    session.flush()
    return out


def seed_corpus(session: Session, seed: int = 2026, prefix: str = "T") -> str:
    corpus = cp.generate(seed, prefix)
    chash = cp.corpus_hash(corpus)
    for item in corpus:
        t = session.scalar(select(Transcript).where(Transcript.code == item["code"]))
        if t is None:
            session.add(
                Transcript(
                    code=item["code"],
                    corpus_hash=chash,
                    product_line=item["product_line"],
                    synthetic=True,
                    text=item["text"],
                    labels=item["labels"],
                    duration_seconds=item["duration_seconds"],
                )
            )
    session.flush()
    return chash


# ------------------------------------------------------------------ execution


@dataclass
class RunOutcome:
    run: Run
    deduplicated: bool


def _rule_params_in_force(session: Session, as_of: date) -> dict[str, dict[str, Any]]:
    params: dict[str, dict[str, Any]] = {}
    for rule in session.scalars(select(Rule)).all():
        v = in_force_version(rule, as_of)
        if v is not None:
            params[rule.code] = v.params
    return params


def _version_identity(rule: Rule, v: RuleVersion) -> dict[str, Any]:
    return {"rule": rule.code, "version": v.version, "status": v.status,
            "effective_from": v.effective_from.isoformat() if v.effective_from else None,
            "effective_to": v.effective_to.isoformat() if v.effective_to else None,
            "params": v.params, "clause_text": v.clause_text}


def rule_set_hash(session: Session, as_of: date, pv: PromptVersion) -> str:
    """Identity of the rules a run is scored under: every version in force at ``as_of``
    (what the contracts read through ``logic_in_force``) and every version the prompt
    declares (``logic_declared_by_prompt``), each with its dates, params and clause text.

    The run key used to carry the rule *date* only. An independent review closed a version,
    added the next one and reloaded the rules; the identical request then came back
    ``deduplicated`` with verdicts scored under the old rule. With this hash in the key, a
    changed rule set is a new key and the request scores afresh."""
    in_force = []
    for rule in sorted(session.scalars(select(Rule)).all(), key=lambda r: r.code):
        v = in_force_version(rule, as_of)
        if v is not None:
            in_force.append(_version_identity(rule, v))
    declared = []
    for dep in sorted(pv.encodes_rule_versions, key=lambda d: (d["rule"], d["version"])):
        declared_rule = session.scalar(select(Rule).where(Rule.code == dep["rule"]))
        dv = next((x for x in declared_rule.versions if x.version == dep["version"]), None) if declared_rule else None
        declared.append(_version_identity(declared_rule, dv) if declared_rule and dv else dict(dep, missing=True))
    blob = json.dumps({"in_force": in_force, "declared": declared}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def _rule_params_declared(session: Session, pv: PromptVersion) -> dict[str, dict[str, Any]]:
    params: dict[str, dict[str, Any]] = {}
    for dep in pv.encodes_rule_versions:
        rule = session.scalar(select(Rule).where(Rule.code == dep["rule"]))
        if rule is None:
            continue
        v = next((x for x in rule.versions if x.version == dep["version"]), None)
        if v is not None:
            params[rule.code] = v.params
    return params


def gate_for(results: list[RunResult], severity_by_version: dict[str, str]) -> str:
    """RED on a failed BLOCK-severity check, AMBER on anything else not passing, else GREEN.
    `severity_by_version` maps contract version id to the severity that version was scored with."""
    red = amber = False
    for r in results:
        if overridden(r):
            continue  # a human already decided this exact call; the approved test case says why
        if r.outcome == "ERROR" and isinstance(r.evidence, dict) and r.evidence.get("not_evaluated"):
            # An unlabelled call can't be judged: that needs a human (amber), it isn't a failure (red).
            amber = True
            continue
        if r.outcome in ("FAIL", "ERROR") and severity_by_version[r.contract_version_id] == "BLOCK":
            red = True
        elif r.outcome in ("FLAG", "FAIL", "ERROR"):
            amber = True
    return "RED" if red else ("AMBER" if amber else "GREEN")


def overridden(result: RunResult) -> bool:
    return isinstance(result.evidence, dict) and "override" in result.evidence


def _override_still_applies(case: TestCase, verdict: ct.Verdict) -> bool:
    """An override decided under one reading of the rule does not survive a change in the
    rule logic the contract applied."""
    decided_under = ((case.expected or {}).get("evidence_at_override") or {}).get("rule_logic")
    if decided_under is None:  # contract reads no rule parameters (schema, spans, figures, PII)
        return True
    return (verdict.evidence or {}).get("rule_logic") == decided_under


@dataclass(frozen=True)
class OverrideScope:
    """What an override was decided on, besides the failure itself: the model, the prompt
    (by hash) and the adapter that produced the output. A field is None when it is unknown."""

    model_id: str | None
    prompt_hash: str | None
    adapter: str | None

    @classmethod
    def of_run(cls, run: Run) -> OverrideScope:
        return cls(model_id=run.model.model_id, prompt_hash=run.prompt_version.prompt_hash, adapter=run.adapter)


def decided_scope(session: Session, case: TestCase) -> OverrideScope:
    """The model, prompt and adapter whose output the override was decided on.

    Stored on the test case when it is created. An older case lacks some of them; those
    are read through its review task to the overridden result's run.
    """
    expected = case.expected or {}
    stored = OverrideScope(model_id=expected.get("model_id"), prompt_hash=expected.get("prompt_hash"),
                           adapter=expected.get("adapter"))
    if stored.model_id and stored.prompt_hash and stored.adapter:
        return stored
    task = session.get(ReviewTask, case.review_task_id)
    rr = session.get(RunResult, task.run_result_id) if task is not None and task.run_result_id else None
    if rr is None:
        return stored
    run = OverrideScope.of_run(rr.run)
    return OverrideScope(model_id=stored.model_id or run.model_id, prompt_hash=stored.prompt_hash or run.prompt_hash,
                         adapter=stored.adapter or run.adapter)


def override_mismatch(case: TestCase, check: str, verdict: ct.Verdict, scope: OverrideScope,
                      decided: OverrideScope) -> str | None:
    """Why an approved override does NOT decide `verdict`, or None when it does.

    An override is a human decision about one failure: this contract, this call, this
    model, this prompt, this adapter, and this exact failure (`contracts.failure_fingerprint`).
    It never mutes a different failure on the same call (a new PII value, another invented
    figure), the same failure produced by another model, prompt or adapter, or the same
    failure under different rule logic.
    """
    expected = case.expected or {}
    overrode = expected.get("overrode", "FAIL")
    if not _override_still_applies(case, verdict):
        return "the rule logic in force differs from the logic the override was decided under"
    if decided.model_id is not None and decided.model_id != scope.model_id:
        return f"the override was decided on {decided.model_id}'s output; this is {scope.model_id}"
    if decided.prompt_hash is not None and decided.prompt_hash != scope.prompt_hash:
        return (f"the override was decided on the output of prompt {decided.prompt_hash[:16]}; "
                f"this is prompt {(scope.prompt_hash or '')[:16]}")
    if decided.adapter is not None and decided.adapter != scope.adapter:
        return f"the override was decided on {decided.adapter} output; this is {scope.adapter} output"
    if verdict.outcome != overrode:
        return f"the override decided a {overrode}; this verdict is {verdict.outcome}"
    decided_fp = expected.get("fingerprint") or ct.failure_fingerprint(check, overrode, expected.get("evidence_at_override"))
    if ct.failure_fingerprint(check, verdict.outcome, verdict.evidence) != decided_fp:
        return "this failure is not the one the override decided (different evidence)"
    return None


def _approved_overrides(session: Session, transcripts: list[Transcript]) -> dict[tuple[str, str], TestCase]:
    """Approved, unexpired test cases keyed by (contract_id, transcript_id).

    This is the loop the review queue promises: a reviewer overrides a verdict on
    one call, a *different* person approves it, and from then on every run treats
    that exact contract-on-call verdict as decided — it is still computed and
    shown, but it no longer blocks the gate or reopens a task. Expiry puts it back.
    """
    ids = [t.id for t in transcripts]
    if not ids:
        return {}
    now = utcnow()
    cases = session.scalars(select(TestCase).where(
        TestCase.status == "APPROVED", TestCase.transcript_id.in_(ids))).all()
    return {(tc.contract_id, tc.transcript_id): tc for tc in cases
            if tc.transcript_id is not None  # always true: the IN filter above excludes NULL
            and (tc.expires_at.replace(tzinfo=UTC) if tc.expires_at.tzinfo is None else tc.expires_at) > now}


RUN_KEY_MAX = 160  # Run.run_key column width


def bounded_run_key(key: str) -> str:
    """Keep the readable key when it fits; otherwise truncate and append a hash of the full key."""
    if len(key) <= RUN_KEY_MAX:
        return key
    digest = hashlib.sha256(key.encode()).hexdigest()[:16]
    return f"{key[: RUN_KEY_MAX - len(digest) - 1]}#{digest}"


def _resolve_adapter(model: Model, adapter_kind: str | None, settings: Settings) -> str:
    """Pick the adapter and refuse combinations that would mislabel a run."""
    if adapter_kind == "anthropic":
        adapter_kind = "live"
    if adapter_kind is None:
        # Simulated models run simulated; real models replay cassettes unless told
        # otherwise. A missing cassette is an adapter error, never a silent live call:
        # only `backstop record` may fall back to the live provider.
        adapter_kind = "simulated" if model.provider == "simulated" else (
            settings.default_adapter if settings.default_adapter not in ("simulated", "anthropic") else "cassette"
        )
    if model.provider == "simulated" and adapter_kind != "simulated":
        raise ValueError("simulated models only run on the simulated adapter")
    if model.provider != "simulated" and adapter_kind == "simulated":
        raise ValueError(f"{model.model_id} is a real model; use adapter 'live' or 'cassette'")
    return adapter_kind


def _select_transcripts(session: Session, corpus: str, limit: int | None) -> list[Transcript]:
    query = select(Transcript).order_by(Transcript.code)
    if corpus == "synthetic":
        # The development corpus only; the held-out draw is opt-in so no ordinary
        # run (or the demo's numbers) ever sees it.
        query = query.where(Transcript.synthetic.is_(True), Transcript.code.like("T%"))
    elif corpus == "holdout":
        query = query.where(Transcript.synthetic.is_(True), Transcript.code.like(f"{cp.HOLDOUT_PREFIX}%"))
    elif corpus == "ingested":
        query = query.where(Transcript.synthetic.is_(False))
    elif corpus != "all":
        raise ValueError("corpus must be synthetic, holdout, ingested or all")
    transcripts = list(session.scalars(query).all())
    if not transcripts:
        raise ValueError(f"no transcripts in corpus '{corpus}'")
    if limit is not None:
        if limit < 1:
            raise ValueError("limit must be >= 1")
        transcripts = transcripts[:limit]
    return transcripts


def _score(session: Session, run: Run, adapter, pv: PromptVersion, transcripts: list[Transcript],
           contracts: list[Contract], versions: dict[str, ContractVersion], logic_in_force: dict[str, Any],
           logic_declared: dict[str, Any], overrides: dict[tuple[str, str], TestCase],
           judge_n: int | None) -> tuple[list[RunResult], int, dict[str, int]]:
    """Generate one output per transcript and run every contract on it.

    The model sees what the prompt DECLARES; contracts judge against the rule IN
    FORCE on the run's date. When those differ, contracts fail — that is the point.
    """
    errors = 0
    results: list[RunResult] = []
    test_case_stats = {"in_scope": len(overrides), "applied": 0, "agreeing": 0, "not_applicable": 0}
    scope = OverrideScope.of_run(run)
    decided_scopes = {case.id: decided_scope(session, case) for case in overrides.values()}
    for t in transcripts:
        result = adapter.generate(pv.text, t.text, t.code, t.labels, logic_declared)
        output, validation_error = (None, result.error) if result.error else wf.validate_output(result.raw)
        route = "BLOCK"
        if output is not None:
            output.route = wf.route(output.extraction)
            route = output.route
        session.add(WorkflowOutput(
            run_id=run.id, transcript_id=t.id, output=output.model_dump() if output else result.raw, route=route,
            latency_ms=result.latency_ms, usage=result.usage, error=result.error or validation_error,
        ))
        if result.error:
            errors += 1
        ctx = ct.CheckContext(raw=result.raw, output=output, validation_error=validation_error, transcript=t.text,
                              transcript_code=t.code, labels=t.labels, logic=logic_in_force, spec={}, adapter=adapter,
                              prompt=pv.text)
        for contract in contracts:
            cv = versions[contract.id]
            ctx.spec = dict(cv.spec or {}, n_runs=judge_n or cv.n_runs)
            try:
                verdict = ct.REGISTRY[contract.check](ctx)
            except Exception as exc:  # noqa: BLE001 - a broken check is a result, not a crash
                verdict = ct.Verdict("ERROR", {"error": f"{type(exc).__name__}: {exc}"})
            case = overrides.get((contract.id, t.id))
            if case is not None and verdict.outcome == case.expected.get("outcome", "PASS"):
                test_case_stats["agreeing"] += 1  # the model now produces the corrected verdict
            elif case is not None and verdict.outcome != "ERROR":  # a missing output is not what the human decided about
                reason = override_mismatch(case, contract.check, verdict, scope, decided_scopes[case.id])
                if reason is not None:
                    # Not the failure the human decided (another failure, model, prompt, adapter or rule logic):
                    # the verdict counts and the finding reopens.
                    test_case_stats["not_applicable"] += 1
                    verdict = ct.Verdict(verdict.outcome, {**(verdict.evidence or {}), "override_not_applicable": {
                        "test_case_id": case.id, "reason": reason}})
                else:
                    test_case_stats["applied"] += 1
                    verdict = ct.Verdict(verdict.outcome, {**(verdict.evidence or {}), "override": {
                        "test_case_id": case.id, "reason_code": case.reason_code,
                        "created_by": case.created_by, "approver": case.approver}})
            rr = RunResult(run_id=run.id, transcript_id=t.id, contract_version_id=cv.id, outcome=verdict.outcome,
                           evidence=verdict.evidence, latency_ms=result.latency_ms)
            session.add(rr)
            results.append(rr)
    session.flush()
    return results, errors, test_case_stats


def _route_review(session: Session, run: Run, results: list[RunResult],
                  contracts_by_version: dict[str, Contract], n_transcripts: int,
                  *, finding_scope: str) -> tuple[int, int]:
    """Open review items. Returns (actionable tasks opened, advisory items opened).

    The point is a SMALLER human review surface, not a ticket per observation:
      actionable — one task per FAIL of a BLOCK-severity deterministic contract
                   (deduplicated per run/transcript/contract). These gate a release.
      advisory   — FLAG-severity and JUDGED contracts: one aggregate item per
                   run × contract, listing the transcripts. Visible, never a queue.
    ERROR is not a finding about the call — it is a missing output (adapter failure,
    invalid schema, no ground truth) that the schema contract or the run's
    adapter_errors already surface — so it opens nothing. Nor does a verdict an
    approved test case already decided, nor a finding already open: the same
    prompt, model and rule date failing the same contract on the same call (e.g. a
    rerun that only swaps the judge) is one finding, not two tasks.
    """
    opened = advisory = 0
    grouped: dict[str, list[RunResult]] = {}
    for rr in results:
        if rr.outcome in ("PASS", "ERROR") or overridden(rr):
            continue
        contract = contracts_by_version[rr.contract_version_id]
        if contract.kind == "JUDGED" or contract.severity != "BLOCK":
            grouped.setdefault(contract.code, []).append(rr)
            continue
        dedupe_key = f"finding:{finding_scope}:{rr.transcript_id}:{contract.code}"
        if isinstance(rr.evidence, dict) and "override_not_applicable" in rr.evidence:
            # The earlier finding on this call was overridden; this is a different failure,
            # so it gets its own task instead of deduplicating into the closed one.
            dedupe_key += ":" + ct.failure_fingerprint(contract.check, rr.outcome, rr.evidence)[:16]
        if session.scalar(select(ReviewTask).where(ReviewTask.dedupe_key == dedupe_key)) is None:
            session.add(ReviewTask(
                kind="FLAGGED_RESULT", dedupe_key=dedupe_key, state="open", run_result_id=rr.id,
                reason=f"{contract.code} {rr.outcome}: {contract.title}", assignee_role="compliance",
                payload={"run_id": run.id, "contract": contract.code, "severity": contract.severity,
                         "transcript_id": rr.transcript_id, "lane": "actionable"},
            ))
            opened += 1
    for code, flagged in grouped.items():
        contract = contracts_by_version[flagged[0].contract_version_id]
        dedupe_key = f"judged:{run.id}:{code}"
        if session.scalar(select(ReviewTask).where(ReviewTask.dedupe_key == dedupe_key)) is not None:
            continue
        if contract.kind == "JUDGED":
            means = [m for m in (r.evidence.get("mean") for r in flagged if isinstance(r.evidence, dict)) if m is not None]
            detail = f"judge mean {round(sum(means) / max(1, len(means)), 2)}"
        else:
            detail = f"{contract.severity}-severity, deterministic"
        session.add(ReviewTask(
            kind="FLAGGED_RESULT", dedupe_key=dedupe_key, state="open", run_result_id=flagged[0].id,
            reason=f"{code} flagged {len(flagged)}/{n_transcripts} transcripts (advisory; {detail})",
            assignee_role=contract.owner_role,
            payload={"run_id": run.id, "contract": code, "severity": contract.severity, "aggregate": True,
                     "lane": "advisory", "flagged_transcripts": [r.transcript.code for r in flagged][:60]},
        ))
        advisory += 1
    session.flush()
    return opened, advisory


def _fail_run(session: Session, run: Run, actor: str, error: str) -> RunOutcome:
    run.status = "FAILED"
    run.gate = "GREY"
    run.finished_at = utcnow()
    # Reassign: in-place mutation of a plain JSON column is not persisted.
    run.stats = {**(run.stats or {}), "error": error}
    audit.record(session, actor=actor, event_type="run.failed", entity_type="run", entity_id=run.id,
                 payload={"error": error})
    session.commit()
    return RunOutcome(run, deduplicated=False)


# A RUNNING run older than this was abandoned by a crashed process (the longest recorded
# live run took under an hour), so its key may be retired and the run started again.
ABANDONED_AFTER = timedelta(hours=3)


def _abandoned(run: Run) -> bool:
    if run.status != "RUNNING" or run.started_at is None:
        return False
    started = run.started_at if run.started_at.tzinfo else run.started_at.replace(tzinfo=UTC)
    return datetime.now(UTC) - started > ABANDONED_AFTER


def execute_run(
    session: Session,
    settings: Settings,
    *,
    workflow_code: str,
    prompt_version: int,
    model_id: str,
    adapter_kind: str | None,
    rule_date: date,
    trigger: str = "MANUAL",
    limit: int | None = None,
    actor: str = "system",
    corpus: str = "synthetic",
    judge_model_id: str | None = None,
    judge_n: int | None = None,
    reuse_pre_override_run: bool = False,
    record: bool = False,
) -> RunOutcome:
    """One run: resolve → key (dedupe) → score → route review items → gate and stats.

    ``reuse_pre_override_run`` is for ``backstop demo`` only: when approved test cases
    change the key, a COMPLETE run under the key *without* them is returned instead of
    executing again, so restarting the demo never re-scores its seeded runs (their
    numbers are asserted). Every other caller leaves it off and honours the overrides.
    """
    workflow = session.scalar(select(Workflow).where(Workflow.code == workflow_code))
    if workflow is None:
        raise ValueError(f"unknown workflow {workflow_code}")
    pv = session.scalar(
        select(PromptVersion).where(PromptVersion.workflow_id == workflow.id, PromptVersion.version == prompt_version)
    )
    if pv is None:
        raise ValueError(f"unknown prompt version {prompt_version}")
    model = session.scalar(select(Model).where(Model.model_id == model_id))
    if model is None:
        raise ValueError(f"unknown model {model_id}")
    adapter_kind = _resolve_adapter(model, adapter_kind, settings)
    judge_model_id = judge_model_id or model_id
    if judge_model_id != model_id and model.provider == "simulated":
        raise ValueError("simulated runs judge with the simulated adapter only")
    if judge_n is not None and not 1 <= judge_n <= 10:
        raise ValueError("judge_n must be between 1 and 10")
    transcripts = _select_transcripts(session, corpus, limit)

    # ---- key: same inputs, same run (idempotent), unless the last attempt failed
    corpus_hash = hashlib.sha256("|".join(f"{t.code}:{t.corpus_hash}" for t in transcripts).encode()).hexdigest()[:16]
    check_contracts_seeded(session, settings.contracts_dir)
    cs_hash = contract_set_hash(settings.contracts_dir)
    rs_hash = rule_set_hash(session, rule_date, pv)
    tag = "" if judge_model_id == model_id and judge_n is None else f":judge={judge_model_id}:n={judge_n or 'default'}"
    # Approving an override changes what a run means, so it changes the key:
    # otherwise the rerun after approval would dedupe to the run before it.
    overrides = _approved_overrides(session, transcripts)
    pre_override_key = bounded_run_key(
        f"{workflow_code}:{pv.prompt_hash}:{model_id}:{adapter_kind}:{corpus_hash}:{cs_hash}:{rule_date.isoformat()}"
        f":{rs_hash}{tag}"
    )
    if overrides:
        tag += ":tc=" + hashlib.sha256("|".join(sorted(tc.id for tc in overrides.values())).encode()).hexdigest()[:8]
    run_key = bounded_run_key(
        f"{workflow_code}:{pv.prompt_hash}:{model_id}:{adapter_kind}:{corpus_hash}:{cs_hash}:{rule_date.isoformat()}"
        f":{rs_hash}{tag}"
    )
    existing = session.scalar(select(Run).where(Run.run_key == run_key))
    if existing is None and overrides and reuse_pre_override_run:
        existing = session.scalar(select(Run).where(Run.run_key == pre_override_key, Run.status == "COMPLETE"))
    retry_of: str | None = None
    if existing is not None and (existing.status == "FAILED" or _abandoned(existing)):
        # A failed run has no verdict to reuse; caching it would pin the failure
        # (e.g. a missing API key) forever. A run left RUNNING by a crashed process
        # is the same case. Retire its key and run again.
        retry_of = existing.id
        existing.run_key = bounded_run_key(f"{run_key}:failed:{existing.id[:8]}")
        session.flush()
        existing = None
    if existing is not None:
        audit.record(session, actor=actor, event_type="run.deduplicated", entity_type="run", entity_id=existing.id,
                     payload={"run_key": run_key})
        session.commit()
        return RunOutcome(existing, deduplicated=True)

    run = Run(run_key=run_key, workflow_id=workflow.id, prompt_version_id=pv.id, model_id=model.id,
              adapter=adapter_kind, corpus_hash=corpus_hash, contract_set_hash=cs_hash, rule_date=rule_date,
              trigger=trigger, status="RUNNING", gate="GREY", requested_by=actor,
              stats={"transcripts": len(transcripts), "corpus": corpus, "rule_set_sha256": rs_hash})
    session.add(run)
    session.flush()
    audit.record(session, actor=actor, event_type="run.started", entity_type="run", entity_id=run.id,
                 payload={"run_key": run_key, "prompt_version": prompt_version, "model": model_id,
                          "adapter": adapter_kind, "rule_date": rule_date.isoformat(), "trigger": trigger,
                          "retry_of": retry_of})
    # Commit before scoring: the run is visible as RUNNING at once, and the audit-chain
    # lock taken by the row above is released instead of being held for the whole run
    # (a live model run takes minutes; every other audited write would wait behind it).
    session.commit()
    try:
        adapter = ad.build_adapter(adapter_kind, model_id=model_id, fixtures_dir=settings.fixtures_dir,
                                   prompt_hash=pv.prompt_hash, api_key=settings.anthropic_api_key,
                                   judge_model_id=judge_model_id, record=record)
    except ValueError as exc:
        return _fail_run(session, run, actor, str(exc))
    try:
        return _score_and_close(session, settings, run, adapter, pv, transcripts, overrides, corpus=corpus,
                                rule_date=rule_date, model_id=model_id, adapter_kind=adapter_kind,
                                judge_model_id=judge_model_id, judge_n=judge_n, actor=actor)
    except Exception as exc:
        # The run was committed as RUNNING; left that way, every identical request would
        # dedupe to it until it counts as abandoned. Discard the partial results, record
        # the failure (which retires the key on the next attempt), then let the caller see it.
        log.exception("run %s failed while scoring", run.id)
        session.rollback()
        try:
            _fail_run(session, run, actor, f"{type(exc).__name__}: {exc}")
        except Exception:
            session.rollback()
            log.exception("could not mark run %s FAILED; it will be retried once abandoned", run.id)
        raise


def _score_and_close(session: Session, settings: Settings, run: Run, adapter, pv: PromptVersion,
                     transcripts: list[Transcript], overrides: dict[tuple[str, str], TestCase], *, corpus: str,
                     rule_date: date, model_id: str, adapter_kind: str, judge_model_id: str,
                     judge_n: int | None, actor: str) -> RunOutcome:
    """Score every transcript, open review items, set the gate and stats, and commit."""
    # ---- score
    contracts = list(session.scalars(select(Contract)).all())
    versions = {c.id: c.versions[-1] for c in contracts}
    contracts_by_version = {c.versions[-1].id: c for c in contracts}
    logic_in_force = wf.rule_logic_from_params(_rule_params_in_force(session, rule_date))
    logic_declared = wf.rule_logic_from_params(_rule_params_declared(session, pv))
    results, errors, test_case_stats = _score(session, run, adapter, pv, transcripts, contracts, versions,
                                              logic_in_force, logic_declared, overrides, judge_n)
    if corpus == "holdout":
        # Held-out calls are never put in front of a reviewer: reading them would turn
        # them into development calls. Their results are for the numbers only.
        opened = advisory = 0
    else:
        opened, advisory = _route_review(session, run, results, contracts_by_version, len(transcripts),
                                         # hashed: dedupe_key is 200 chars and model ids can be long
                                         finding_scope=hashlib.sha256(
                                             f"{pv.prompt_hash}:{model_id}:{rule_date.isoformat()}".encode()
                                         ).hexdigest()[:16])

    # ---- gate: a run whose adapter produced nothing has no verdict — GREY, not RED
    run.status = "COMPLETE" if errors < len(transcripts) else "FAILED"
    run.gate = (gate_for(results, {v.id: v.severity for v in versions.values()})
                if run.status == "COMPLETE" else "GREY")
    run.finished_at = utcnow()
    summary: dict[str, dict[str, int]] = {}
    for rr in results:
        code = contracts_by_version[rr.contract_version_id].code
        summary.setdefault(code, {"PASS": 0, "FAIL": 0, "FLAG": 0, "ERROR": 0})[rr.outcome] += 1

    # ---- judge canary (only when a judged contract ran): the judge re-scores fixed
    # notes against author-set bands. A calibration check, not longitudinal drift.
    judged = [c for c in contracts if c.kind == "JUDGED"]
    n_judge = int(judge_n or (versions[judged[0].id].n_runs if judged else 0) or 5)
    canary_set = canary.load_canary(settings.fixtures_dir) if judged else []
    judge_stability = None
    if judged and run.status == "COMPLETE":
        rubric = (versions[judged[0].id].spec or {}).get("rubric", "")
        judge_stability = canary.run_canary(adapter, rubric, canary_set, n_judge)
        if judge_stability is not None:
            judge_stability["judge_model_id"] = judge_model_id

    outputs = list(run.outputs)
    usage_in = sum(int((o.usage or {}).get("input_tokens", 0) or 0) for o in outputs)
    usage_out = sum(int((o.usage or {}).get("output_tokens", 0) or 0) for o in outputs)
    judged_calls = n_judge * (len(transcripts) + len(canary_set)) if judged else 0
    run.stats = {
        "transcripts": len(transcripts),
        "corpus": corpus,
        "adapter_errors": errors,
        "review_tasks_opened": opened,
        "advisory_items_opened": advisory,
        # approved overrides touching this corpus: applied = verdict differed and was set
        # aside by the test case; agreeing = the model now produces the corrected verdict.
        "test_cases": test_case_stats,
        "review_suppressed": "held-out corpus: results are numbers only" if corpus == "holdout" else None,
        "contracts": summary,
        "rule_set_sha256": (run.stats or {}).get("rule_set_sha256"),
        "logic_in_force": logic_in_force,
        "logic_declared_by_prompt": logic_declared,
        "latency_ms_total": sum(o.latency_ms for o in outputs),
        "latency_ms_per_transcript": round(sum(o.latency_ms for o in outputs) / max(1, len(outputs))),
        "judge_stability": judge_stability,
        "judge_model_id": judge_model_id,
        "judge_n": n_judge if judged else None,
        "cost": cost.estimate(model_id, adapter_kind, len(transcripts), usage_in, usage_out, judged_calls=judged_calls),
    }
    audit.record(session, actor=actor, event_type="run.completed", entity_type="run", entity_id=run.id,
                 payload={"gate": run.gate, "status": run.status, "contracts": summary, "review_tasks_opened": opened,
                          "advisory_items_opened": advisory})
    session.commit()
    return RunOutcome(run, deduplicated=False)
