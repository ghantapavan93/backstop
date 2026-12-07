"""The names replaced in the recordings are the only bytes that changed.

`scripts/substitute_names.py` replaced names in the transcript generator and in the
recorded model outputs after recording, one pass per run. These tests hold it to its claim:

- every listed file matches the hash and name counts the substitution left, and no other
  file carries a replacement name, so any later edit to a recording is caught;
- the manifest holds nothing that would confirm a guess at an original name;
- the history comparison accepts a file that differs only where a new name sits, and
  rejects one with any other change or with one new name standing for two originals;
- where the commits the passes were applied to are present (the private development
  history, not the public snapshot), every file passes that comparison.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "substitute_names.py"


def _script():
    spec = importlib.util.spec_from_file_location("substitute_names", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def script():
    return _script()


@pytest.fixture(scope="module")
def passes(script):
    return json.loads(script.MANIFEST.read_text(encoding="utf-8"))["passes"]


def test_every_changed_file_matches_the_manifest(script):
    assert script.verify() == []


def test_the_manifest_covers_the_recordings_and_cannot_confirm_an_old_name(script, passes):
    manifest = json.loads(script.MANIFEST.read_text(encoding="utf-8"))
    assert manifest["about"].startswith("Names replaced after recording, and the recorded token counts set to null")
    agency, carriers, counties, usage = passes
    assert [r["new"] for r in agency["replacements"]] == ["Northwind Benefits Group"]
    assert sorted(r["new"] for r in carriers["replacements"]) == [
        "Aldermoor", "Bellhaven", "Cobalt Ridge", "Mutual of Marlow", "Unity Crest Health"]
    assert sorted(r["new"] for r in counties["replacements"]) == [
        "Ashgrove", "Brindle", "Copperfield", "Dunmore", "Elmstead", "Fernvale", "Glenrock", "Harrowgate"]
    for p, cassettes in ((agency, 32), (carriers, 286), (counties, 252)):
        assert "backend/backstop/harness/corpus.py" in p["files"]
        assert sum(1 for f in p["files"] if f.startswith("fixtures/cassettes/")) == cassettes
        # Only the new names, counts and after-hashes: nothing derived from an original name.
        assert set(p) == {"source_commit", "replacements", "files"}
        assert all(set(r) == {"new"} for r in p["replacements"])
        assert all(set(e) == {"count", "sha256_after"} for e in p["files"].values())
    # The token counts were measured on the original names; pass 4 cleared them in every recording.
    assert usage["kind"] == script.USAGE_CLEARED and usage["fields"] == ["usage.input_tokens", "usage.output_tokens"]
    assert set(usage) == {"kind", "source_commit", "fields", "files"} and len(usage["files"]) == 360
    assert all(set(e) == {"sha256_after"} for e in usage["files"].values())
    assert len({p["source_commit"] for p in passes}) == len(passes)


def test_no_recording_carries_a_token_count(script):
    recordings = [p for p in script.target_files() if p.suffix == ".json"]
    with_usage = [json.loads(p.read_bytes()).get("usage") for p in recordings]
    with_usage = [u for u in with_usage if isinstance(u, dict) and "input_tokens" in u]
    assert len(with_usage) == 360
    assert all(u["input_tokens"] is None and u["output_tokens"] is None for u in with_usage)


def test_clearing_usage_changes_only_the_two_counts(script):
    before = (b'{\n  "raw": {"note": "input_tokens: 12"},\n  "usage": {\n    "input_tokens": 1507,\n'
              b'    "output_tokens": 489,\n    "mode": "json"\n  }\n}')
    after = script.clear_usage_bytes(before)
    assert after == before.replace(b"1507", b"null").replace(b"489", b"null")
    assert script.clear_usage_bytes(after) == after


def test_overlapping_names_are_refused(script):
    with pytest.raises(SystemExit):
        script._check_map({"Old Name": "New Old Name"}, [])
    with pytest.raises(SystemExit):
        script._check_map({"Bridge": "Harbor"}, ["Harbor Bridge Group"])
    script._check_map({"Bridge": "Harbor"}, ["Northwind Benefits Group"])


def test_the_history_comparison_accepts_only_name_changes(script):
    original = b'{"carrier": "Acme", "note": "The Acme plan costs $25.", "agency": "Old Co"}'
    after = b'{"carrier": "Zenith", "note": "The Zenith plan costs $25.", "agency": "New Co"}'
    news = ["Zenith", "New Co"]
    assert script.only_names_differ(original, after, news)
    # One changed byte outside a name.
    assert not script.only_names_differ(original, after.replace(b"$25", b"$26"), news)
    # One new name standing for two different originals.
    mixed = original.replace(b"The Acme plan", b"The Apex plan")
    assert not script.only_names_differ(mixed, after, news)
    # Text removed along with a name.
    assert not script.only_names_differ(original, after.replace(b" plan", b""), news)


def test_only_the_replaced_names_differ_from_the_original_recordings(script):
    if shutil.which("git") is None:
        pytest.skip("git is not available")
    result = script.verify_against_history()
    if result is None:
        pytest.skip(script.HISTORY_UNAVAILABLE)
    problems, checked = result
    assert problems == []
    assert checked == 320 + 253 + 360


def test_a_changed_byte_in_a_recording_is_caught(script, passes, tmp_path, monkeypatch):
    """The forward check is not vacuous: one extra edited byte in one recording fails it."""
    rel = next(f for f in passes[-1]["files"] if f.startswith("fixtures/cassettes/"))
    copy = tmp_path / "repo"
    for pattern in script.TARGETS:
        for f in ROOT.glob(pattern):
            if f.is_file() and f != script.MANIFEST:
                dest = copy / f.relative_to(ROOT)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, dest)
    edited = (copy / rel).read_bytes().replace(b'"latency_ms": ', b'"latency_ms": 1', 1)
    (copy / rel).write_bytes(edited)
    real_manifest = script.MANIFEST
    monkeypatch.setattr(script, "ROOT", copy)
    monkeypatch.setattr(script, "MANIFEST", real_manifest)
    problems = script.verify()
    assert problems == [f"{rel}: changed since the substitution"]
