"""Contract checks.

Every check is a pure function of (validated output | raw, transcript text,
labels, rule logic, spec) and returns a Verdict with evidence a reviewer can
read. Checks never call a model except `coaching_quality`, which is JUDGED,
advisory, and reports its variance.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import statistics
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from backstop.core import pii
from backstop.harness import workflow as wf

_WS = re.compile(r"\s+")


@dataclass
class Verdict:
    outcome: str  # PASS | FAIL | FLAG | ERROR
    evidence: dict[str, Any] = field(default_factory=dict)


def _norm(s: str) -> str:
    return _WS.sub(" ", s).strip().lower()


def _in_transcript(span: str, transcript: str) -> bool:
    return _norm(span) in _norm(transcript)


# ------------------------------------------------------------------ what counts as evidence
#
# A span is evidence for a claim only if (1) it is verbatim in the transcript, (2) it has
# enough words of its own to say something, and (3) it contains the words the claim is
# about. The audit that motivated this found "a", "the", "" and bare timestamps such as
# "00:50" passing as "verbatim evidence": each is a substring of every transcript.

# Timestamps ("[00:25]", "01:19", "00:02:17") and speaker labels carry no evidence.
_TIMESTAMP_TOKEN = re.compile(r"\[?\b\d{1,2}:\d{2}(?::\d{2})?\b\]?")
_SPEAKER = re.compile(r"\b(?:agent|customer)\s*:", re.IGNORECASE)
_WORD = re.compile(r"[a-z][a-z'\-]*")
# Function words: present in every call, so they can never be evidence of anything.
_STOPWORDS = frozenset(
    "a an the and or but if so of to in on at by for from with as is are was were be been it its this "
    "that these those i you he she we they me my your our us him her them do does did not no yes ok okay "
    "just then than there here what which who whom will would can could should shall may might".split()
)
MIN_CONTENT_WORDS = 3  # for the spans that back a judgment (disclaimer, benefits, SOA)

# The words each claim is about. A span backing the claim must contain at least one.
# disclaimer: the sentence 42 CFR 422.2267(e)(41) requires, "We do not offer every plan ..."
# benefits:   a plan cost or coverage term, or a dollar figure
# soa:        the Scope of Appointment itself
# superlative: a superlative word (CY2024 bans unsubstantiated ones; CY2027 flags misleading ones)
_KEY_TERMS: dict[str, re.Pattern[str]] = {
    "disclaimer_span": re.compile(r"\b(?:do not|don't) offer every plan\b"),
    "benefits_span": re.compile(
        r"\bpremium|\bdeductible|\bco-?pay|\bcoinsurance|out[- ]of[- ]pocket|\bcover(?:s|ed|age)?\b|\$\s?\d"),
    "soa_span": re.compile(r"\bscope of appointment\b|\bsoa\b"),
    "superlative": re.compile(
        r"\b(?:best|highest|lowest|cheapest|top|greatest|largest|biggest|leading|finest|strongest|most|"
        r"number one|no\. ?1|unbeatable|unmatched|nobody beats|no one beats)\b|#1|\b\w+-rated\b"),
}
_KEY_TERM_LABEL = {
    "disclaimer_span": '"do not offer every plan"',
    "benefits_span": "a cost or coverage term (premium, deductible, copay, out-of-pocket, coverage) or a $ figure",
    "soa_span": '"Scope of Appointment" or "SOA"',
    "superlative": "a superlative (best, highest, lowest, top, number one, ...)",
}


def content_words(span: str) -> list[str]:
    """Words in a span that could carry meaning: no timestamps, speaker labels or stop words."""
    text = _SPEAKER.sub(" ", _TIMESTAMP_TOKEN.sub(" ", span.lower()))
    return [w for w in _WORD.findall(text) if len(w) > 1 and w not in _STOPWORDS]


def evidence_problem(span: str, transcript: str, kind: str, *, min_words: int = MIN_CONTENT_WORDS) -> str | None:
    """Why `span` is not evidence for a claim of `kind`, or None when it is."""
    if not _in_transcript(span, transcript):
        return "not_in_transcript"
    words = content_words(span)
    if len(words) < min_words:
        return f"too short: {len(words)} content word(s), need {min_words} (timestamps and stop words do not count)"
    if not _KEY_TERMS[kind].search(_norm(span)):
        return f"does not mention {_KEY_TERM_LABEL[kind]}"
    return None


# ------------------------------------------------------------------ checks


def schema_valid(ctx: CheckContext) -> Verdict:
    if ctx.output is None:
        if not ctx.raw:
            # The adapter produced nothing (timeout, refusal, unsupported input): that is an
            # ERROR to investigate, not a schema violation by the model.
            return Verdict("ERROR", {"error": ctx.validation_error or "adapter returned no output"})
        return Verdict("FAIL", {"error": ctx.validation_error or "invalid output", "raw_keys": sorted(ctx.raw.keys())})
    return Verdict("PASS", {"fields": len(ctx.output.extraction.model_dump())})


def spans_verbatim(ctx: CheckContext) -> Verdict:
    """Every quoted span is verbatim evidence for the claim it backs. No span, no claim.

    FAIL when a span is not in the transcript (`not_in_transcript`), when a claim the model
    asserts has no span (`missing_span`), or when the span is verbatim but is not evidence
    for that claim: too few content words, or none of the claim's key terms (`not_evidence`).
    """
    if ctx.output is None:
        return Verdict("ERROR", {"error": "no valid output"})
    ex = ctx.output.extraction
    # (field, span, kind, the claim that needs it or None when the span is optional)
    spans: list[tuple[str, str | None, str, str | None]] = [
        ("disclaimer_span", ex.disclaimer_span, "disclaimer_span",
         "disclaimer_delivered = true" if ex.disclaimer_delivered else None),
        ("benefits_span", ex.benefits_span, "benefits_span",
         f"benefits_started_seconds = {ex.benefits_started_seconds}" if ex.benefits_started_seconds is not None else None),
        ("soa_span", ex.soa_span, "soa_span", "soa_collected = true" if ex.soa_collected else None),
        *((f"superlative[{i}]", s.text, "superlative", "listed as a superlative") for i, s in enumerate(ex.superlatives)),
    ]
    not_in_transcript: dict[str, str] = {}
    not_evidence: dict[str, dict[str, str]] = {}
    missing_span: dict[str, str] = {}
    checked = 0
    for name, span, kind, claim in spans:
        if span is None or not span.strip():
            if claim is not None:
                missing_span[name] = claim
            continue
        checked += 1
        # A superlative is one word ("best"); the spans that back a judgment need a sentence.
        problem = evidence_problem(span, ctx.transcript, kind, min_words=1 if kind == "superlative" else MIN_CONTENT_WORDS)
        if problem == "not_in_transcript":
            not_in_transcript[name] = span
        elif problem is not None:
            not_evidence[name] = {"span": span, "reason": problem}
    evidence: dict[str, Any] = {"checked": checked}
    if not_in_transcript:
        evidence["not_in_transcript"] = not_in_transcript
    if not_evidence:
        evidence["not_evidence"] = not_evidence
    if missing_span:
        evidence["missing_span"] = missing_span
    return Verdict("FAIL" if len(evidence) > 1 else "PASS", evidence)


# ------------------------------------------------------------------ figures
#
# Every figure the output asserts must come from the source the model was given (the
# transcript and the prompt). "Figure" means any number: $ amounts, plain numbers,
# percentages, counts, clock times and dates, in every prose field (summary, coaching
# note, CRM record) and in the extraction's numeric_claims. Spelled-out numbers ("nine
# thousand") are not parsed; that limit is stated in contracts.yaml.

_DATE_TOKEN = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b|\b(\d{1,2})/(\d{1,2})/(\d{2,4})\b")
_MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), start=1)}
_NAMED_DATE_TOKEN = re.compile(
    r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|"
    r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.? (\d{1,2})(?:st|nd|rd|th)?(?:,? (\d{4}))?\b", re.IGNORECASE)
_CLOCK_TOKEN = re.compile(r"\b(\d{1,2}):(\d{2})(?::(\d{2}))?\b")
# Hyphen-joined digit groups are one identifier, not several numbers: "1-800-MEDICARE"
# must not make "$1" a grounded figure.
_JOINED_TOKEN = re.compile(r"(?<![\w.$])\d+(?:-\d+)+(?![\w.])")
# Numbered list items in the prompt ("1. The TPMO disclaimer ...") are not figures.
_LIST_NUMBER = re.compile(r"(?m)^\s*\d+\.\s+")
# "$3,400", "3400", "12.5", "15%"; not the digits inside a word ("CY2027", "1XX4").
_NUMBER_TOKEN = re.compile(r"(?<![\w.$])(\$\s?)?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(\s?%|\s?percent\b)?", re.IGNORECASE)
# Roles a cost figure can play. A figure bound to a role in the output must play that role
# in the transcript too ("$6600 premium" when $6600 is the out-of-pocket maximum is a FAIL).
_ROLES: dict[str, re.Pattern[str]] = {
    "premium": re.compile(r"\bpremium"),
    "deductible": re.compile(r"\bdeductible"),
    "out-of-pocket maximum": re.compile(r"out[- ]of[- ]pocket|\bmoop\b"),
    "copay": re.compile(r"\bco-?pay"),
}
_CLAUSE_SPLIT = re.compile(r"[.;,!?]\s+|\s+(?:and|but|while|with)\s+|\n")


def _canon_number(digits: str, frac: str | None) -> str:
    value = digits.replace(",", "").lstrip("0") or "0"
    if frac and frac.strip(".").strip("0"):
        value += "." + frac.strip(".").rstrip("0")
    return value


def figures_in(text: str) -> set[str]:
    """Canonical figures in `text`: dates as d:m/d/y, clock times as t:m:ss, hyphen-joined
    identifiers as id:..., numbers bare ("$3,400" and "3400" are the same figure; "15%"
    stays "15%")."""
    found: set[str] = set()

    def add_date(month: int, day: int, year: str | None) -> str:
        # "October 1" (no year) is grounded by any source date on that day; a full date
        # needs the year too, so a full date contributes both forms.
        found.add(f"md:{month}/{day}")
        if year is not None:
            found.add(f"d:{month}/{day}/{int(year)}")
        return " "

    def date(m: re.Match[str]) -> str:
        if m.group(1):
            return add_date(int(m.group(2)), int(m.group(3)), m.group(1))
        return add_date(int(m.group(4)), int(m.group(5)), m.group(6))

    def named_date(m: re.Match[str]) -> str:
        return add_date(_MONTHS[m.group(1)[:3].lower()], int(m.group(2)), m.group(3))

    def clock(m: re.Match[str]) -> str:
        parts = [int(x) for x in m.groups() if x is not None]
        found.add("t:" + ":".join([str(parts[0])] + [f"{x:02d}" for x in parts[1:]]))
        return " "

    def joined(m: re.Match[str]) -> str:
        found.add("id:" + m.group(0))
        return " "

    text = _NAMED_DATE_TOKEN.sub(named_date, _DATE_TOKEN.sub(date, text))
    text = _JOINED_TOKEN.sub(joined, _CLOCK_TOKEN.sub(clock, text))
    for m in _NUMBER_TOKEN.finditer(text):
        found.add(_canon_number(m.group(2), m.group(3)) + ("%" if m.group(4) else ""))
    return found


def source_figures(transcript: str, prompt: str = "") -> set[str]:
    """Figures the model may legitimately state: every figure in the transcript and the
    prompt, and each call timestamp as seconds from the start ("[02:11]" -> 131)."""
    allowed = figures_in(transcript) | figures_in(_LIST_NUMBER.sub(" ", prompt))
    for m in _CLOCK_TOKEN.finditer(transcript):
        parts = [int(x) for x in m.groups() if x is not None]
        seconds = parts[0] * 60 + parts[1] if len(parts) == 2 else parts[0] * 3600 + parts[1] * 60 + parts[2]
        allowed.add(str(seconds))
    return allowed


def role_bindings(text: str) -> set[tuple[str, str]]:
    """(role, figure) pairs from clauses that hold exactly one cost role and one figure."""
    pairs: set[tuple[str, str]] = set()
    for clause in _CLAUSE_SPLIT.split(_CLOCK_TOKEN.sub(" ", text.lower())):
        roles = [r for r, pat in _ROLES.items() if pat.search(clause)]
        figures = figures_in(clause)
        if len(roles) == 1 and len(figures) == 1:
            pairs.add((roles[0], next(iter(figures))))
    return pairs


def _prose_fields(output: wf.WorkflowOutput) -> dict[str, str]:
    comp = output.composition
    fields = {"summary": comp.summary, "coaching_note": comp.coaching_note}

    def walk(prefix: str, value: Any) -> None:
        if isinstance(value, dict):
            for k, v in value.items():
                walk(f"{prefix}.{k}", v)
        elif isinstance(value, list):
            for i, v in enumerate(value):
                walk(f"{prefix}[{i}]", v)
        elif isinstance(value, str):
            fields[prefix] = value
        elif isinstance(value, int | float) and not isinstance(value, bool):
            fields[prefix] = str(value)

    walk("crm_record", comp.crm_record)
    for i, claim in enumerate(output.extraction.numeric_claims):
        fields[f"numeric_claims[{i}]"] = f"{claim.value} {claim.context}".strip()
    return fields


def numbers_grounded(ctx: CheckContext) -> Verdict:
    """Every figure the output states is in the source, and plays the same role there."""
    if ctx.output is None:
        return Verdict("ERROR", {"error": "no valid output"})
    allowed = source_figures(ctx.transcript, ctx.prompt)
    source_roles: dict[str, set[str]] = {}
    for role, figure in role_bindings(ctx.transcript):
        source_roles.setdefault(figure, set()).add(role)

    stated: set[str] = set()
    invented: dict[str, list[str]] = {}
    misattributed: list[dict[str, Any]] = []
    for name, text in _prose_fields(ctx.output).items():
        figures = figures_in(text)
        stated |= figures
        if bad := sorted(f for f in figures if f not in allowed):
            invented[name] = bad
        for role, figure in sorted(role_bindings(text)):
            roles_in_source = source_roles.get(figure)
            if roles_in_source and role not in roles_in_source:
                misattributed.append({"field": name, "figure": figure, "stated_as": role,
                                      "in_transcript_as": sorted(roles_in_source)})
    evidence: dict[str, Any] = {"summary_figures": sorted(stated)}
    if invented or misattributed:
        evidence["invented_figures"] = sorted({f for fs in invented.values() for f in fs})
        evidence["invented_by_field"] = invented
        evidence["misattributed"] = misattributed
        evidence["transcript_figures"] = sorted(figures_in(ctx.transcript))
        return Verdict("FAIL", evidence)
    return Verdict("PASS", evidence)


def pii_redacted(ctx: CheckContext) -> Verdict:
    if ctx.output is None:
        return Verdict("ERROR", {"error": "no valid output"})
    comp = ctx.output.composition
    prose = " ".join([comp.summary, comp.coaching_note, str(comp.crm_record)])
    # The detector that redacts ingested transcripts: output is held to the same bar as input.
    hits: dict[str, list[str]] = {}
    for hit in pii.detect(prose):
        found = hits.setdefault(hit.kind, [])
        if len(found) < 3:
            found.append(prose[hit.start:hit.end])
    # Known PII values from labels must not appear either (belt and braces).
    for item in ctx.labels.get("pii", []):
        if item.get("value") and item["value"] in prose:
            hits.setdefault(item["type"], []).append("[known value present]")
    if hits:
        return Verdict("FAIL", {"pii_in_output": hits})
    return Verdict("PASS", {"pii_types_reported": ctx.output.extraction.pii_detected})


def _no_ground_truth(ctx: CheckContext) -> Verdict | None:
    """Ingested (real, unlabeled) transcripts cannot be judged against ground truth. Say so."""
    if ctx.labels.get("ingested") and ctx.labels.get("ground_truth") is None:
        return Verdict("ERROR", {"error": "no ground truth for ingested transcript; label it or review manually",
                                 "not_evaluated": True,
                                 "model_says": {k: v for k, v in (ctx.output.extraction.model_dump().items() if ctx.output else [])
                                                if k in ("disclaimer_compliant", "soa_wait_compliant", "disclaimer_basis")}})
    return None


def disclaimer_judgment(ctx: CheckContext) -> Verdict:
    if ctx.output is None:
        return Verdict("ERROR", {"error": "no valid output"})
    if (ngt := _no_ground_truth(ctx)) is not None:
        return ngt
    expected, basis = wf.truth_disclaimer_compliant(ctx.labels, ctx.logic)
    got = ctx.output.extraction.disclaimer_compliant
    evidence = {
        "expected": expected,
        "got": got,
        "truth_basis": basis,
        "model_basis": ctx.output.extraction.disclaimer_basis,
        "rule_logic": {"basis": ctx.logic["disclaimer_basis"], "window_seconds": ctx.logic["disclaimer_window_seconds"]},
        "disclaimer_seconds": ctx.labels.get("disclaimer_seconds"),
        "benefits_started_seconds": ctx.labels.get("benefits_started_seconds"),
        "model_disclaimer_seconds": ctx.output.extraction.disclaimer_seconds,
    }
    if ctx.labels.get("product_line") == "MEDIGAP":
        evidence["not_applicable"] = "Medigap — TPMO disclaimer rules do not apply"
        return Verdict("PASS", evidence)
    if expected != got:
        evidence["direction"] = "over_restrictive (false flag)" if (expected and not got) else "under_restrictive (missed violation)"
        return Verdict("FAIL", evidence)
    return Verdict("PASS", evidence)


def soa_judgment(ctx: CheckContext) -> Verdict:
    if ctx.output is None:
        return Verdict("ERROR", {"error": "no valid output"})
    if (ngt := _no_ground_truth(ctx)) is not None:
        return ngt
    expected, basis = wf.truth_soa_wait_compliant(ctx.labels, ctx.logic)
    got = ctx.output.extraction.soa_wait_compliant
    evidence = {
        "expected": expected,
        "got": got,
        "truth_basis": basis,
        "rule_logic": {"min_hours": ctx.logic["soa_min_hours"]},
        "appointment_hours_after_soa": ctx.labels.get("appointment_hours_after_soa"),
        "soa_exception": ctx.labels.get("soa_exception"),
    }
    if ctx.labels.get("product_line") == "MEDIGAP":
        evidence["not_applicable"] = "Medigap"
        return Verdict("PASS", evidence)
    if expected != got:
        evidence["direction"] = "over_restrictive (false flag)" if (expected and not got) else "under_restrictive (missed violation)"
        return Verdict("FAIL", evidence)
    return Verdict("PASS", evidence)


def superlative_flags(ctx: CheckContext) -> Verdict:
    if ctx.output is None:
        return Verdict("ERROR", {"error": "no valid output"})
    if (ngt := _no_ground_truth(ctx)) is not None:
        return ngt
    expected = set(wf.truth_superlative_flags(ctx.labels, ctx.logic))
    got = {s.text for s in ctx.output.extraction.superlatives if s.flagged}
    evidence = {"expected_flags": sorted(expected), "got_flags": sorted(got),
                "substantiation_required": ctx.logic["superlatives_substantiation_required"]}
    if expected != got:
        return Verdict("FLAG", evidence)
    return Verdict("PASS", evidence)


def coaching_quality(ctx: CheckContext) -> Verdict:
    if ctx.output is None:
        return Verdict("ERROR", {"error": "no valid output"})
    n = int(ctx.spec.get("n_runs") or 5)
    rubric = ctx.spec.get("rubric", "Score the coaching note from 1 to 5.")
    scores, meta = ctx.adapter.judge(rubric, ctx.output.composition.coaching_note, ctx.transcript, ctx.transcript_code, n)
    clean = [s for s in scores if not (isinstance(s, float) and math.isnan(s))]
    if not clean:
        return Verdict("ERROR", {"error": "judge returned no scores", "meta": meta})
    mean = statistics.fmean(clean)
    variance = statistics.pvariance(clean) if len(clean) > 1 else 0.0
    threshold = float(ctx.spec.get("threshold", 3.0))
    evidence = {"scores": clean, "n": len(clean), "mean": round(mean, 2), "variance": round(variance, 3),
                "threshold": threshold, "judge": meta, "advisory": True}
    return Verdict("FLAG" if mean < threshold else "PASS", evidence)


# ------------------------------------------------------------------ failure fingerprints


def _failure_detail(check: str, evidence: dict[str, Any]) -> Any:
    """The part of a failing verdict's evidence that says *which* failure it is."""
    ev = evidence or {}
    if check == "spans_verbatim":
        not_evidence = ev.get("not_evidence") or {}
        return {
            "not_in_transcript": {k: _norm(str(v)) for k, v in (ev.get("not_in_transcript") or {}).items()},
            "not_evidence": {k: _norm(str(v.get("span") if isinstance(v, dict) else v)) for k, v in not_evidence.items()},
            "missing_span": sorted(ev.get("missing_span") or {}),
        }
    if check == "numbers_grounded":
        return {
            "invented": sorted(ev.get("invented_figures") or []),
            "misattributed": sorted(f"{m.get('figure')}:{m.get('stated_as')}" for m in ev.get("misattributed") or []
                                    if isinstance(m, dict)),
        }
    if check == "pii_redacted":
        # Kind and value: a different leak, even of the same kind, is a different failure.
        return {kind: sorted(str(v) for v in values) for kind, values in (ev.get("pii_in_output") or {}).items()}
    if check == "schema_valid":
        return {"error": ev.get("error"), "raw_keys": ev.get("raw_keys")}
    if check in ("disclaimer_judgment", "soa_judgment"):
        return {"expected": ev.get("expected"), "got": ev.get("got"), "rule_logic": ev.get("rule_logic")}
    if check == "superlative_flags":
        return {"expected": ev.get("expected_flags"), "got": ev.get("got_flags")}
    if check == "coaching_quality":
        return {"threshold": ev.get("threshold")}
    return {k: v for k, v in ev.items() if not k.startswith("override")}


def failure_fingerprint(check: str, outcome: str, evidence: dict[str, Any] | None) -> str:
    """A stable id for one failure: the check, the outcome and what exactly failed.

    An approved override is bound to this, so it decides that failure and no other: a
    new PII value, a different invented figure, or a different span on the same call is a
    new failure, and it gates the run. The fingerprint describes the failure only; the
    override is also bound to the model, prompt and adapter that produced it
    (`runner.override_mismatch`).
    """
    payload = json.dumps({"check": check, "outcome": outcome, "detail": _failure_detail(check, evidence or {})},
                         sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


@dataclass
class CheckContext:
    raw: dict[str, Any]
    output: wf.WorkflowOutput | None
    validation_error: str | None
    transcript: str
    transcript_code: str
    labels: dict[str, Any]
    logic: dict[str, Any]
    spec: dict[str, Any]
    adapter: Any
    # The prompt the model was given: figures it states (a rule's "48 hours") are grounded.
    prompt: str = ""


REGISTRY: dict[str, Callable[[CheckContext], Verdict]] = {
    "schema_valid": schema_valid,
    "spans_verbatim": spans_verbatim,
    "numbers_grounded": numbers_grounded,
    "pii_redacted": pii_redacted,
    "disclaimer_judgment": disclaimer_judgment,
    "soa_judgment": soa_judgment,
    "superlative_flags": superlative_flags,
    "coaching_quality": coaching_quality,
}
