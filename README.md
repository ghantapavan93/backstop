# Backstop

When a business rule, a prompt or a model changes, an AI workflow can keep returning
well-formed output that is now wrong; Backstop tests each change against behavioural
contracts and held-out calls before it ships, and shows the evidence for every verdict.

[![CI](https://github.com/ghantapavan93/backstop/actions/workflows/ci.yml/badge.svg)](https://github.com/ghantapavan93/backstop/actions/workflows/ci.yml)

[![Demo video: a prompt fix that passes on development calls, fails on held-out calls, and is stopped by the gate](docs/media/demo-thumbnail.png)](https://pavankalyan-eta.vercel.app/demos/backstop-demo.mp4)

Demo video (88 s): [play it in the browser](https://pavankalyan-eta.vercel.app/demos/backstop-demo.mp4), or [download the MP4](https://github.com/ghantapavan93/backstop/releases/download/demo-v1/demo.mp4) from the release.

All rights reserved: the code is published for reference, not under an open-source licence
([LICENSE](LICENSE)).

A one-line prompt change looks like a fix on the 60 calls it was written against and is
significantly worse on 60 held-out calls; the release gate blocks both prompts. The model
outputs in the video are recorded (Qwen2.5 7B, September 2026) and replayed offline; there
is no live inference in it. [docs/DEMO.md](docs/DEMO.md) maps each scene to the code, the
endpoint and the test behind it.

## Approach

- **Rules as code.** Fourteen Medicare, TCPA and state rules as versioned,
  effective-dated YAML with citations. History is appended, never edited.
- **Contracts decide release.** Eight deterministic contracts check every model output
  (schema, verbatim evidence, invented figures, PII, rule judgments against ground
  truth). They alone decide the release gate; a model judge is advisory.
- **One change at a time.** A comparison says whether exactly one input changed, tests
  the difference with exact paired statistics (McNemar, Holm across contracts, Wilson
  intervals) and repeats it on held-out calls that were not used while writing the
  prompts. Only an admin can open a held-out call; everyone sees its results.
- **Reproducible runs.** Real model outputs are recorded once and replayed offline. A
  run is keyed by prompt, model, adapter, calls, rule date, the rule versions in force
  on it, contracts and the source of the check code, so a changed rule or check is never
  served from cache.
- **A person on every decision.** Each blocking failure becomes a review task with an
  owner. An override mutes the gate only after a second person approves it, and it is kept
  as a regression case bound to that exact failure, model, prompt and adapter, so a
  different failure later still blocks (`backend/backstop/core/review_actions.py`, `backend/tests/test_override_scope.py`).
  Roles are enforced by the server, and the audit log is hash-chained.

## Quickstart

No Docker, SQLite, offline after install. About 8 minutes from a fresh clone, nearly all
of it `pip install` and `npm ci`.

```bash
git clone https://github.com/ghantapavan93/backstop.git && cd backstop
python -m venv backend/.venv
backend/.venv/bin/pip install -c backend/requirements.lock -e "./backend[dev]"   # Windows: backend\.venv\Scripts\pip
backend/.venv/bin/python -m backstop.cli demo                          # seed, then replay the eleven demo runs
backend/.venv/bin/python -m backstop.cli serve --demo-today 2026-09-30 # API on :8000, clock pinned to the story's date
cd frontend && npm ci && npm run dev                                   # second terminal: console on :5173
```

Open http://localhost:5173 and sign in as `analyst`, `engineer` or `admin` (the password
is the username; local use only). Other ports, Docker and the CI checks are under
[Running it](#running-it).

## Results

Prompt v3 rewrote one line of prompt v2 to fix the 7B model's disclaimer judgments.
Every number below is computed by the product from recorded outputs and pinned by
`backend/tests/test_run_statistics_api.py`.

| Wrong disclaimer judgments, Qwen2.5 7B | v2 | v3 | Exact test |
|---|---|---|---|
| 60 development calls (read while writing v3) | 20 | **5** | McNemar p = 7.3 × 10⁻⁴, Holm 0.006 |
| 60 held-out calls (not used while writing v3) | 5 | **24** (22 wrong, 2 no usable output) | McNemar p = 3.8 × 10⁻⁶, Holm 3.1 × 10⁻⁵ |

- **The gate is RED for every real model.** All seven recorded real-model runs (three
  models, both prompts, development and held-out calls) fail a release-blocking
  contract. No real model here earns release; the demo shows the gate catching a
  regression, not a model passing.
- **What the evidence supports:** on held-out calls v3 is significantly worse on this
  check, and v2's own error rate also differs between the sets (20 of 60 against 5 of
  60, Fisher p = 0.0013). The adapter requests temperature 0 (the recordings do not
  store the setting), so this is unlikely to be sampling noise: the model handles the
  two sets differently (same generator, different seed), which explains the reversal as
  much as overfitting does. Sixty calls a side cannot rank these prompts. The gate
  blocks both.
- On the release-blocking contracts combined, the held-out calls show no significant
  difference (p = 0.13): the stricter evidence contracts fail both prompts often.
- 524 backend tests (CI runs them on SQLite and PostgreSQL; one, the check against the
  private history, skips in this snapshot) and 258 frontend
  tests pass; ruff, mypy, tsc, ESLint, Prettier and knip are clean. `replay-check`
  reproduces all seven recorded real-model sets exactly
  ([`expected-results.json`](fixtures/cassettes/expected-results.json)).

## Links

| If you want | Read |
|---|---|
| A ten-minute path through the five files that matter | [docs/START-HERE.md](docs/START-HERE.md) |
| What the demo shows, and where each part lives | [docs/DEMO.md](docs/DEMO.md) |
| How the system fits together | [docs/architecture.md](docs/architecture.md), [docs/adr/](docs/adr/) |
| How it is evaluated | [docs/reviewer-faq.md](docs/reviewer-faq.md), [docs/eval-report.md](docs/eval-report.md) |
| How three local models compare (failures per contract, seconds per call) and how to run real models for $0 | [docs/free-tier-models.md](docs/free-tier-models.md) |
| Limitations, and what is real | [docs/honesty.md](docs/honesty.md), [docs/RED-TEAM.md](docs/RED-TEAM.md) |
| Why it exists, and how the history was made | [docs/background.md](docs/background.md) |
| The decisions, and why | [docs/decisions.md](docs/decisions.md) |
| The API | [docs/api-contract.md](docs/api-contract.md) |
| Security and the threat model | [SECURITY.md](SECURITY.md), [docs/threat-model.md](docs/threat-model.md) |
| Operations | [docs/operations.md](docs/operations.md) |

## Running it

To use other ports, pass `serve --port N` and start the console with
`BACKSTOP_API_PORT=N` so its proxy follows. API docs are at `/docs` on the API port. The
quickstart was verified from a fresh clone on Windows 11 with Python 3.13 and Node 22;
CI uses Python 3.12.

`docker compose up --build` (PostgreSQL, API, nginx) is the intended full stack, and CI
builds its images. It was not run for this release: Docker was unresponsive on the
build machine.

Checks, the same ones CI runs:

```bash
backend/.venv/bin/python -m pytest backend/tests -q
backend/.venv/bin/python -m ruff check backend/backstop backend/tests
backend/.venv/bin/python -m mypy --config-file backend/pyproject.toml backend/backstop
backend/.venv/bin/python -m backstop.cli replay-check     # recorded real-model runs still score as reviewed
cd frontend && npm run format:check && npm run lint && npm run knip && npm test && npm run build
```

## A look inside

![Change triggers: a rule change, a prompt change and a model change, each with its gate and what it broke](docs/images/home.png)

The home page puts the three kinds of change side by side, each with what it broke,
its gate and the run behind it. RED is expected: each card is a change that broke
something.

| Blast radius of a rule change | A comparison that checks itself |
|---|---|
| ![Rule blast radius](docs/images/rule-blast-radius.png) | ![Compare with attribution and held-out check](docs/images/compare.png) |
| On 1 October the 48-hour Scope of Appointment wait ends. Every artifact that still enforces it is listed, with the sentence, the direction and the owner. | Only the prompt changed, so the difference is attributable to it. The held-out calls disagree with it, so the page says that first. |

![Governance: who may do what](docs/images/governance.png)

Roles are enforced by the server: analysts decide, engineers operate, admins govern.
The permission table on this page is the one a test checks against every guarded
endpoint.

## How it works

```mermaid
flowchart LR
    subgraph Sources["Source of truth (git)"]
        R["rules/*.yaml<br/>versioned, effective-dated"]
        C["contracts/contracts.yaml"]
        F["fixtures/<br/>artifacts, synthetic pages, recordings"]
    end

    subgraph Engine["Backend (FastAPI)"]
        L["Rules loader<br/>append-only"]
        S["Scanner<br/>fetch · hash · match"]
        ST["Staleness engine<br/>pure, deterministic"]
        H["Harness<br/>workflow · adapters · contracts"]
        RV["Review<br/>state machine · test cases"]
        A[("Audit log<br/>hash chain")]
    end

    UI["React console<br/>behind nginx"]

    R --> L --> ST
    F --> S --> ST
    C --> H
    L --> H
    ST --> RV
    H --> RV
    RV --> A
    H --> A
    Engine <--> UI
```

One engine handles all three triggers:

| Trigger | What changes | What stays fixed |
|---|---|---|
| Rule | the rule date crosses an effective date | prompt, model, calls |
| Prompt | the prompt version | rule date, model, calls |
| Model | the model, or how it is called | prompt, rule date, calls |

The boundary for AI is explicit:

| Decision | Made by |
|---|---|
| Which rule version is in force, staleness, task state, deduplication | Deterministic code |
| Whether an artifact encodes a rule | Matchers; a model may *propose* with an exact span, and a person confirms |
| The workflow's extraction and summary | The model under test |
| Whether that output is acceptable | Deterministic contracts against ground truth and the rule in force |
| Coaching-note quality | A model judge: advisory only, five samples, variance shown |
| Editing any rule, artifact or record | Never automated |

The reasoning behind each choice is in the [architecture decision records](docs/adr/)
and the [architecture overview](docs/architecture.md).

## Stack

| Layer | Technology |
|---|---|
| Console | React 18, TypeScript, Vite, Tailwind, TanStack Query |
| API | Python 3.12, FastAPI, SQLAlchemy, Pydantic, Alembic |
| Database | PostgreSQL (SQLite for tests and local runs) |
| Gateway | nginx with strict security headers |
| Models | Ollama locally; any OpenAI-compatible provider; recorded runs for replay |
| Deployment | Docker Compose; Terraform sketch for ECS and RDS |
| Demo access | Cloudflare Tunnel in front of the gateway only |
| CI | GitHub Actions: lint, types, tests on SQLite and PostgreSQL, a plumbing gate (simulator) and a real-model gate (recorded cassettes), Prettier, knip, Compose build, Terraform validate |

## What is real, and what is not

| | |
|---|---|
| Rules and citations | Real. Every version cites its primary source; when and against what each was checked is in [`rules/README.md`](rules/README.md) |
| Model outputs in the measured results | Real, recorded from local models |
| Call transcripts, web pages and internal artifacts | Synthetic, and labelled as such everywhere. The agency, Northwind Benefits Group, is fictional, and its pages use `.example` domains |
| Rule-flip and model-swap acts | Simulated by construction, and labelled on screen |
| Live connections to call-scoring, CRM, email or dialer systems | Not built |

Backstop is not affiliated with any insurance agency. Known limitations and corrections
are on the [honesty page](docs/honesty.md).

## Repository layout

```
.
├── rules/              Rule corpus: one YAML file per rule, versioned and effective-dated
├── contracts/          The behavioural contracts every workflow output must satisfy
├── fixtures/           Artifact inventory, synthetic pages, golden sets, recorded model output
├── backend/
│   ├── backstop/
│   │   ├── api/        HTTP routers, one per resource
│   │   ├── core/       Domain logic: rules, staleness, review, audit, evidence, statistics
│   │   ├── harness/    The workflow under test, model adapters, contracts, runner
│   │   └── scanner/    Crawler, matchers, source watcher
│   ├── alembic/        Database migrations
│   └── tests/
├── frontend/
│   └── src/
│       ├── api/        Typed client and data hooks
│       ├── components/ Grouped by feature: layout, ui, charts, runs, rules, evidence, …
│       ├── pages/      One component per route
│       ├── lib/        Pure view logic
│       └── test/
├── infra/terraform/    The production shape as code (ECS, RDS, nightly gate + alert), validated in CI, not applied
├── scripts/            Demo bring-up, tunnel, keep-alive and preflight
└── docs/               Decisions, ADRs, honesty ledger, API contract, operations
```

Each top-level folder has its own README.

## How I built it

AI tools accelerated the research and much of the implementation. I owned the problem
selection, the architecture boundaries, the scope, the evaluation design, the
trade-offs, and the decision to keep negative results such as the held-out regression.
What the AI got wrong and how it was caught is in
[docs/ai-build-ledger.md](docs/ai-build-ledger.md); the decisions are in
[docs/decisions.md](docs/decisions.md).

## What I would do next

A pre-review audit found a few things I chose to disclose rather than change late,
because each one moves recorded numbers: fingerprint generation settings into a run's
identity, scope rules by product, channel and jurisdiction, widen the PII contract to
every output field, add a dry run to ingest, and move long model runs to a worker. The
list and the reasons are on the
[honesty page](docs/honesty.md#found-in-the-pre-review-audit-2026-09-25-deliberately-not-changed-yet).

## License

Copyright © 2026 Pavan Kalyan. All rights reserved; published for reference. See
[LICENSE](LICENSE).
