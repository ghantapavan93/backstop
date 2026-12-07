"""Replace names in the recorded model outputs and the transcript generator, byte for byte.

The synthetic call transcripts once named real organisations, and the recorded model
outputs repeat those names where the model copied them (the ``carrier`` field, coaching
notes). Re-recording would change the outputs, so instead every occurrence of each name is
replaced, as bytes, in place. Nothing else in any file changes.

The names being replaced are deliberately not in this repository, and the manifest holds
nothing that would let anyone confirm a guess at one: no hash or length of an old name and
no hash of a file as it was before. The names are read from a JSON map kept outside the
repository (``{"old name": "new name", ...}``). Each run of ``--apply`` is one *pass* in the
manifest written next to the cassettes: the commit it was applied to, the new names, and for
each changed file how many times each new name occurs and the file's SHA-256 afterwards.

The recordings also carried the token counts the model reported, measured on the original
names: a guessed name could be tested by tokenizing the prompt with it. ``--clear-usage``
sets ``usage.input_tokens`` and ``usage.output_tokens`` to null in every recording, as one
more pass of its own kind (``"kind": "usage-cleared"``). Nothing reads those counts to score
a call; the cost line of a replayed run then says the counts are not recorded.

Two checks, both in ``backend/tests/test_name_substitution.py``:

- Forward (always runs): every file matches its hash and counts in the manifest, and no
  other file carries a new name. Any edit to a recording after the substitution fails it.
- History (needs each pass's commit): the file at that commit and the file after the pass
  differ only where a new name sits, and each new name always stands in for the same
  original text. For the usage pass: the file after the pass is the file at its commit
  with the two token counts set to null, and nothing else. The public repository starts from a snapshot without those commits, so
  there it is skipped; it was run against the private development history before
  publication.

    python scripts/substitute_names.py --map /private/names.json --apply   # rewrite files
    python scripts/substitute_names.py --clear-usage                        # null the token counts
    python scripts/substitute_names.py --verify                             # check, no map needed
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "fixtures" / "cassettes" / "name-substitution.json"
# What the substitution covers: every recorded output, and the generator the transcripts come from.
TARGETS = ("fixtures/cassettes/**/*.json", "backend/backstop/harness/corpus.py")
ABOUT = ("Names replaced after recording, and the recorded token counts set to null; model outputs otherwise "
         "byte-identical. Written by scripts/substitute_names.py; checked by backend/tests/test_name_substitution.py.")
USAGE_CLEARED = "usage-cleared"
# The two counts a recording's usage block carries, as written by the cassette adapter (json.dumps).
USAGE_TOKENS = re.compile(rb'("(?:input|output)_tokens": )(-?\d+|null)')
HISTORY_UNAVAILABLE = ("skipped: the commits the passes were applied to are not in this repository "
                       "(the public repository starts from a snapshot); this check was run against "
                       "the private development history before publication")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def lf(data: bytes) -> bytes:
    """Git stores these files with LF; a Windows checkout has CRLF. Hashes use the stored form."""
    return data.replace(b"\r\n", b"\n")


def target_files() -> list[Path]:
    files: set[Path] = set()
    for pattern in TARGETS:
        files.update(p for p in ROOT.glob(pattern) if p.is_file() and p != MANIFEST)
    return sorted(files)


def _git(*args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=False)


def _alternation(names: list[str]) -> re.Pattern[bytes]:
    """One pattern for several names, longest first, so a match never stops inside a longer name."""
    ordered = sorted(names, key=lambda n: (-len(n.encode()), n))
    return re.compile(b"|".join(re.escape(n.encode()) for n in ordered))


def load_manifest() -> dict:
    if not MANIFEST.exists():
        return {"about": ABOUT, "passes": []}
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def _news(passes: list[dict]) -> list[str]:
    return [r["new"] for p in passes for r in p.get("replacements", [])]


def _check_map(mapping: dict[str, str], earlier_news: list[str]) -> None:
    if not mapping:
        sys.exit("the map is empty")
    names = [*mapping.keys(), *mapping.values()]
    if any(not n for n in names):
        sys.exit("old and new names must be non-empty")
    if len(set(mapping.values())) != len(mapping):
        sys.exit("two old names map to the same new name; the history check would be ambiguous")
    for a in names:
        for b in names:
            if a is not b and a in b:
                sys.exit(f"{a!r} occurs inside {b!r}; every old and new name must stand alone")
    for old in mapping:
        for earlier in earlier_news:
            if old in earlier or earlier in old:
                sys.exit(f"{old!r} overlaps {earlier!r}, a name from an earlier pass")


def apply(mapping: dict[str, str]) -> dict:
    manifest = load_manifest()
    _check_map(mapping, _news(manifest["passes"]))
    source_commit = _clean_head()
    pattern = _alternation(list(mapping))
    files: dict[str, dict] = {}
    for path in target_files():
        rel = path.relative_to(ROOT).as_posix()
        before = path.read_bytes()
        for new in mapping.values():
            if new.encode() in before:
                sys.exit(f"{rel} already contains {new!r}; the check would be ambiguous")
        olds = [m.group().decode() for m in pattern.finditer(before)]
        if not olds:
            continue
        after = pattern.sub(lambda m: mapping[m.group().decode()].encode(), before)
        path.write_bytes(after)
        counts = {mapping[old]: olds.count(old) for old in dict.fromkeys(olds)}
        files[rel] = {"count": dict(sorted(counts.items())), "sha256_after": sha256(lf(after))}
    manifest["passes"].append({"source_commit": source_commit,
                               "replacements": [{"new": new} for new in mapping.values()], "files": files})
    manifest["about"] = ABOUT
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def _clean_head() -> str:
    if _git("diff", "--quiet", "HEAD", "--", *(f":(glob){t}" for t in TARGETS)).returncode != 0:
        sys.exit("commit the target files first: a pass is checked against the commit it was applied to")
    return _git("rev-parse", "HEAD").stdout.decode().strip()


def clear_usage_bytes(data: bytes) -> bytes:
    """The recording with both token counts set to null; every other byte as it was."""
    return USAGE_TOKENS.sub(rb"\1null", data)


def clear_usage() -> dict:
    """Set usage.input_tokens and usage.output_tokens to null in every recording: one pass."""
    manifest = load_manifest()
    source_commit = _clean_head()
    files: dict[str, dict] = {}
    for path in target_files():
        rel = path.relative_to(ROOT).as_posix()
        if not rel.startswith("fixtures/cassettes/"):
            continue
        before = path.read_bytes()
        hits = USAGE_TOKENS.findall(before)
        if not hits:
            continue
        usage = json.loads(before).get("usage") or {}
        if len(hits) != 2 or not {"input_tokens", "output_tokens"} <= set(usage):
            sys.exit(f"{rel}: expected exactly the two usage token counts, found {len(hits)} matches")
        after = clear_usage_bytes(before)
        if after == before:
            continue
        path.write_bytes(after)
        files[rel] = {"sha256_after": sha256(lf(after))}
    manifest["passes"].append({"kind": USAGE_CLEARED, "source_commit": source_commit,
                               "fields": ["usage.input_tokens", "usage.output_tokens"], "files": files})
    manifest["about"] = ABOUT
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def verify() -> list[str]:
    """Forward check. Return a list of problems; empty means every file is as the substitution left it."""
    passes = load_manifest()["passes"]
    problems: list[str] = []
    news = _news(passes)
    for path in target_files():
        rel = path.relative_to(ROOT).as_posix()
        data = lf(path.read_bytes())
        listed = [p for p in passes if rel in p["files"]]
        if not listed:
            if any(n.encode() in data for n in news):
                problems.append(f"{rel}: contains a replacement name but is not in the manifest")
            continue
        if sha256(data) != listed[-1]["files"][rel]["sha256_after"]:
            problems.append(f"{rel}: changed since the substitution")
        for p in listed:
            for n, count in p["files"][rel].get("count", {}).items():
                if data.count(n.encode()) != count:
                    problems.append(f"{rel}: expected {count} x {n!r}")
    return problems


def only_names_differ(original: bytes, after: bytes, news: list[str]) -> bool:
    """True if ``after`` is ``original`` with some text replaced by the new names and nothing else.

    Every byte outside a new name must be unchanged, and each new name must stand in for the
    same original text every time it occurs.
    """
    parts: list[bytes] = []
    groups: dict[bytes, str] = {}
    pos = 0
    for match in _alternation(news).finditer(after):
        parts.append(re.escape(after[pos:match.start()]))
        name = match.group()
        if name in groups:
            parts.append(b"(?P=" + groups[name].encode() + b")")
        else:
            groups[name] = f"n{len(groups)}"
            parts.append(b"(?P<" + groups[name].encode() + b">.+?)")
        pos = match.end()
    parts.append(re.escape(after[pos:]))
    return re.fullmatch(b"".join(parts), original, re.DOTALL) is not None


def verify_against_history() -> tuple[list[str], int] | None:
    """History check: (problems, files checked). None when a pass's commit is not in this repository."""
    passes = load_manifest()["passes"]
    for p in passes:
        if _git("cat-file", "-e", f"{p['source_commit']}^{{commit}}").returncode != 0:
            return None
    problems: list[str] = []
    checked = 0
    for i, p in enumerate(passes):
        commit = p["source_commit"]
        news = [r["new"] for r in p.get("replacements", [])]
        for rel, entry in p["files"].items():
            original = _git("show", f"{commit}:{rel}").stdout
            # The state right after this pass: the next pass's commit if one changed the file, else now.
            later = next((q for q in passes[i + 1:] if rel in q["files"]), None)
            after = (_git("show", f"{later['source_commit']}:{rel}").stdout if later
                     else lf((ROOT / rel).read_bytes()))
            checked += 1
            if sha256(after) != entry["sha256_after"]:
                problems.append(f"{rel}: changed after the pass applied at {commit[:7]}")
            elif p.get("kind") == USAGE_CLEARED:
                if clear_usage_bytes(lf(original)) != after:
                    problems.append(f"{rel}: differs from {commit[:7]} by more than the cleared token counts")
            elif any(n.encode() in original for n in news):
                problems.append(f"{rel}: already held a new name at {commit[:7]}")
            elif not only_names_differ(original, after, news):
                problems.append(f"{rel}: differs from {commit[:7]} by more than the replaced names")
    return problems, checked


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--map", type=Path, help="JSON map of old name to new name, kept outside the repository")
    ap.add_argument("--apply", action="store_true", help="rewrite the files and add a pass to the manifest")
    ap.add_argument("--clear-usage", action="store_true",
                    help="set the recorded token counts to null and add a pass to the manifest")
    ap.add_argument("--verify", action="store_true", help="check the files against the manifest and history")
    args = ap.parse_args()
    if args.clear_usage:
        manifest = clear_usage()
        print(f"pass {len(manifest['passes'])}: cleared token counts in {len(manifest['passes'][-1]['files'])} files")
    if args.apply:
        if not args.map:
            sys.exit("--apply needs --map")
        manifest = apply(json.loads(args.map.read_text(encoding="utf-8")))
        print(f"pass {len(manifest['passes'])}: replaced names in {len(manifest['passes'][-1]['files'])} files; "
              f"manifest {MANIFEST.relative_to(ROOT)}")
    if args.verify or not (args.apply or args.clear_usage):
        problems = verify()
        print(f"forward check: {len(problems)} problem(s)")
        history = verify_against_history()
        if history is None:
            print(f"history check: {HISTORY_UNAVAILABLE}")
        else:
            problems += history[0]
            print(f"history check: {history[1]} file checks, {len(history[0])} problem(s)")
        for p in problems:
            print(p)
        sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
