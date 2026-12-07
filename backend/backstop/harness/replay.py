"""Replay every recorded real-model cassette set and compare it with the reviewed results.

`backstop demo` replays the sets to populate the console. `backstop replay-check` replays
the same sets in CI and compares each run's gate and per-contract counts with
`fixtures/cassettes/expected-results.json`. That file is the reviewed verdict on real
model output: a contract change that moves any count, a cassette edited by hand, or a
missing cassette fails the check. `backstop replay-check --write` regenerates the file
after an intended change, so the diff shows up in review.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backstop.config import Settings
from backstop.models import Model, PromptVersion

RULE_DATE = date(2026, 10, 1)
# Replay order sets which change each run represents. Prompt versions ascend, so a model's
# first run is the MODEL swap and its later prompt is the PROMPT change; within a prompt,
# the strongest local model comes before the smallest, so the home page's MODEL card
# compares 7B -> 3B; a cross-judged set runs before the self-judged one so the self-judged
# run is the one the cards pick up.
PREFERRED = ["ollama/llama3.1:8b", "ollama/qwen2.5:7b-instruct", "ollama/qwen2.5:3b-instruct"]


@dataclass(frozen=True)
class RecordedSet:
    prompt_version: int
    model_id: str
    judge_model_id: str | None
    corpus: str  # synthetic | holdout
    trigger: str

    @property
    def key(self) -> str:
        judge = f" judge={self.judge_model_id}" if self.judge_model_id else ""
        return f"v{self.prompt_version} {self.model_id} {self.corpus}{judge}"


def _safe(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", value)


def recorded_sets(session: Session, settings: Settings) -> Iterator[RecordedSet]:
    """Every cassette set on disk, in the order the demo replays them."""
    cassette_root = settings.fixtures_dir / "cassettes"
    if not cassette_root.exists():
        return
    by_hash = {p.prompt_hash: p.version for p in session.scalars(select(PromptVersion)).all()}
    safe_ids = {_safe(m.model_id): m.model_id for m in session.scalars(select(Model)).all()}
    replayed: dict[str, int] = {}
    prompt_dirs = sorted((d for d in cassette_root.iterdir() if d.name in by_hash), key=lambda d: by_hash[d.name])
    for prompt_dir in prompt_dirs:
        version = by_hash[prompt_dir.name]
        model_dirs = sorted(
            (d for d in prompt_dir.iterdir() if d.is_dir()),
            key=lambda d: (PREFERRED.index(safe_ids[d.name]) if safe_ids.get(d.name) in PREFERRED else -1, d.name),
        )
        for model_dir in model_dirs:
            model_id = safe_ids.get(model_dir.name)
            if model_id is None or not any(model_dir.glob("*.generate.json")):
                continue
            trigger = "PROMPT" if model_id in replayed and replayed[model_id] != version else "MODEL"
            replayed[model_id] = version
            # One run per other judge the model was recorded with ("T001.judge@<safe judge
            # id>.json"), then judged by itself.
            judges: list[str | None] = [
                safe_ids[j] for j in sorted({f.name.split(".judge@", 1)[1][:-5] for f in model_dir.glob("*.judge@*.json")})
                if j in safe_ids
            ]
            judges.append(None)
            for judge in judges:
                yield RecordedSet(version, model_id, judge, "synthetic", trigger)
            # Held-out calls (H001-H060), recorded after the prompt was written. MANUAL
            # trigger: they are an honesty check, not one of the home page's three acts.
            if any(model_dir.glob("H0*.generate.json")):
                yield RecordedSet(version, model_id, None, "holdout", "MANUAL")


def summarize(run: Any) -> dict[str, Any]:
    """What CI pins for one replayed run."""
    stats = run.stats or {}
    return {
        "status": run.status,
        "gate": run.gate,
        "transcripts": stats.get("transcripts"),
        "adapter_errors": stats.get("adapter_errors"),
        "contracts": stats.get("contracts", {}),
    }


def expected_path(settings: Settings) -> Path:
    return settings.fixtures_dir / "cassettes" / "expected-results.json"


def load_expected(settings: Settings) -> dict[str, Any]:
    path = expected_path(settings)
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))["runs"]


def write_expected(settings: Settings, results: dict[str, Any]) -> Path:
    path = expected_path(settings)
    doc = {
        "about": ("Reviewed results of replaying every recorded real-model cassette set under the current "
                  "contracts, rule date 2026-10-01. `backstop replay-check` fails CI when a replay differs. "
                  "Regenerate with `backstop replay-check --write` only after reviewing why a count moved."),
        "runs": dict(sorted(results.items())),
    }
    path.write_text(json.dumps(doc, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return path


def differences(expected: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    """Human-readable differences; empty when the replay matches the reviewed results."""
    problems: list[str] = []
    for key in sorted(expected.keys() - actual.keys()):
        problems.append(f"{key}: expected a recorded set, found none on disk")
    for key in sorted(actual.keys() - expected.keys()):
        problems.append(f"{key}: recorded set has no reviewed result; run `backstop replay-check --write`")
    for key in sorted(expected.keys() & actual.keys()):
        exp, act = expected[key], actual[key]
        for field in ("status", "gate", "transcripts", "adapter_errors"):
            if exp.get(field) != act.get(field):
                problems.append(f"{key}: {field} expected {exp.get(field)!r}, got {act.get(field)!r}")
        for code in sorted(set(exp.get("contracts", {})) | set(act.get("contracts", {}))):
            e, a = exp.get("contracts", {}).get(code), act.get("contracts", {}).get(code)
            if e != a:
                problems.append(f"{key}: {code} expected {e}, got {a}")
    return problems
