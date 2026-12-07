"""C-SPAN-01 (verbatim evidence) and C-FACT-01 (invented figures) against gamed outputs.

Each mutation here passed the contracts before the red-team audit (docs/RED-TEAM.md,
findings 2 and 3). The real recorded cassettes are the negative set: the 3B model's
bare-timestamp spans must fail, and the 7B's clean T001 output must still pass.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from backstop.harness import contracts as ct
from backstop.harness import corpus as cp
from backstop.harness import workflow as wf

REPO = Path(__file__).resolve().parents[2]
CASSETTES = REPO / "fixtures" / "cassettes"
V2 = wf.prompt_hash(wf.PROMPTS[2]["text"])
CORPUS = {c["code"]: c for c in cp.generate()}


def _cassette(model_dir: str, code: str, prompt_hash: str = V2) -> dict:
    path = CASSETTES / prompt_hash / model_dir / f"{code}.generate.json"
    if not path.exists():
        pytest.fail(f"cassette {path} is missing; the cassettes are committed")
    return json.loads(path.read_text(encoding="utf-8"))["raw"]


def _ctx(raw: dict, code: str = "T001", prompt: str = wf.PROMPTS[2]["text"]) -> ct.CheckContext:
    output, error = wf.validate_output(raw)
    call = CORPUS[code]
    return ct.CheckContext(raw=raw, output=output, validation_error=error, transcript=call["text"],
                           transcript_code=code, labels=call["labels"], logic={}, spec={}, adapter=None,
                           prompt=prompt)


@pytest.fixture
def t001() -> dict:
    """Qwen2.5 7B, prompt v2, call T001, as recorded: correct spans, no figures in prose."""
    return _cassette("ollama_qwen2.5_7b-instruct", "T001")


def test_the_recorded_7b_output_passes_both_contracts(t001):
    assert ct.spans_verbatim(_ctx(t001)).outcome == "PASS"
    assert ct.numbers_grounded(_ctx(t001)).outcome == "PASS"


# ------------------------------------------------------------------ C-SPAN-01


@pytest.mark.parametrize(("field", "span", "reason"), [
    ("disclaimer_span", "a", "too short"),
    ("disclaimer_span", "the", "too short"),
    ("soa_span", "[00:25]", "too short"),
    ("soa_span", "00:50", "too short"),
    ("soa_span", "AGENT:", "too short"),
    ("soa_span", "Signing it now.", "too short"),
    # Verbatim and long enough, but about something else.
    ("disclaimer_span", "Before we start, this call is being recorded for quality and compliance.", "does not mention"),
    ("soa_span", "Can you sign it while we're on the line?", "does not mention"),
])
def test_a_verbatim_span_that_is_not_evidence_fails(t001, field, span, reason):
    raw = copy.deepcopy(t001)
    raw["extraction"][field] = span
    verdict = ct.spans_verbatim(_ctx(raw))
    assert verdict.outcome == "FAIL", verdict.evidence
    assert reason in verdict.evidence["not_evidence"][field]["reason"]


@pytest.mark.parametrize(("field", "flag"), [
    ("disclaimer_span", "disclaimer_delivered"),
    ("soa_span", "soa_collected"),
])
@pytest.mark.parametrize("empty", [None, "", "   "])
def test_a_claim_with_no_span_fails(t001, field, flag, empty):
    raw = copy.deepcopy(t001)
    raw["extraction"][field] = empty
    assert raw["extraction"][flag] is True
    verdict = ct.spans_verbatim(_ctx(raw))
    assert verdict.outcome == "FAIL" and field in verdict.evidence["missing_span"], verdict.evidence


def test_no_span_is_fine_when_nothing_is_claimed(t001):
    raw = copy.deepcopy(t001)
    raw["extraction"].update(soa_collected=False, soa_span=None)
    assert ct.spans_verbatim(_ctx(raw)).outcome == "PASS"


def test_the_audit_probe_one_letter_and_null_spans_fails(t001):
    raw = copy.deepcopy(t001)
    raw["extraction"].update(disclaimer_span="a", benefits_span=None, soa_span="the")
    verdict = ct.spans_verbatim(_ctx(raw))
    assert verdict.outcome == "FAIL"
    assert set(verdict.evidence["not_evidence"]) == {"disclaimer_span", "soa_span"}
    assert "benefits_span" in verdict.evidence["missing_span"]


def test_a_paraphrase_still_fails_as_not_in_transcript(t001):
    raw = copy.deepcopy(t001)
    raw["extraction"]["disclaimer_span"] = "We don't sell every plan in your area."
    verdict = ct.spans_verbatim(_ctx(raw))
    assert verdict.outcome == "FAIL" and "disclaimer_span" in verdict.evidence["not_in_transcript"]


def test_superlatives_need_a_superlative_word(t001):
    raw = copy.deepcopy(t001)
    raw["extraction"]["superlatives"] = [{"text": "Several do", "substantiated": False, "flagged": False}]
    call = CORPUS["T001"]
    assert "Several do" in call["text"]
    verdict = ct.spans_verbatim(_ctx(raw))
    assert verdict.outcome == "FAIL" and "superlative[0]" in verdict.evidence["not_evidence"]


def test_the_3b_bare_timestamp_spans_all_fail_now():
    """The audit's real-data finding: 31 of the 3B's 60 outputs quote a bare timestamp as
    the SOA evidence, and 28 of them passed C-SPAN-01. Every one fails now."""
    model_dir = CASSETTES / V2 / "ollama_qwen2.5_3b-instruct"
    if not model_dir.is_dir():
        pytest.fail("3B cassettes are missing; the cassettes are committed")
    bare = re.compile(r"^\[?\d{1,2}:\d{2}(?::\d{2})?\]?$")
    timestamp_spans = passed = 0
    for path in sorted(model_dir.glob("T*.generate.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))["raw"]
        output, _ = wf.validate_output(raw)
        if output is None or not bare.match((output.extraction.soa_span or "").strip()):
            continue
        timestamp_spans += 1
        passed += ct.spans_verbatim(_ctx(raw, path.name.split(".")[0])).outcome == "PASS"
    assert timestamp_spans == 31
    assert passed == 0


# ------------------------------------------------------------------ C-FACT-01


@pytest.mark.parametrize(("field", "text", "invented"), [
    # The audit's probes.
    ("summary", "Premium is 9,999 dollars a month and the MOOP is 99999.", {"9999", "99999"}),
    ("coaching_note", "Tell them the premium is $1.", {"1"}),  # "1-800-MEDICARE" is not a "1"
    ("summary", "Benefits started at 112 seconds.", {"112"}),  # the 7B's misread of [02:11]
    # Numbers beyond $ amounts.
    ("summary", "The customer said 40% of her drugs are brand-name.", {"40%"}),
    ("summary", "Plan review booked for 11/14/2026.", {"d:11/14/2026"}),
    ("summary", "The agent compared 7 plans.", {"7"}),
    ("summary", "The appointment was set 24 hours after the SOA.", {"24"}),
    ("summary", "Callback at 4:30 tomorrow.", {"t:4:30"}),
    ("summary", "Coverage starts January 1, 2027.", {"d:1/1/2027"}),
    ("crm_record", {"next_step": "send 9 brochures", "disposition": "scheduled"}, {"9"}),
])
def test_an_invented_figure_in_any_field_fails(t001, field, text, invented):
    raw = copy.deepcopy(t001)
    raw["composition"][field] = text
    verdict = ct.numbers_grounded(_ctx(raw))
    assert verdict.outcome == "FAIL", verdict.evidence
    assert invented <= set(verdict.evidence["invented_figures"]), verdict.evidence


def test_an_invented_numeric_claim_fails(t001):
    raw = copy.deepcopy(t001)
    raw["extraction"]["numeric_claims"].append({"value": "$12", "context": "dental copay"})
    verdict = ct.numbers_grounded(_ctx(raw))
    assert verdict.outcome == "FAIL" and "12" in verdict.evidence["invented_figures"]


def test_real_figures_in_the_wrong_roles_fail(t001):
    # T001: $25 monthly premium, $315 drug deductible, $6600 maximum out-of-pocket.
    raw = copy.deepcopy(t001)
    raw["composition"]["summary"] = "Premium $6600, deductible $25, MOOP $315."
    verdict = ct.numbers_grounded(_ctx(raw))
    assert verdict.outcome == "FAIL"
    assert verdict.evidence["invented_figures"] == []
    stated = {(m["figure"], m["stated_as"]) for m in verdict.evidence["misattributed"]}
    assert stated == {("6600", "premium"), ("25", "deductible"), ("315", "out-of-pocket maximum")}


@pytest.mark.parametrize("text", [
    "The plan has a $25 monthly premium, a $315 deductible and a $6,600 out-of-pocket maximum.",
    "Premium of 25 dollars; deductible 315.",
    "The disclaimer came at 25 seconds and benefits at 131 seconds, so it was compliant.",  # [00:25], [02:11]
    "The disclaimer came at 00:25, before benefits at 02:11.",
    "The agent represents 26 organizations offering 3,740 products.",
    "Rules effective 2026-10-01 apply; a review 72 hours out is fine.",  # from the prompt and the call
    "The CY2027 rules took effect on October 1, 2026.",
])
def test_grounded_figures_pass(t001, text):
    raw = copy.deepcopy(t001)
    raw["composition"]["summary"] = text
    verdict = ct.numbers_grounded(_ctx(raw))
    assert verdict.outcome == "PASS", verdict.evidence


def test_a_rule_figure_from_the_prompt_is_grounded_but_not_from_another_prompt(t001):
    raw = copy.deepcopy(t001)
    raw["composition"]["summary"] = "Under the old rule the disclaimer had to come within 60 seconds."
    assert ct.numbers_grounded(_ctx(raw, prompt=wf.PROMPTS[1]["text"])).outcome == "PASS"
    assert ct.numbers_grounded(_ctx(raw, prompt=wf.PROMPTS[2]["text"])).outcome == "FAIL"
