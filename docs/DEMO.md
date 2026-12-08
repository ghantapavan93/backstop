# The demo, scene by scene

The demo video (88 s, 1920×1080, H.264) shows one question answered by the running
product: *what happens when a prompt change that looks like a fix is actually a
regression?* It is hosted as a GitHub Release asset:
https://github.com/ghantapavan93/backstop/releases/download/demo-v1/demo.mp4

**What is live, recorded and simulated.** The console, the API, the SQLite database,
the contracts, the statistics and the gate run live in the video. The model outputs do
not: they are Qwen2.5 7B outputs recorded through Ollama on 2026-09-22 and 2026-09-23
and replayed offline from `fixtures/cassettes/`. The video says so once, in a small
label. The call transcripts and the agency in them are synthetic. Captions, the pointer and the outlines are
an overlay drawn by the recording script; every navigation is a real click, and nothing
in the video writes to the database.

**Recorded on** 2026-12-06 against a fresh SQLite database built by `backstop demo`,
with the compliance clock pinned to 2026-09-30, signed in as the `engineer` demo
account. The recording commit, `21ffbab`, is in the private development history. Its
code trees were:

| Directory | Tree at recording |
|---|---|
| `backend` | `9e42ae777bb8` |
| `frontend` | `9f28f5424fd2` |
| `rules` | `145068b517d6` |
| `contracts` | `ca7ce833283e` |
| `fixtures` | `073874e24602` |
| `scripts` | `3941a36a6aea` |

`rules`, `contracts`, `fixtures` and `scripts` are identical in this repository (check
with `git rev-parse HEAD:<dir>`). The published tree differs from the recorded one only
in these files, from two fixes made after the recording (an override is bound to the
prompt and adapter as well; the status badge runs the full audit-chain check) and one
test fix (the default-date test pins the clock instead of reading the host's date):

- `backend/backstop/api/audit.py`, `api/ops.py`, `api/review.py`, `core/audit.py`,
  `core/review_actions.py`, `harness/contracts.py`, `harness/runner.py`
- `backend/tests/test_audit_tail.py`, `test_override_scope.py`, `test_sandbox.py`,
  `test_run_statistics_api.py`, and `test_audit_incremental.py` replaced by
  `test_status_chain.py`
- `frontend/src/api/types.ts`, `components/layout/StatusRail.tsx`, `mocks/server.ts`,
  `test/statusEvidenceProvenance.test.tsx`
- docs, the README and images

Neither fix changes a screen in the video: the demo's runs, results and review tasks
are identical (`backstop demo` output compared run by run), and the badge shows
"verified" on the untampered demo database either way. Line numbers below are for the
recording commit; in `harness/runner.py`, those after line 481 are 29 lines lower in
this repository (`_route_review` at 688, the held-out suppression at 904 and 950).

## Scenes


| # | Time | What the viewer sees | Where it comes from |
|---|---|---|---|
| 1 | 0:00 | Home page. The prompt-change card: v2 → v3, gate RED, "development calls only". The label: recorded model output, replayed offline. | `frontend/src/pages/Home.tsx`; `GET /api/meta`, `GET /api/runs` |
| 2 | 0:07 | Compare page for the development runs. The caption notes that the page leads with the held-out check. C-TPMO-01 (disclaimer judgment) goes 20 → 5 wrong of 60, BETTER, p = 0.00073, Holm 0.006. | `backend/backstop/core/compare.py:127` `compare_statistics`; `core/stats.py:97` `mcnemar_exact`, `:145` `holm`, `:47` `wilson_ci`; `GET /api/runs/compare?a=&b=` (`api/runs.py:240`) |
| 3 | 0:17 | The held-out banner, "The held-out calls disagree with this result": development 20 → 5 BETTER beside held-out 5 → 24 WORSE, p = 3.8e-06, Holm 3.1e-05. A second caption: v2's own error rate also differs between the sets, so one generation per call cannot rank the prompts. | `core/compare.py:82` `held_out_check`; `frontend/src/components/runs/SignificancePanel.tsx:327` `DevVersusHeldOut`, `:377` `HeldOutBanner` |
| 4 | 0:33 | Held-out comparison. Only the prompt changed; 19 held-out calls that v2 judged correctly now fail under v3 (change map row C-TPMO-01). Outcomes only, no call text. Click on call H037. | `frontend/src/pages/RunCompare.tsx`; `components/charts/ChangeMatrix.tsx:22` |
| 5 | 0:42 | H037 is refused: HTTP 403, "Held-out calls are restricted to admins". The engineer account cannot open a held-out call; everyone sees the aggregate results. | `backend/backstop/core/permissions.py:39` `HELD_OUT_READER_ROLES`, `:46` `is_held_out`; `api/runs.py:47` `_guard_held_out`, `:338` `run_transcript`; `frontend/src/pages/RunTranscript.tsx:135` |
| 6 | 0:49 | Held-out v3 run: gate RED, and v2 is RED as well. Review tasks opened: none, by design. | `harness/runner.py:463` `gate_for`, `:875` held-out review suppression, `:921` `review_suppressed`; `frontend/src/pages/RunDetail.tsx:410`, `lib/runStats.ts:182`; `GET /api/runs/{id}` (`api/runs.py:312`) |
| 7 | 1:00 | Runs list, then the development v3 run (`3a7a8a5d` in this recording; run ids are random): RED, 16 actionable review tasks. | `frontend/src/pages/Runs.tsx`; `GET /api/runs` (`api/runs.py:233`) |
| 8 | 1:05 | Review queue filtered to that run: four groups; C-TPMO-01 has 5 open calls with an owner. Overriding one needs a second person's approval. | `harness/runner.py:659` `_route_review`, `:481` `overridden`; `frontend/src/pages/Review.tsx`; `GET /api/review` (`api/review.py:38`), `POST /api/review/{id}/transition` (`:88`), `POST /api/test-cases/{id}/approve` (`:135`) |
| 9 | 1:16 | The review task for development call T006. The model read the disclaimer at 25 s, wrote "25s < 117s -> non-compliant", and judged the call non-compliant; the deterministic check says compliant (benefits start at 136 s), so the verdict contradicts the model's own evidence. Last caption: development calls, fewer errors; held-out calls, more; neither prompt ships. | `backend/backstop/harness/contracts.py:340` `disclaimer_judgment`; `harness/workflow.py:194` `truth_disclaimer_compliant`; `frontend/src/components/review/TaskDrawer.tsx:574`, `components/evidence/EvidenceBlock.tsx:110` |

## Tests that pin what the video shows

| Behaviour | Test |
|---|---|
| 20 → 5 on development, 5 → 24 held out, every p-value and Holm value, the held-out table rows | `backend/tests/test_run_statistics_api.py` (`test_dev_compare_finds_a_significant_improvement`, `test_held_out_compare_finds_a_significant_regression`) |
| The held-out result replays from the committed cassettes | `backend/tests/test_cassette_replay.py::test_held_out_replay_reverses_the_prompt_fix` |
| Only an admin can open a held-out call; results keep outcomes and withhold evidence | `backend/tests/test_run_statistics_api.py` (`test_only_an_admin_may_open_a_held_out_call`, `test_held_out_results_keep_their_outcomes_but_not_their_evidence`) |
| The transcript page shows the refusal without a retry | `frontend/src/test/heldOut.test.tsx` ("a held-out call") |
| Held-out runs open no review tasks | `backend/tests/test_evidence_and_attribution.py::test_held_out_runs_open_nothing_for_reviewers` |
| An override needs a different approver | `backend/tests/test_api.py::test_override_creates_a_test_case_that_needs_a_different_approver` |
| A changed check is re-scored, not served from cache | `backend/tests/test_run_key_code.py` |
| The banner comes first; the side-by-side counts and footnote render | `frontend/src/test/runCompareAndRulePage.test.tsx` |
| The run page says why a held-out run opened no tasks | `frontend/src/test/heldOut.test.tsx` |
| Every recorded real-model set still scores as reviewed | `backstop replay-check` (CI), against `fixtures/cassettes/expected-results.json` |

## Eval cases and data

- **Development calls:** T001–T060, generated by `backend/backstop/harness/corpus.py`.
  Prompt v3 was written after reading the 7B's v2 failures on these.
- **Held-out calls:** H001–H060, same generator with `HOLDOUT_SEED = 2027`, not used
  while writing v3. Only an admin can open one.
- **Prompts:** `backend/backstop/harness/workflow.py:127` (`PROMPTS`); v2 hashes to
  `e0cc00b5c6409648`, v3 to `fb2fbdb0b39e7e7e`.
- **Recordings:** `fixtures/cassettes/{prompt hash}/ollama_qwen2.5_7b-instruct/{call}.generate.json`.
- **Contract:** `contracts/contracts.yaml` (C-TPMO-01, BLOCK severity).

## Database behaviour

`backstop demo` seeds rules, artifacts, calls and contracts, then executes eleven runs
through the cassette adapter. Each run writes one `runs` row and one `run_results` row
per call and contract (480 for 60 calls and 8 contracts). Development runs write
`review_tasks` for blocking failures; held-out runs write none. Runs, review decisions
and approvals are recorded in the hash-chained `audit_events`. The video only reads.

## Decision shown

The development result alone would ship v3. On the held-out calls v3 is significantly
worse on the same contract, and v2's own error rate differs between the two sets, so
one generation per call cannot rank the prompts. The gate is RED for v3 and for v2, as
it is for every recorded real-model run, so neither prompt ships. The blocking failures
on development calls wait in the review queue with an owner.

## Limitations visible in the video

- One generation per call: a repeat could move a few calls. The page says so.
- v2's error rate differs between the two call sets (20 of 60 development calls
  against 5 of 60 held out, Fisher p = 0.0013). The adapter requests temperature 0 (the
  recordings do not store the setting), so the model most likely handles the two sets
  differently rather than sampling noisily; that explains the
  reversal as much as overfitting does. The evidence does not rank the prompts.
- The agency and the carriers named in the transcripts are fictional. Their names were put
  into the recorded outputs after recording; `docs/RED-TEAM.md` describes the substitution.
- Review timestamps use the real clock (December 2026) while the compliance clock is
  pinned to 2026-09-30; the banner labels the pinned clock.
- Numeric accuracy of extracted times is not a contract (`docs/RED-TEAM.md`, "Not fixed").

## Re-recording

From a clean checkout of the recording commit, with the backend installed as in the
README quickstart. Run the API from an empty directory, so a local `.env` is not loaded
and the demo accounts are in effect.

```bash
# terminal 1: fresh database, API on 8101
mkdir -p /tmp/backstop-demo && cd /tmp/backstop-demo
export BACKSTOP_DATABASE_URL="sqlite:///$PWD/backstop-demo.db"
<repo>/backend/.venv/bin/python -m backstop.cli demo
<repo>/backend/.venv/bin/python -m backstop.cli serve --port 8101 --demo-today 2026-09-30

# terminal 2: console on 5101, proxying to 8101
cd <repo>/frontend && BACKSTOP_API_PORT=8101 npx vite --port 5101 --strictPort

# terminal 3: record (Python with playwright installed; --chromium is optional)
cd <repo>
python scripts/record_demo.py --base-url http://localhost:5101 --out demo-out
```

The script prints the WebM path and writes `demo-out/scenes.json` with each scene's start
time. Trim the start to the `home` scene and the end just after `end`, then convert:

```bash
ffmpeg -ss <home - 0.3> -i demo-out/<page>.webm -t <end - start + 0.3> \
  -c:v libx264 -pix_fmt yuv420p -crf 20 -preset slow -movflags +faststart -r 30 demo.mp4
```

The published file used `-ss 1.88 -t 87.96` (`home` at 2.18 s, `end` at 89.84 s). Only
the blank page load before the first scene was cut. The script waits for each page's
data before moving on and logs any wait in `scenes.json`; none in the published take
exceeded 0.4 s, and none was shortened.
