# Reviewer FAQ

The questions I expect from anyone evaluating Backstop, with the short answer and where
the evidence lives. The longer account of what is real, simulated or not built is in
[`honesty.md`](honesty.md).

## The questions

| Question | Answer |
|---|---|
| "What's your false-positive rate?" | Unknown in production. The Golden Matcher Suite ([`docs/eval-report.md`](eval-report.md)) has 122 hand-written cases: 66 expected edges detected, 0 false positives, 0 misses, 16 documented known limitations. These are regression fixtures written by the matchers' author, not a production accuracy estimate. |
| "Same prompt, different model: is that really the model?" | Every comparison reports attribution. **Isolated** means exactly one of prompt, model, rule date, calls scored, contract set, judge or approved overrides changed. **Confounded** means two or more did: the page says the difference cannot be credited to either, and links existing runs that change each one alone. The demo's rule flip, prompt fix and model swap are each isolated. |
| "What can each role actually do?" | Analysts decide review tasks. Engineers also operate the harness: runs, scans, rule proposals, ingest, approving others' test cases. Admins also govern it: the access review, adopting the rule corpus, and audit checkpoints. The server enforces every line of that table, a test fails if an endpoint disagrees with it, and each refusal is audit-logged (`/governance`). |
| "Is prompt B actually better than prompt A?" | Compare reports a paired exact McNemar test per contract with Holm correction, and says when a sample is too small to rank two prompts. The held-out set is where the v3 improvement disappeared. |
| "Your judge has the disease it diagnoses." | Judged contracts never block. Every run re-judges six fixed coaching notes, N=5 each, against author-set bands. It is a calibration check, not longitudinal drift detection. `run.stats.judge_stability`. |
| "What happens when a reviewer disagrees?" | They override with a reason code, which closes the task and creates a test case. Once a different person approves it, later runs that reproduce that exact failure (same contract, call, model and failure fingerprint) mark the verdict `override`; it no longer blocks the gate. A different failure on the same call (for example a new PII value), another model's failure, or a rule change is not covered: the verdict counts and a new task opens. It expires after 365 days. |
| "What is coming, and who owns it?" | `/readiness` lists rule changes in the next 30/60/90 days, including proposed and vacated versions that are never treated as in force, with open work grouped by owner. |
| "What does this cost at a few thousand calls a day?" | `run.stats.cost`: $0 for simulated runs; measured or estimated USD for live runs, projected per day and per AEP from editable list prices (`harness/cost.py`). |
| "Who tells the corpus the CFR changed?" | `backstop check-sources` hashes each rule's primary source page; a change opens a `RULE_SOURCE_CHANGED` review task. Only a human edits the corpus. |
| "Why not Promptfoo or Braintrust + cron?" | The runner is replaceable. The part worth owning is the effective-dated rule parameters and the rule → artifact graph with its evidence. Runs export to their shapes: `GET /api/runs/{id}/export?format=braintrust\|langsmith\|csv`. |
| "Who approved this, and can you prove it?" | Hash-chained, append-only audit rows with actor and role (`GET /api/audit/verify`), a one-file evidence export per run, task or rule, a head anchor kept outside the database, so deleting the newest rows fails verification, and admin checkpoints: receipts kept outside the system that stop verifying if history is ever rewritten wholesale. |
| "Are you creating more review work?" | Only BLOCK failures, stale encodings, low-confidence proposed edges and rule-source changes open actionable tasks. FLAG and judged results become one advisory item per run × contract. |
| "We have no model budget." | Neither did this build. Three local models ran through Ollama ($0, nothing leaves the machine). Groq, Google AI Studio and OpenRouter free tiers are one environment variable away. |
| "Is that a real model or a script?" | Every run carries its adapter: **SIMULATED**, **CASSETTE** (recorded real output) or **LIVE**. The Models board labels rows *measured* or *declared* and never mixes them. |

---

## What is real, simulated and not built

| Thing | Status |
|---|---|
| The fourteen rules (`rules/*.yaml`), their versions, statuses, effective dates and citations | **Real.** The original six regulatory rules were checked against eCFR and the Federal Register on 2026-09-23 (CY2027 final rule: 91 FR 17384); corrections are logged in [`docs/honesty.md`](honesty.md#corrections). Six more (agent compensation, TPMO data sharing, TCPA one-to-one consent and revocation, SOA scope, Florida calling hours) carry citations in each file and model vacated and proposed versions; they have no watched source URL yet. `tcpa-ai-generated-voice` (FCC 24-17, with the FCC 24-84 disclosure proposal) was read against the FCC ruling and eCFR on 2026-09-30. `agency-licensing-footprint` is an agency business fact, not a regulation, included to show the graph is not CMS-specific. |
| Six agency web pages | **Synthetic.** Pages of a fictional agency (Northwind Benefits Group, `*.example`) under `fixtures/pages/`, written to carry rule-bearing statements for the scanner. Until December 2026 these were excerpts of real public pages; they were replaced so the project is about no real business. Labeled `is_synthetic` and badged SYNTHETIC. |
| Internal artifacts (scorecard items, scripts, coaching prompt, email template, training slides, IVR line, web form, compensation schedule, dialer policy) | **Synthetic.** Written in the shape an integration would produce. Labeled `is_synthetic` in the data and badged SYNTHETIC in the UI. None of it is any agency's content. |
| The call transcripts (60 development, 60 held-out) | **Synthetic.** Generated deterministically (`backend/backstop/harness/corpus.py`) with ground-truth labels. Names, Medicare numbers and dates are fabricated in formats that cannot collide with real ones. |
| The workflow (`qa-handoff`: extract → check → compose → route) and its three prompt versions | **Real code.** v1 encodes the 2024 rules; v2 the 2027 rules; v3 is v2 with the disclaimer-ordering test spelled out. |
| The eight contracts | **Real code.** Seven deterministic; one judged (advisory, N=5, variance reported, cannot block). See [`contracts/`](../contracts/). |
| Model output — acts 2–3 | **Simulated.** `sim-large` / `sim-small` build output from ground truth and declared rule dependencies, then apply a declared defect profile (`fixtures/simulated_profiles.yaml`). They are not models, and every run shows its adapter. |
| Model output — acts 4–5 | **Real, recorded.** Local Ollama models through the same workflow and contracts; outputs and latencies are frozen under `fixtures/cassettes/` (the token counts were cleared after the name substitution). No paid API was used. |
| Statistics | **Real code.** Exact McNemar for paired run comparisons, Fisher's exact test, Wilson intervals and Holm correction, in pure Python (`core/stats.py`). |
| LLM edge proposer ("two business days" ≈ 48 hours) | **Real code, key-gated.** Span-verified and proposal-only; without a key the deterministic matchers carry the demo. |
| CRM, call-scoring, email and dialer integrations | **Not built.** Interfaces and the production path are in [`docs/honesty.md`](honesty.md). |
| SSO / RBAC | **Identity stubbed, roles real.** HTTP Basic with environment-configured users stands in for SSO; the three roles and their permissions are enforced server-side and tested. |
| Deployment | Docker Compose. ECS + RDS is the stated production shape ([ADR-004](adr/ADR-004-right-sizing.md), [`infra/`](../infra/)). |

Full list, including known limitations: [`docs/honesty.md`](honesty.md).

---

## The measured results in full (demo acts 4–5)

The demo runs five acts in order. These two are measured; every cell is a
model's own answer.

4. **Models board.** The same 60 calls, prompt v2 and contracts ran on three
   local models (Ollama on a laptop GPU, $0, recorded to cassettes so the
   demo replays offline).
   - Qwen2.5 7B: **20 wrong disclaimer judgments out of 60.** 18 are false
     flags: the model's own extracted times put the disclaimer before the
     benefits (T001: 25 s and 112 s), yet it marks the call non-compliant. 14
     of the 18 read the disclaimer time right; all 18 misread the benefits time
     (T001's transcript says 2:11, 131 s). 2 miss the disclaimer.
   - Qwen2.5 3B: cites a bare timestamp such as `"00:02:17"` as its evidence on
     **31 of 60 calls**, and quotes 4 spans that are not in the transcript. The
     first evidence contract passed most of the timestamps; since the red-team
     audit (docs/RED-TEAM.md) C-SPAN-01 fails 53 of the 3B's 60 outputs.
   - Llama 3.1 8B: returns the JSON schema instead of an answer **12 times**.
5. **Prompt v3** rewrites one rule line of v2: the ordering test is written
   out as a comparison. The 7B ran again: **wrong disclaimer judgments 20 → 5,
   32 cells newly passing, 13 newly failing** under the hardened contracts (21
   and 6 under the first ones). The newly failing include two disclaimer
   verdicts, one reading "40s < 25s → compliant"; one SOA verdict; three coaching
   notes the judge now flags; and five spans and two figures that no longer pass
   the hardened evidence checks.

   **This result is in-sample.** v3 was written after reading the 7B's v2
   failures on the same 60 development calls (T001–T060). A held-out draw
   (H001–H060: same generator and scenario mix, seed 2027, not used while
   writing prompts) was recorded afterwards. It tests overfitting to specific
   calls. It does not test robustness beyond the generator.

   **Held-out result (recorded 2026-09-23, same 7B, same rules):** on the 60
   held-out calls, v2 got **5** disclaimer judgments wrong (4 missed violations,
   1 false flag) and v3 got **22** wrong (14 false flags that repeat the
   reversed comparison, e.g. "25s < 142s -> non-compliant", plus 8 missed
   violations), and 2 v3 outputs failed the schema. **The development result
   did not hold on the held-out calls.** v2's own error rate also differs
   between the two sets (20 of 60 against 5 of 60, Fisher p = 0.0013), so the
   reversal fits the 7B's verdicts being unstable under small changes in the
   calls as well as it fits v3 overfitting; one generation per call cannot
   separate the two, and it cannot rank the prompts. The paired
   comparison on the held-out set reports v3 as significantly worse on this
   check (exact McNemar p = 3.8 × 10⁻⁶, Holm 3.1 × 10⁻⁵ across eight contracts).
   On all release-blocking contracts combined, the held-out difference is not
   significant (p = 0.13), because the hardened evidence contracts fail both
   prompts often. On this evidence neither prompt ships, and the deterministic
   contract, not the model's own explanation, is what caught it. Both held-out
   runs replay in the demo (Runs → "Held-out check").

Measured numbers are frozen under `fixtures/cassettes/`; tests assert they
replay without a GPU (`backend/tests/test_cassette_replay.py`).
Detail: [`docs/free-tier-models.md`](free-tier-models.md).

## The simulated acts in full (demo acts 1–3)

Acts 2–3 run on the simulated adapter. It builds its output from the corpus
ground-truth labels and from the prompt's *declared* rule dependencies, not
from the prompt text. So these numbers follow by construction. They show the
mechanism (effective-dated rules → contracts → diff), not model behaviour. Act 1
is the scanner on frozen pages and synthetic artifacts; no model is involved.

1. **Rules → `soa-48h-wait`.** Evaluate as of 2026-09-30: nothing is stale.
   Evaluate as of 2026-10-01: the 48-hour SOA waiting period ends, and the
   artifacts that encode it are listed: a scorecard item, a coaching prompt,
   an email template, workflow prompt v1, and the fictional agency's synthetic
   FAQ page, whose two-day guidance is correct until 2026-09-30 and needs
   updating on 2026-10-01. The demo scan has already opened one review task
   per stale encoding, routed to owner roles; reading the impact opens none.
2. **Runs → Compare.** Prompt v1 (written for the 2024 rules), same 60 calls,
   same simulated model; only the rule date moves from Sept 30 to Oct 1.
   **25 results flip (22 blocking FAILs, 3 FLAGs):** 14 on `C-TPMO-01`, 8 on
   `C-SOA-01` (both BLOCK), 3 on `C-SUP-01` (FLAG).
3. **Compare again:** prompt v2, `sim-large` → `sim-small`. Rule judgments are
   identical. **28 cells newly fail: 8 blocking + 20 advisory judge flags.**
   The 8: 5 spans no longer verbatim, 2 summaries with dollar figures never
   said, 1 leaked Medicare number.

These numbers are asserted by tests (`backend/tests/test_harness_and_scan.py`).

### On real transcripts

`backstop ingest` takes a CSV export from a call-recording platform (the
column mapping is an assumption to confirm) and redacts PII before storage. Those
calls have no labels, so the rule-judgment contracts (`C-TPMO-01`, `C-SOA-01`,
`C-SUP-01`) return ERROR ("no ground truth") and the gate reads AMBER (not
evaluated) rather than RED. Schema, spans,
dollar figures, PII and the advisory judge still run. Rule-judgment value on
real calls needs labels: a QA-labelled stratified sample (for example 200 calls
a month), with existing QA scorecard verdicts used as a disagreement signal, not
as truth.

---
