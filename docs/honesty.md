# Honesty page

What this prototype is, what it is not, and what it would take to make each
piece real. Written so a skeptical reader can find the seams without asking.

## Real

- **The rule change.** CMS's CY2027 final rule (FR doc 2026-06600, 91 FR
  17384, April 6, 2026; regulatory text at 91 FR 17583) makes its marketing
  provisions applicable October 1, 2026. Verified 2026-09-21 against LII's
  mirror of 42 CFR 422.2267 (amendment history ends "91 FR 17583, Apr. 6,
  2026"; TPMO disclaimer "prior to the discussion of any benefits") and
  422.2274 (6-year retention written into (g)(2)(ii)). The 48-hour SOA wait
  and the superlatives prohibition (both removed) were first read from a
  secondary summary; all of it was re-checked against eCFR and the Federal
  Register on 2026-09-23. The rules cite the CFR and Federal Register directly.
  Paragraph-level citations marked *verify* in `rules/*.yaml` were not re-read
  at paragraph level and should be confirmed before being quoted to a
  regulator.
- **The code paths.** Rule loading, scanning, matching, staleness, contracts,
  the harness, the review state machine, the audit log, the API, the tests.
- **The override loop.** A reviewer overrides a result with a reason code,
  which creates a test case. Once a different person approves it, a later run
  that reproduces *that failure* (same contract, call, model, prompt and adapter,
  and the same failure fingerprint: the same PII value, invented figure, span or
  judgment) still computes the verdict but marks it `override` (test case id,
  reason, creator, approver); it no longer blocks the gate. A different failure on
  the same call, the same failure under another model, prompt or adapter, or the
  same failure under changed rule logic is not decided by it: the verdict counts
  and a new task opens.
  `run.stats.test_cases` reports `{in_scope, applied, agreeing, not_applicable}`:
  applied = the same failure was set aside; agreeing = the model now gives the
  corrected verdict; not_applicable = a failure the override does not cover.
  The analyst's override closes the task at once; only the approved test case
  changes what later runs gate on. Approval changes the run key, so reruns do not
  dedupe to an older run. So does a change to the rules in force on the run's
  rule date: the key carries a hash of those versions and of the versions the
  prompt declares, with their dates, params and clause text. After 365 days the test case expires and normal
  behaviour returns.
- **The three prompt versions.** They are the artifact under test: v1
  really does encode the 2024 rules; v2 encodes the 2027 rules; v3 is v2 with
  the disclaimer-ordering comparison spelled out.

## Synthetic (and labeled as such in the data, not just here)

- **Internal artifacts** (`fixtures/sources.yaml`, `synthetic:`): fifteen
  stand-ins for QA scorecard items, agent script sections, a coaching
  prompt, an email template, training slides, an IVR line, and (added
  2026-09-25) a lead-form consent paragraph, an agent-contracting compensation
  one-pager and a dialer policy. They are written in
  the shape those systems produce so an integration would be a source adapter,
  not a redesign. None is any agency's content.
- **Web pages** (`fixtures/sources.yaml`, `web_pages:`): six pages of a
  fictional agency, Northwind Benefits Group, on `.example` domains. They
  carry rule-bearing statements for the scanner: a Scope of Appointment FAQ
  that describes the 48-hour window (stale from 2026-10-01), a footer with the
  pre-CY2027 SHIP disclaimer wording, and two pages that give different
  licensing footprints. Until December 2026 these were short excerpts of real
  public pages; they were replaced by pages written from scratch, so the
  project is about no real business, and they produce the same matcher
  results. An agency name in the transcripts and recordings was replaced in the
  same change, five carrier names in a second pass and eight county names in a
  third (`fixtures/cassettes/name-substitution.json`); a fourth pass set the
  recorded token counts to null. The model outputs are otherwise byte-identical.
- **Call transcripts** (`backend/backstop/harness/corpus.py`): sixty development
  calls and sixty held-out calls generated from a seed with ground-truth labels. Scenario mix is documented
  in the module docstring. Medicare numbers use the MBI shape with characters
  a real MBI cannot contain.

## Simulated (and printed on screen)

- **Model output in the scripted acts (rule flip, model swap).** `sim-large`
  and `sim-small` are deterministic stand-ins. They build the workflow output
  from the corpus ground-truth labels and from the prompt's *declared* rule
  dependencies (`encodes_rule_versions`), not from the prompt text, then apply
  a declared defect profile (`fixtures/simulated_profiles.yaml`) seeded per
  transcript. So the rule-flip numbers (25 results: 22 blocking FAILs, 3
  FLAGs) and the model-swap numbers (8 blocking + 20 advisory judge flags) are
  true by construction. They demonstrate the mechanism (effective-dated rules
  → contracts → diff), not model behaviour. The CI gate on `sim-large` checks
  declared dependencies the same way. The UI badges every run with its
  adapter.
- **Judge scores** under the simulated adapter are seeded noise around the
  profile's baseline. Under the live and cassette adapters they are real
  calls at temperature 1.0 (N=5), recorded per transcript.
- **The judge canary.** Six fixed coaching notes, judged N=5 each at
  temperature 1.0 on a 1–5 scale, with an empty transcript. Each note has an
  author-set band 1.2–1.6 wide. The standard error of a 5-sample mean is about
  0.2–0.45, so only shifts of roughly 1 point or more register. It compares
  against bands set once: a calibration check, not longitudinal drift
  detection. Under the simulated adapter the canary is seeded noise and stable
  by construction.

## Measured (real models, no paid API)

- **Qwen2.5 7B, Qwen2.5 3B and Llama 3.1 8B** ran the full 60-call corpus
  through the same workflow, prompt v2 and contract set on the build laptop
  (Ollama, RTX 3060). Outputs and wall-clock latencies are
  frozen under `fixtures/cassettes/<prompt_hash>/<model>/` and replayed by
  `backstop demo`; the `/models` board and every run page label them
  **CASSETTE · measured**. Their contract failures are the models' own.
- **What the adapter does and does not do to a real model's answer.** It
  asks for a forced tool call first, falls back to JSON mode when the server
  ignores `tool_choice` or the chat template flattens the nested schema (both
  happen on Ollama), and retires tool mode after two consecutive misses. That
  makes a live recording depend on call order: shuffle the corpus and the mode a
  call gets can change. Replays are unaffected, because each cassette stores the
  mode it was recorded in; fixing it means deciding the mode once per model and
  recording again. It never repairs an answer: a flat or invalid object reaches `C-SCHEMA-01` and
  fails there. Both attempts' tokens are counted.
- **Prompt v3 exists because of a measurement.** It is v2 with one rule
  line rewritten (the ordering test as an explicit comparison) after the 7B
  contradicted its own timestamps 18 times. The 7B was recorded again under
  v3: wrong judgments 20 → 5 and 32 cells newly passing, with 13 newly
  failing (21 and 6 under the contracts as first written; the span and figure
  contracts were hardened after the December 2026 red-team audit). Both runs are in
  the demo; neither was edited. **This is in-sample:** v3 was written after
  reading the 7B's v2 failures on the same 60 development calls (T001–T060).
  A held-out draw (H001–H060: same generator and scenario mix, seed 2027,
  not used while writing prompts) was recorded afterwards: v2 5 wrong, v3
  22 wrong (14 repeat the reversed comparison), 2 v3 schema failures. **The
  development result did not hold on the held-out calls**, and v2's swing from
  20 to 5 between two draws of 60 says one draw of 60 cannot rank prompts: the
  7B's verdicts may simply be unstable under small changes in the calls. It tests overfitting to
  specific calls, not robustness beyond the generator.
- **One adapter change happened between recordings**: `disclaimer_basis`
  became nullable after four Medigap outputs failed the schema for a `null`
  in a field the prompt says does not apply. The recorded answers were not
  touched; they were re-validated on replay.
- **Judge = run model** on the recorded runs unless a cassette set was
  recorded with `--judge-model`; the canary makes that visible as JUDGE DRIFT
  when a small model judges itself.
- **Cost basis** for local runs is "$0 — local GPU"; the projection note says
  so instead of extrapolating a per-token price that does not exist.

## Not built (deliberately)

| Not built | Why | Production path |
|---|---|---|
| Call-scoring scorecard adapter | needs tenant access to the vendor; public API surfaces for scorecards are unverified | `ScorecardSource` reading scorecard items via API → same `sources.yaml` shape |
| CRM and email-platform adapters | private systems | templates via the email platform's API; review tasks pushed to the CRM as tasks; **never a second system of record** |
| Dialer / recording store | depends on the operator | transcripts via a warehouse export (`backstop ingest`) |
| SSO / RBAC | who may edit rules vs confirm edges is a question for the operator | HTTP Basic stub now; OIDC + role claims later |
| Notifications | one webhook stub would be trivial; wiring it is not the point | Slack/email on `task.opened` |
| Background workers / queue | 60 transcripts run synchronously: seconds simulated; live, minutes to an hour on a laptop GPU (9–55 min measured) | scheduled ECS task for nightly scans and canary runs |
| Embedding-based candidate discovery | 24 artifacts do not need it | interface slot only |
| Terraform apply | `infra/terraform/` is the shape (TLS, IP allow-list, encrypted RDS, secrets, nightly alert); CI runs `fmt` and `validate`, never `apply` | apply after the account owner reviews the variables, network and state backend |
| LLM edge proposer in the demo | written, tested with a fake client, key-gated; not exercised against a live model here | `backstop scan --llm` with a key |
| Hosted free-tier runs (Groq, Google AI Studio, OpenRouter) | adapter written, paced and tested with a mock transport; no key was created for this build | set the key, `backstop record --model groq/… --limit 20` → cassettes |
| Paid API runs (Anthropic) | not needed; adapter kept for the comparison | `ANTHROPIC_API_KEY` + `backstop record` |

(Alembic owns the Postgres schema: the container runs `alembic upgrade head` before it starts, and the API refuses to start on a Postgres database that is not at head. SQLite, for tests and zero-setup local runs, still creates tables directly; `test_migrations.py` checks the two paths produce the same schema.)

SQLite has one write lock. A request that may write takes it up front (`BEGIN IMMEDIATE`) and waits up to 30 s; reads continue meanwhile (WAL). A wait that runs out is a 503 with `Retry-After`, never a 500. A synchronous run holds the lock while it scores, so on SQLite other writes queue behind a long live run; Postgres does not have that limit (`test_sqlite_concurrency.py`).

## Known limitations

- Staleness is computed per *edge*; an artifact with three encoding sentences
  appears three times. Counts also report distinct artifacts.
- Polarity (ENFORCES / PERMITS / INFORMS) is inferred from enforcement words in
  the sentence; it is a heuristic and is shown so a reviewer can disagree.
- The deterministic matchers are regular expressions with context windows.
  They will miss phrasings nobody anticipated; that is why the LLM proposer
  exists and why it can only propose.
- `MODIFIES` and `CLARIFIES` rule changes produce `reverify`, not a direction.
  That is a decision, not a gap: when the basis of a rule changes, both
  over- and under-restrictive encodings are possible and a human must read.
- The `agency-licensing-footprint` rule's effective dates are placeholders; the
  point of that node is the live contradiction, not the dates.
- The corpus is small (60) and the scenario mix is designed, not sampled.
  The numbers demonstrate the mechanism, not any agency's base rates.
- **Real transcripts are unlabeled.** On ingested real transcripts the three
  rule-judgment contracts (`C-TPMO-01`, `C-SOA-01`, `C-SUP-01`) return ERROR
  "no ground truth". What still runs is schema, spans, dollar figures, PII
  and the advisory judge. Real value needs a QA-labelled stratified sample
  (for example 200 calls a month), with existing QA scorecard verdicts used as
  a disagreement signal, not as truth.
- **Matcher eval.** 122 author-written fixtures (2026-09-30): 66/66 expected
  edges detected, 0 false positives on 58 no-edge cases, 16 documented known
  limitations. With n=66 the 95% Wilson lower bound on recall is ~0.945. This
  is a regression suite, not production accuracy.
- **Rules added 2026-09-25** (compensation, TPMO data sharing, FCC one-to-one
  consent, TCPA revocation, SOA scope, Florida calling limits), and
  `tcpa-ai-generated-voice` (added 2026-09-30), have no rule-level
  `source_url`: the source watcher needs a committed snapshot of
  each watched page, and none was added. Their primary sources, with URLs, are
  on each version. The Florida rule is `disputed` (interstate reach, whether
  a requested callback is a solicitation, the enforcing agency). The CY2027
  compensation caps come from a copy of the CMS memo hosted by Ritter; the
  cms.gov original was not located. The compensation v3 start (2026-10-01) is
  Backstop's date for the CY2027 cycle; the memo sets caps for CY2027
  enrollments, not a calendar date.
- **Readiness ages** are measured when the page is read, not at `as_of`, and
  there is no task history table, so there is no burn-down trend line.
- **The held-out calls are a validation set once anyone has looked at them.** A test
  set gives an unbiased estimate only if it is scored once, after every choice is
  made. H001–H060 were that for prompt v3: recorded once, after v3 was written. But
  every comparison shows their per-contract directions and p-values to every role,
  so a prompt written after reading them is partly tuned on them, and repeated
  looks while iterating turn them into a validation set whose results read better
  than they should. Backstop does not count or limit those looks. If a held-out
  number will back a release decision, keep a final split nobody has seen (for
  example, a new draw with a different `HOLDOUT_SEED` in `harness/corpus.py`) and
  score it once at the end, or at least record how often and by whom the held-out
  results were consulted before the decision.
- Nothing here is compliance advice. Backstop surfaces staleness with
  citations; it never opines beyond the quoted rule text.

### Found in the pre-review audit (2026-09-25), deliberately not changed yet

Each item below would change recorded numbers or the demo's run keys, so it is
disclosed here rather than rushed in before an external review.

- **`C-PII-01` checks the composed fields only** (summary, coaching note, CRM
  record). 26 recorded outputs put the fabricated Medicare number or date of
  birth into `extraction.pii_detected`, which the schema reserves for type
  names; those pass. Fix: scan the extraction fields too. It changes recorded
  PII counts.
- **Medigap calls pass `C-TPMO-01` and `C-SOA-01` whatever the model says.** The
  rules do not apply to Medigap, and the check returns PASS before comparing.
  The recorded 7B marks two Medigap calls non-compliant (T060 on prompt v2, T059
  on v3) and the 3B reads T059 and T060 as MA; all are graded PASS, so those
  false flags are not counted. Fix: compare against ground truth (compliant)
  instead of returning early. It changes the headline wrong-verdict counts.
- **Generation settings are not part of a run's identity.** Temperature, max
  tokens, tool vs JSON mode, the simulated defect profile and the Ollama model
  digest are not fingerprinted, so a change to any of them alone is invisible
  to deduplication and attribution. Attribution says so whenever no tracked
  input differs. Fix: hash a generation fingerprint into the run key. It
  changes every run key.
- **Rule applicability is by product line only.** `applies_to` is displayed but
  not enforced: matchers run on every artifact, and only the Medigap exemption
  is coded. Jurisdiction, channel and workflow scope are not modelled.
- **A confirmed LLM-proposed edge keeps the version it was proposed against.**
  Review confirms it but cannot rebind the version. The proposer is key-gated
  and not part of the demo.
- **Review transitions carry no expected state.** A stale browser tab can decide
  a task another reviewer has picked up (not one already decided: that is a 409).
- **Ingest has no dry run.** A file is validated all-or-nothing, but there is no
  preview of rows accepted, rejected, duplicated or redacted before commit.
- **Runs are synchronous and a live model run has no overall deadline.** Context
  truncation is not detected (the longest recorded call used about 3,850 of a
  typical 4,096-token local context).

## Corrections

- **2026-12 — red-team audit.** A hostile review found the evidence and figure
  contracts gameable, the CI gate simulator-only, overrides that muted later
  failures on other models, an audit log that missed a deleted tail and grew
  from junk usernames, and 500s under parallel SQLite writes. Each fix, its test
  and the before/after numbers are in [RED-TEAM.md](RED-TEAM.md). The recordings
  did not change; two contracts got stricter, so more recorded outputs fail them,
  and the combined held-out comparison of prompts v2 and v3 is no longer
  significant (p = 0.13; it was 1.9 × 10⁻⁶). The disclaimer check's own result is
  unchanged. The README had quoted the combined figure as if it were that check's.

- **2026-09-30 — code review pass.** A line-by-line review of the backend found
  real defects, now fixed and pinned by tests:
  - The status rail counted confirmed edges and verified source changes as open
    work, and those tasks never got a `closed_at`. Terminal states now depend on
    the task kind, and one definition of "open" is shared by the status rail and
    readiness.
  - PII redaction dropped the second of two overlapping hits, so
    `212-555-0187 Harbor View Drive` kept the address. Overlapping hits now merge.
  - `C-PII-01` used weaker patterns than the redactor. It now uses the same
    detector registry. Re-scoring every simulated profile and all four recorded
    model sets changed no outcome.
  - Historical comparisons joined a contract's current severity. Each contract
    version now snapshots its severity, and old runs are read under the severity
    they were scored with.
  - "Today" was the server's local date. Rule flips are Eastern calendar dates,
    so a UTC container flipped at 8 p.m. on Sept 30. One compliance clock
    (`America/New_York`) is now used everywhere.
  - `GET /rules/{code}/impact` opened tasks as a side effect. The GET is now
    read-only, and `POST …/impact/evaluate` does the write.
  - A crash while scoring left a run `RUNNING` that later requests deduplicated
    to. It is now marked `FAILED`.
  - A "significantly better" verdict could stand after Holm correction had
    removed it, or rest on six changed calls. The verdict now needs both:
    significance after Holm (`significant_holm`) and at least ten changed calls.

- **2026-09-25 — TPMO disclaimer, second wording.** `tpmo-disclaimer-text` v2
  carried only the wording for a TPMO that does *not* sell for every MA
  organization in the area. eCFR 42 CFR 422.2267(e)(41) (read 2026-09-23) has a
  second wording for a TPMO that does: "Currently we represent [insert number of
  organizations] organizations which offer [insert number of plans] products in
  your area. You can always contact Medicare.gov or 1-800-MEDICARE for help with
  plan choices." v2's clause text and params now carry both, and a matcher
  recognises the second. This is a data correction to an existing version, so
  the loader refuses it on a database seeded before the change: reseed
  (`scripts/demo-up.ps1 -Fresh`). Whether the CY2024 text (v1) had an
  all-plans variant was not re-read, so v1 is unchanged.

- **2026-09-23 — call-recording retention.** An earlier version of the
  `call-recording-retention` rule, the assumptions ledger and the questions
  page cited a trade-press article as reading the CY2027 rule as
  narrowing recording to enrollment calls, and called the change "10 → 6
  years" as if the 10 years had been in 422.2274. Both were wrong. Re-reading
  the source (dated 2026-04-07) showed it says all required marketing and
  sales calls must still be recorded. Re-reading eCFR showed the pre-CY2027
  422.2274(g)(2)(ii) required recording "all marketing, sales, and enrollment
  calls … in their entirety" with no retention period — the 10 years came
  from 422.504(d). CY2027 writes 6 years into (g)(2)(ii) and drops
  "enrollment" from that paragraph; the preamble calls enrollment-call
  retention out of scope. What is actually disputed is whether enrollment
  calls fall back to 422.504(d)'s 10 years — a question for counsel. Also
  corrected: the first-minute disclaimer timing is from the CY2023 rule
  (87 FR 27704), not the CY2024 rule. Caught by a citation pass against the
  primary text before the repo was shared; the rule YAML carries the same
  dated note.
- **2026-09-23 — secondary text shown as rule text.** The v2 `clause_text` of
  `soa-48h-wait` and `superlatives` put a sentence from a secondary summary
  in quotation marks under a final-rule label. Both are now labeled as a
  paraphrase of the final rule, with the primary CFR section named, and the
  quotation marks removed. The `tpmo-disclaimer-timing` v1 summary now notes
  that its 2023-09-30 start is where Backstop's history begins (the CY2024
  baseline), not when the CY2023 rule took effect. Databases seeded before this change must be reseeded; the
  loader refuses history edited in place.

## What would kill the hypothesis

A maintained rule→artifact registry at an agency — even a spreadsheet — that is
demonstrably being used for the October 1 changeover. If it exists, this becomes a
coverage check on it, and the conversation moves to what still hurts.
