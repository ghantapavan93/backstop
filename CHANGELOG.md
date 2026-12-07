# Changelog

## Unreleased

### Red-team hardening (December 2026)

Every change below, its test and its before/after numbers are in
[`docs/RED-TEAM.md`](docs/RED-TEAM.md).

- C-SPAN-01 checks that a span is evidence for its claim, not just a substring;
  C-FACT-01 checks every figure in every prose field, and its role.
- CI gates on the recorded real-model cassettes (`backstop replay-check`) as well
  as the simulator plumbing check.
- An approved override covers one failure on one model, not the call.
- The audit log detects deleted newest rows (head anchor outside the database)
  and samples failed logins, so junk usernames cannot grow it.
- Parallel writes on SQLite wait for the lock or get a 503, never a 500.
- A damaged cassette is one call's error, not a crashed run.
- `BACKSTOP_DEMO_TODAY` pins the demo's date.
- Docs: per-check p-values, the combined figure labelled as combined, an
  accurate account of the git history, and the agency named only in the
  README's disclaimer. The integration document was renamed.

### Before publication (December 2026)

- The insurance carriers in the transcripts and recordings are fictional too
  (a second pass of the byte-level name substitution); so are the carriers and
  the hospital in the frontend's mock data. Every published number unchanged.
- Rules built on the CY2027 final rule cite 42 CFR and the Federal Register
  directly; the stored copy of a law-firm summary is gone. The two LII excerpts
  carry an attribution header.
- Links point to the public repository, `ghantapavan93/backstop`.
- This repository starts from a single snapshot commit. The development history
  (September to December 2026) is kept privately, because earlier commits
  contained third-party material that has since been removed. The name
  substitution's manifest no longer holds anything that confirms an original
  name; its check against the original text ran on the private history before
  publication (320 file checks, no difference other than the names).
- The demo video was re-recorded on the published code.

### Fourth review (December 2026)

- An approved override is bound to the prompt and the adapter as well as the
  contract, the call, the model and the failure: an override decided on one
  prompt no longer mutes another prompt's identical failure.
- The status rail's chain badge runs the full chain check, the same one
  `GET /api/audit/verify` runs, instead of re-hashing only new rows, so it
  cannot say verified while the audit log is broken.
- The README says near the top that the code is published for reference under
  all rights reserved; the threat model notes that `/openapi.json` is public.

### Third review (December 2026)

- The run key includes a hash of the rules in force on the run's rule date (and
  the versions the prompt declares), so a changed rule is scored afresh instead
  of being served from the cache.
- The run export, the review-task evidence bundle and the test-case list
  withhold a held-out call's evidence from roles that may not read held-out
  calls, like the other routes already did. A test classifies every route.
- The county names in the transcripts and recordings are fictional (a third
  pass of the byte-level substitution), and the recorded token counts, measured
  on the original names, were set to null (a fourth pass). Every published
  number unchanged except the token totals, which are withdrawn.
- The synthetic web pages and the matcher-suite sentences taken from agency
  pages were rewritten from scratch; every matcher result is unchanged. Named
  vendor systems are gone from the ingest format and the inventory.

### Second review (December 2026)

- The agency is fictional (Northwind Benefits Group, `.example` domains). The
  transcripts and recordings were changed by a byte-level name substitution,
  checked by `test_name_substitution.py`; the six web-page excerpts were
  replaced by synthetic pages with the same matcher results, and documents
  tied to a real business were removed.
- Only an admin can open a held-out call; everyone sees its results.
- The PII redactor reads numbers said digit by digit.
- The frontend tests that render the whole app are deterministic.
- The demo, README and docs say what the held-out evidence supports, and that
  the gate is RED for every recorded real-model run. The demo was re-recorded.

### Added

- `docs/START-HERE.md`: a ten-minute path through the five files that carry the
  design, each link to the exact lines.
- A forty-second walkthrough GIF at the top of the README, recorded against the
  local stack.

### Fixed

- The readiness countdowns said "1 days"; one day is now singular.
- The console footer still carried an out-of-date description of the prototype.
- A full audit of the docs against the code: golden-case counts (122), the PII
  contract, Alembic ownership of the Postgres schema, the read-only impact
  endpoint, cassette behaviour on a miss, the design tokens, and wording that
  read wrong after October 1. The README screenshots were retaken.

## 0.2.0 — 2026-09-30

A line-by-line review of the whole repository, and the fixes it led to. Each
defect is described in [`docs/honesty.md`](docs/honesty.md#corrections).

### Added

- `tcpa-ai-generated-voice`: FCC 24-17 (in force since 2024-02-08) puts AI-generated
  and cloned voices under the TCPA's artificial-voice rules; v2 is the FCC 24-84
  AI-call disclosure proposal, undated. Two matchers, one of them for artifacts
  that claim an AI voice counts as a live agent, and nine golden cases.
- Two planning notes, on integration and on the October 1 rollout; both are left
  out of this snapshot.

### Fixed

- Confirmed edges and verified source changes were counted as open work and
  never closed; task terminality now depends on the task kind.
- PII redaction leaked the second of two overlapping hits; overlapping spans
  now merge. `C-PII-01` uses the same detector registry as the redactor.
- Historical comparisons read a contract's current severity; each contract
  version now snapshots the severity it was scored under.
- "Today" was the server's local date; rule dates now use one compliance clock
  (America/New_York).
- A crash while scoring left a zombie `RUNNING` run; it is now marked `FAILED`.
- A comparison could call a difference significant after Holm correction had
  removed it, or on a handful of changed calls.
- Reloading rules silently dropped edits to annotations such as `disputed`
  and `sources`; they are now refreshed and audited.

### Changed

- `GET /rules/{code}/impact` is read-only; `POST /rules/{code}/impact/evaluate`
  opens the review tasks.
- Alembic owns the Postgres schema; the container migrates before it serves.
- `/status` verifies the audit chain incrementally instead of in full on
  every poll.
- Comparison statistics and contract metrics moved from the API routers into
  `core/compare.py` and `core/metrics.py`.
- Terraform: HTTPS-only load balancer behind an IP allow-list, encrypted RDS
  with deletion protection, secrets in Secrets Manager, the UI container, a
  DST-aware nightly schedule and an alert when the nightly gate fails. CI now
  runs `terraform fmt` and `validate`.
- The nginx upstream is configurable, so one UI image runs under Compose and
  in the ECS task.
- Console: permissions come only from the server (`/me`); the duplicate
  hard-coded role check is gone, and the governance matrix is the server's.
  Mutations share one invalidation helper, so the audit log, status rail and
  readiness refresh after every write. Routes load lazily (main bundle 730 kB
  → 390 kB). Drawers trap and restore focus. Types match `schemas.py`; fields
  the API always sends are required, not optional.
- Tooling: Prettier and `knip` (dead code) in CI; a `make check` target.

### Fixed in the console

- The data table passed a new empty array on every render while loading,
  which re-rendered without end and froze the page.
- A review task with no recorded rule version showed an invented "bound"
  version; it now says unknown.

## 0.1.0 — 2026-09-25

First public version. The build ran 2026-09-21 to 2026-09-25; before publishing, its
history was reorganised into one commit per logical change (the decision log in
[`docs/decisions.md`](docs/decisions.md) keeps the dates). That history is now private;
see [`docs/background.md`](docs/background.md).

### Added

- Rule corpus: thirteen Medicare, TCPA and state rules as versioned, effective-dated
  YAML, including vacated and proposed versions that are never enforced.
- Scanner: deterministic matchers that bind artifacts to rule versions, with staleness
  direction, negation handling and a golden suite of 113 cases.
- Harness: one AI workflow under test, eight contracts, simulated, recorded and live
  model adapters, and a release gate for CI.
- Measured runs on Qwen2.5 7B, Qwen2.5 3B and Llama 3.1 8B, recorded for offline replay,
  plus a held-out corpus that tests prompt changes for overfitting.
- Comparisons with exact paired statistics, attribution to a single change, and the
  held-out result shown ahead of the development result.
- Review workflow: tasks, overrides with a second approver, test cases scoped to the
  rule they were decided under.
- Governance: server-enforced roles, an admin access review, rule-corpus adoption, and
  audit checkpoints on top of a hash-chained, append-only log.
- Evidence bundles per run, task or rule, with explicit truncation.
- Console: change triggers, readiness, blast radius, runs and compare, review, models,
  evals, audit, governance, and a sandbox for pasted text.
- Docker Compose stack, Terraform for the production shape, and a read-only preflight.

### Fixed

- Live Anthropic calls failed before sending with the anthropic 1.x SDK, which dropped the
  `temperature` argument. Temperature is now sent only to models that accept it; newer
  models run at their default, and the run records which applied.

### Tooling

- Backend dependencies pinned in `backend/requirements.lock` and used by CI and Docker.
- The backend is type-checked with mypy in CI; a test checks the Alembic migrations
  produce the same schema as the models.

### Known limitations

Listed in [`docs/honesty.md`](docs/honesty.md), including the items the pre-review
audit found and deliberately left for the next version.
