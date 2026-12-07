# Fixtures

Frozen inputs, labelled test sets and recorded model output that let Backstop run offline and reproduce the same numbers on every machine.

The backend finds this folder through `BACKSTOP_FIXTURES_DIR` (default: `fixtures/` at the repository root). Nothing here is written during a normal demo. Live scans (`--live`) refresh the snapshots, and `backstop record` adds cassettes.

## Inventory

| Path | What it is | Real or synthetic | Read by |
|---|---|---|---|
| `sources.yaml` | Artifact inventory: 6 stand-ins for an agency's public web pages (`web_pages`) and 15 stand-ins for internal artifacts (`synthetic`: scorecard items, scripts, a coaching prompt, an email template, training slides, an IVR line, a lead-form consent, a compensation sheet, a dialer policy). Synthetic entries carry their text inline. The agency and its `.example` sites are fictional. | Synthetic | `scanner/service.py` (`load_inventory`, scans) |
| `pages/<code>.html` | Six synthetic web pages of a fictional agency: `nw-home`, `nw-about`, `nw-soa`, `nw-ma-compare`, `nw-agents-home`, `nw-rates`. Written to carry the same rule-bearing statements (and so the same matcher results) as the real public pages the first version used; those were removed in December 2026. | Synthetic | `scanner/crawler.py` (snapshot mode; live mode overwrites) |
| `sources/<host>-<hash>.html` | Short excerpts of the primary source each rule cites (`source_url`): the passages relevant to the rule. The watcher hashes them; a live check refreshes the full page locally. The name is the host plus the first 10 hex characters of the SHA-256 of the URL. | Real, except the fictional agency's About page | `scanner/sources.py` (`backstop check-sources`, `POST /api/sources/check`) |
| `matcher_golden.yaml` | 122 labelled snippets with the rule-version edges a careful analyst would draw, including near-misses. | Synthetic | `scanner/evaluate.py` (`backstop eval-matchers`, `GET /api/evals/matchers`), `api/ops.py` status rail |
| `pii_golden.yaml` | 61 labelled strings for scoring the PII redactor, including negatives and spoken-digit forms. | Synthetic | `backend/tests/test_governance_and_pii.py` |
| `judge_canary.yaml` | Six fixed coaching notes with expected score bands, re-judged on every judged run to detect judge drift. | Synthetic | `harness/canary.py` via `harness/runner.py` |
| `simulated_profiles.yaml` | Declared defect rates for the two simulated models, `sim-large` (clean) and `sim-small` (defect-prone). | Synthetic | `harness/adapters.py` (simulated adapter) |
| `call_export_sample.csv` | Two example rows in the assumed shape of a call-recording platform's CSV export. The column mapping is an assumption to confirm against the export actually received. | Synthetic | `backend/tests/test_ops.py`; documents the format for `backstop ingest` and `POST /api/ingest/transcripts` |
| `cassettes/` | Recorded real-model output, replayed offline. See below. An agency name, then five carrier names, then eight county names in the transcripts and recordings were replaced after recording, and the recorded token counts were set to null (four passes in `cassettes/name-substitution.json`). | Real model output on synthetic calls | `harness/adapters.py` (`CassetteAdapter`), `backstop demo`, `api/runs.py` model board |

### Rule-source snapshots

| File | Source | Cited by |
|---|---|---|
| `www-law-cornell-edu-14632df50b.html` | LII, 42 CFR 422.2267 | `tpmo-disclaimer-text`, `tpmo-disclaimer-timing` |
| `www-law-cornell-edu-0133f024d1.html` | LII, 42 CFR 422.2274 | `call-recording-retention` |
| `www-northwind-benefits-example-f030116f52.html` | The fictional agency's About page (synthetic) | `agency-licensing-footprint` |

The other ten rules have no `source_url`, so the watcher skips them. Rules built on the CY2027 final rule (`soa-48h-wait`, `soa-educational-events`, `superlatives`) cite the regulation as plain text in each clause, by CFR section and Federal Register page; no copy of a commentary is stored.

## Real and synthetic

- **Real:** the two rule-source excerpts under `sources/`: passages of 42 CFR 422.2267 and 422.2274, U.S. government regulation text, as published by the Legal Information Institute, Cornell Law School (law.cornell.edu). Fetched once, read-only, on 2026-09-21, and attributed in each file's header and through each rule's `source_url`.
- **Synthetic web pages:** `pages/` and the agency source under `sources/` belong to a fictional agency, Northwind Benefits Group.
- **Synthetic:** every internal artifact, golden set, canary note, defect profile and the sample CSV. The call transcripts themselves are not stored here; `harness/corpus.py` generates them deterministically (60 development calls, `T001`-`T060`, and 60 held-out calls, `H001`-`H060`).
- **Recorded:** cassettes hold real output from real models, run through the real workflow and contracts on the synthetic calls.

## Cassettes

Layout, as written by `CassetteAdapter`:

```
cassettes/<prompt hash>/<model>/<code>.generate.json
cassettes/<prompt hash>/<model>/<code>.judge.json
cassettes/<prompt hash>/<model>/<code>.judge@<judge model>.json
```

- `<prompt hash>` is the first 16 hex characters of the prompt text's hash (`harness/workflow.py`, `prompt_hash`).
- `<model>` and `<judge model>` are model ids with every character outside `A-Za-z0-9._-` replaced by `_` (`ollama/qwen2.5:7b-instruct` becomes `ollama_qwen2.5_7b-instruct`).
- `<code>` is a transcript code, or `canary_<note id>` for a judge-canary note.
- `.generate.json` holds `raw`, `latency_ms`, `usage` and `recorded_at`. `usage.input_tokens` and `usage.output_tokens` are null: they were measured on the original names and cleared after the substitution. `.judge.json` holds `scores` and `meta`.
- `judge@<judge model>` is used when the judge differs from the model under test, so a cross-judged score never replays as a self-judged one.

Recorded sets:

| Prompt hash | Prompt | Model | Generations | Judge files |
|---|---|---|---|---|
| `e0cc00b5c6409648` | v2 | `ollama/llama3.1:8b` | 60 development | 45 self-judged, 6 canary |
| `e0cc00b5c6409648` | v2 | `ollama/qwen2.5:3b-instruct` | 60 development | 58 self-judged, 58 judged by `qwen2.5:7b-instruct`, 6 canary each |
| `e0cc00b5c6409648` | v2 | `ollama/qwen2.5:7b-instruct` | 60 development, 60 held-out | 120 self-judged, 6 canary |
| `fb2fbdb0b39e7e7e` | v3 | `ollama/qwen2.5:7b-instruct` | 60 development, 60 held-out | 118 self-judged, 6 canary |

There are no cassettes for prompt v1; the demo runs v1 on the simulated adapter. On replay, a missing cassette is an adapter error for that call. Only `backstop record` calls the live model on a miss and writes the new file.

To record a new set, run `backstop record --model <provider/model> --prompt <n>`. See [../backend/README.md](../backend/README.md).
