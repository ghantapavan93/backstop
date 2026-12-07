"""PII detection and redaction for real (non-synthetic) text.

One registry used by transcript ingest and the "Try your data" sandbox. Regular
expressions only, no ML NER, so the behaviour is inspectable and the scores in
``fixtures/pii_golden.yaml`` are reproducible.

Design: recall-first on shapes that are PII by construction (MBI, dashed SSN,
email, phone numbers that are not toll-free), and context-gated on shapes that
collide with ordinary call content:

* A bare 9-digit number is an SSN only near "social"/"SSN".
* A date is a date of birth when its year is 19xx (nobody on a call in this
  product has a 19xx *call* or *plan* date), or when a DOB word precedes it.
  A 20xx date without a DOB word is a call date, an effective date or a
  timestamp, and is kept.
* Toll-free numbers (800, 888, 877, 866, 855, 844, 833) are business lines
  (1-800-MEDICARE is 1-800-633-4227), not personal data, and are kept.
* Street addresses need a house number, one to three words and a street
  suffix; a PO box needs "P.O. Box" / "PO Box".

Spoken numbers. Call transcripts come from speech recognition, which writes a
number the way it was said: "one two three, four five, six seven eight nine",
"1 2 3 4 5 6 7 8 9", "five five five, one two three, double four five six",
"1 E G 4 T E 5 M K 7 3", "March fourth, nineteen fifty two". These are read
separately (see ``_spoken_number_hits``) and held to the same rules as the
written shapes: a spoken 9-digit run is an SSN when grouped 3-2-4 or near
"social"; ten digits (eleven with a leading 1) are a phone number unless
toll-free; seven digits are a phone number when grouped 3-4 or near a phone
word; an all-digit date is a date of birth with a 19xx year or a DOB word.
Short runs ("two thirty", "twenty five dollars", "one or two plans") are kept.

Known limitations (published, not hidden): personal names in free text are not
detected (only the CSV ``agent_name`` column is handled, by ingest); card
numbers, account numbers and street addresses without a suffix ("123 Oak")
pass through, written or spoken. A spoken 9-digit run with no grouping and no
"social" nearby is kept, like a written one. Spoken numbers that mix words with
multi-digit figures ("five five five 0142"), use "hundred" or "thousand" outside
a year, or arrive as homophones ("to" for "two") are not read.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache

# ------------------------------------------------------------------ patterns

# MBI shape: digit 1-9, letter, letter/digit, digit, letter, letter/digit, digit, letter, letter, digit, digit.
# Case-insensitive; the two separators may be "-", a space, or absent.
_MBI = re.compile(r"\b[1-9][A-Z][A-Z0-9]\d[\s-]?[A-Z][A-Z0-9]\d[\s-]?[A-Z]{2}\d{2}\b", re.I)

_SSN_DASHED = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_SSN_SPACED = re.compile(r"\b\d{3} \d{2} \d{4}\b")
_SSN_BARE = re.compile(r"(?<![\d$.,-])\d{9}(?![\d,.-]*\d)")
_SSN_CONTEXT = re.compile(r"\b(social(\s+security)?|SSN|SS#|SS\s*number)\b", re.I)

_MONTHS = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
           r"Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)")
_DATE_NUMERIC = re.compile(r"\b(0?[1-9]|1[0-2])[/-](0?[1-9]|[12]\d|3[01])[/-]((?:19|20)\d{2}|\d{2})\b")
_DATE_ISO = re.compile(r"\b((?:19|20)\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])(?!T|\d)")
_DATE_MONTH_NAME = re.compile(
    rf"\b{_MONTHS}\.?\s+(0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?,?\s+((?:19|20)\d{{2}})\b"
    rf"|\b(0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTHS}\.?,?\s+((?:19|20)\d{{2}})\b",
    re.I,
)
_DOB_CONTEXT = re.compile(r"\b(born|birth(day|date)?|DOB|D\.O\.B\.?|date of birth)\b", re.I)

_TOLL_FREE = {"800", "888", "877", "866", "855", "844", "833"}
_PHONE = re.compile(
    r"(?<![\w$.-])(?:\+?1[\s.-]?)?(?:\((?P<a1>[2-9]\d{2})\)\s?|(?P<a2>[2-9]\d{2})[\s.-])"
    r"(?P<ex>[2-9]\d{2})[\s.-](?P<ln>\d{4})(?![\w-])"
)
_PHONE_BARE = re.compile(r"(?<![\w$.,-])(?:1)?(?P<a>[2-9]\d{2})(?P<ex>[2-9]\d{2})(?P<ln>\d{4})(?![\w,.-]*\d)")
_PHONE_CONTEXT = re.compile(r"\b(phone|cell|call(\s+me)?\s+(back\s+)?at|number is|reach me|text me)\b", re.I)

_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
# Also the way people read an address aloud: "margaret dot ellison at gmail dot com".
_EMAIL_SPOKEN = re.compile(r"\b[a-z0-9._-]+(?:\s+dot\s+[a-z0-9_-]+)*\s+at\s+[a-z0-9-]+\s+dot\s+(?:com|net|org|edu|gov|us)\b", re.I)

_STREET_SUFFIX = (r"(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Drive|Dr|Lane|Ln|Court|Ct|Way|Place|Pl|"
                  r"Terrace|Ter|Circle|Cir|Parkway|Pkwy|Highway|Hwy|Trail|Trl|Loop|Square|Sq)")
_ADDRESS = re.compile(
    rf"\b\d{{1,6}}(?:\s+[NSEW]\.?)?(?:\s+(?!(?:on|at|in|the|and|or|to|of|a)\b)[A-Za-z][A-Za-z'-]*){{1,3}}\s+{_STREET_SUFFIX}\b\.?"
    r"(?:,?\s+(?:Apt|Apartment|Unit|Suite|Ste|#)\.?\s*[A-Za-z0-9-]+)?",
    re.I,
)
_PO_BOX = re.compile(r"\bP\.?\s?O\.?\s+Box\s+\d{1,6}\b", re.I)

# ------------------------------------------------------------------ spoken numbers

_ONES = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
_TEENS = ("ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
          "nineteen")
_TENS = ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
_ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth")

# One spoken word -> the digits it stands for. "oh" and "o" are zero: an MBI never contains the letter O.
_DIGIT_WORDS = {"zero": "0", "oh": "0", "o": "0"} | {w: str(i) for i, w in enumerate(_ONES, 1)}
_TEEN_WORDS = {w: str(i) for i, w in enumerate(_TEENS, 10)}
_TENS_WORDS = {w: str(i) for i, w in enumerate(_TENS, 2)}  # the tens digit; "fifty two" -> "52"
_REPEAT_WORDS = {"double": 2, "triple": 3}
_SEPARATOR_WORDS = {"dash", "hyphen"}

# A token is a word or a number; "it's" and "1EG4" are single tokens (neither is a spoken digit).
_TOKEN = re.compile(r"[A-Za-z0-9]+(?:'[A-Za-z]+)*")
# What may sit between two spoken digits of one number: spaces and punctuation-level pauses.
_JOIN = re.compile(r"[\s,.;\-\u2013\u2014]+")
_PAUSE = re.compile(r"[,.;\-\u2013\u2014]")
_WORD_JOIN = re.compile(r"[\s\-]+")  # inside one spoken figure: "fifty two", "fifty-two", "double five"

# MBI letters exclude S, L, O, I, B and Z (CMS format), which keeps spelled-out words from matching.
_MBI_LETTER = "[AC-HJKMNP-RT-Y]"
_MBI_SPOKEN = re.compile(rf"[1-9]{_MBI_LETTER}[{_MBI_LETTER[1:-1]}0-9]\d{_MBI_LETTER}[{_MBI_LETTER[1:-1]}0-9]\d"
                         rf"{_MBI_LETTER}{{2}}\d{{2}}")

_W = r"[\s-]+"
_ONES_RE = "|".join(_ONES)
_TENS_RE = "|".join(_TENS)
_TEENS_RE = "|".join(_TEENS)
_TEEN_ORDINALS_RE = ("tenth|eleventh|twelfth|thirteenth|fourteenth|fifteenth|sixteenth|seventeenth|eighteenth|"
                     "nineteenth")
_DAY_SPOKEN = (rf"(?:thirty{_W}(?:first|one)|thirtieth|thirty|twenty{_W}(?:{'|'.join(_ORDINALS)}|{_ONES_RE})|"
               rf"twentieth|twenty|{_TEEN_ORDINALS_RE}|{_TEENS_RE}|{'|'.join(_ORDINALS)}|{_ONES_RE}|"
               rf"(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?)")
# The last two digits of a year as said: "fifty two", "fifty", "twelve", "oh five".
_YY_SPOKEN = rf"(?:(?:{_TENS_RE})(?:{_W}(?:{_ONES_RE}))?|{_TEENS_RE}|(?:oh|o|zero){_W}(?:{_ONES_RE}))"
_YEAR_19 = rf"(?:nineteen{_W}{_YY_SPOKEN}|19\d{{2}})"
_YEAR_20 = (rf"(?:two{_W}thousand(?:{_W}(?:and{_W})?(?:{_YY_SPOKEN}|{_ONES_RE}))?|"
            rf"twenty{_W}{_YY_SPOKEN}|20\d{{2}})")
# A month-name date with the day or the year in words: "March fourth, nineteen fifty two".
_DATE_SPOKEN = re.compile(
    rf"\b{_MONTHS}\.?\s+(?:the\s+)?{_DAY_SPOKEN},?\s+(?:(?P<y19a>{_YEAR_19})|{_YEAR_20})\b"
    rf"|\b(?:the\s+)?{_DAY_SPOKEN}\s+(?:of\s+)?{_MONTHS}\.?,?\s+(?:(?P<y19b>{_YEAR_19})|{_YEAR_20})\b",
    re.I,
)


# ------------------------------------------------------------------ detection


@dataclass(frozen=True)
class Hit:
    kind: str
    start: int
    end: int


def _preceded_by(text: str, start: int, context: re.Pattern, window: int = 48) -> bool:
    return bool(context.search(text[max(0, start - window):start]))


# ------------------------------------------------------------------ spoken numbers


@dataclass(frozen=True)
class _Unit:
    """One spoken figure: its digits (or one upper-case letter) and its span in the text."""

    chars: str
    start: int
    end: int
    pause_before: bool  # a comma, period, hyphen or "dash" separates it from the previous unit


def _read_unit(text: str, tokens: list[re.Match[str]], i: int) -> tuple[str, int, int] | None:
    """The figure starting at ``tokens[i]``: (chars, end offset, tokens consumed), or None."""
    word = tokens[i].group()
    low = word.lower()
    nxt = tokens[i + 1] if i + 1 < len(tokens) else None
    joined_to_next = nxt is not None and _WORD_JOIN.fullmatch(text[tokens[i].end():nxt.start()]) is not None
    if low in _REPEAT_WORDS and nxt is not None and joined_to_next:
        repeated = nxt.group()
        digit = repeated if len(repeated) == 1 and repeated.isdigit() else _DIGIT_WORDS.get(repeated.lower())
        if digit is not None:
            return digit * _REPEAT_WORDS[low], nxt.end(), 2
    if len(word) == 1 and word.isdigit():
        return word, tokens[i].end(), 1
    if low in _DIGIT_WORDS:
        return _DIGIT_WORDS[low], tokens[i].end(), 1
    if low in _TEEN_WORDS:
        return _TEEN_WORDS[low], tokens[i].end(), 1
    if low in _TENS_WORDS:
        if nxt is not None and joined_to_next and nxt.group().lower() in _ONES:
            return _TENS_WORDS[low] + _DIGIT_WORDS[nxt.group().lower()], nxt.end(), 2
        return _TENS_WORDS[low] + "0", tokens[i].end(), 1
    if len(word) == 1 and word.isalpha():
        return word.upper(), tokens[i].end(), 1
    return None


def _spoken_runs(text: str) -> list[list[_Unit]]:
    """Maximal sequences of spoken figures joined only by spaces and pauses."""
    tokens = list(_TOKEN.finditer(text))
    runs: list[list[_Unit]] = []
    current: list[_Unit] = []
    pause = False
    prev_end: int | None = None
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        gap = text[prev_end:tok.start()] if prev_end is not None else ""
        if prev_end is None or _JOIN.fullmatch(gap) is None:
            if current:
                runs.append(current)
            current, pause = [], False
        elif _PAUSE.search(gap):
            pause = True
        if tok.group().lower() in _SEPARATOR_WORDS and current:
            pause, prev_end, i = True, tok.end(), i + 1
            continue
        unit = _read_unit(text, tokens, i)
        if unit is None:
            if current:
                runs.append(current)
            current, pause = [], False
            prev_end, i = tok.end(), i + 1
            continue
        chars, end, consumed = unit
        current.append(_Unit(chars, tok.start(), end, pause and bool(current)))
        pause, prev_end, i = False, end, i + consumed
    if current:
        runs.append(current)
    return runs


def _is_spoken_dob(digits: str, dob_context: bool) -> bool:
    """Month, day, year as digits ("03041952"). Without a DOB word: eight digits and a 19xx year.

    A two-digit year needs a DOB word, and "nineteen fifty two" on its own is a birth year
    (not a date of birth), so a four-digit run starting 19 or 20 is never read as M/D/YY.
    """
    for year_len in (4, 2):
        year, month_day = digits[-year_len:], digits[:-year_len]
        if year_len == 4:
            if not (year.startswith("19") or (year.startswith("20") and dob_context)):
                continue
            if not dob_context and len(digits) != 8:
                continue
        elif not dob_context or (len(digits) == 4 and digits[:2] in ("19", "20")):
            continue
        if not 2 <= len(month_day) <= 4:
            continue
        for month_len in (1, 2):
            month, day = month_day[:month_len], month_day[month_len:]
            if 1 <= len(day) <= 2 and 1 <= int(month) <= 12 and 1 <= int(day) <= 31:
                return True
    return False


_KEEP = "keep"  # a toll-free number: recognised, and kept whole so no piece of it is misread


def _classify_spoken(text: str, units: list[_Unit], group_sizes: list[int]) -> str | None:
    digits = "".join(u.chars for u in units)
    start = units[0].start
    n = len(digits)
    if n == 10 or (n == 11 and digits[0] == "1"):
        return _KEEP if digits[-10:-7] in _TOLL_FREE else "phone"
    if n == 9 and (group_sizes == [3, 2, 4] or _preceded_by(text, start, _SSN_CONTEXT)):
        return "ssn"
    if n == 7 and _preceded_by(text, start, _PHONE_CONTEXT):
        return "phone"
    if 4 <= n <= 8 and _is_spoken_dob(digits, _preceded_by(text, start, _DOB_CONTEXT)):
        return "dob"
    if n == 7 and group_sizes == [3, 4]:
        return "phone"
    return None


def _digit_hits(text: str, units: list[_Unit]) -> list[Hit]:
    """Classify a digits-only stretch. Pauses split it into groups; the longest classifiable
    span of whole groups wins, left to right, so "SSN, then DOB" read in one breath is two hits."""
    groups: list[list[_Unit]] = []
    for u in units:
        if not groups or u.pause_before:
            groups.append([])
        groups[-1].append(u)
    hits: list[Hit] = []
    i = 0
    while i < len(groups):
        for j in range(len(groups) - 1, i - 1, -1):
            span = [u for g in groups[i:j + 1] for u in g]
            kind = _classify_spoken(text, span, [sum(len(u.chars) for u in g) for g in groups[i:j + 1]])
            if kind is not None:
                if kind != _KEEP:
                    hits.append(Hit(kind, span[0].start, span[-1].end))
                i = j + 1
                break
        else:
            i += 1
    return hits


@lru_cache(maxsize=64)
def _spoken_number_hits(text: str) -> tuple[Hit, ...]:
    """Medicare numbers, SSNs, phone numbers and dates of birth said digit by digit.

    Each hit spans the original words, so redaction removes what was said, not a normalised copy.
    """
    hits: list[Hit] = []
    for run in _spoken_runs(text):
        symbols = "".join(u.chars for u in run)
        owner = [k for k, u in enumerate(run) for _ in u.chars]  # symbol index -> unit index
        taken: set[int] = set()
        for m in _MBI_SPOKEN.finditer(symbols):
            first, last = owner[m.start()], owner[m.end() - 1]
            hits.append(Hit("medicare_number", run[first].start, run[last].end))
            taken.update(range(first, last + 1))
        stretch: list[_Unit] = []
        for k, u in enumerate(run + [_Unit("", 0, 0, False)]):  # sentinel flushes the last stretch
            if k < len(run) and k not in taken and u.chars.isdigit():
                stretch.append(u)
            elif stretch:
                hits.extend(_digit_hits(text, stretch))
                stretch = []
    return tuple(hits)


def _spoken(text: str, kind: str) -> list[Hit]:
    return [h for h in _spoken_number_hits(text) if h.kind == kind]


# ------------------------------------------------------------------ detectors


def _mbi(text: str) -> list[Hit]:
    return [Hit("medicare_number", m.start(), m.end()) for m in _MBI.finditer(text)] + _spoken(text, "medicare_number")


def _ssn(text: str) -> list[Hit]:
    hits = [Hit("ssn", m.start(), m.end()) for p in (_SSN_DASHED, _SSN_SPACED) for m in p.finditer(text)]
    hits += [Hit("ssn", m.start(), m.end()) for m in _SSN_BARE.finditer(text)
             if _preceded_by(text, m.start(), _SSN_CONTEXT)]
    return hits + _spoken(text, "ssn")


def _dob(text: str) -> list[Hit]:
    hits = []
    for m in _DATE_NUMERIC.finditer(text):
        year = m.group(3)
        if (len(year) == 4 and year.startswith("19")) or _preceded_by(text, m.start(), _DOB_CONTEXT):
            hits.append(Hit("dob", m.start(), m.end()))
    for m in _DATE_ISO.finditer(text):
        if m.group(1).startswith("19") or _preceded_by(text, m.start(), _DOB_CONTEXT):
            hits.append(Hit("dob", m.start(), m.end()))
    for m in _DATE_MONTH_NAME.finditer(text):
        year = m.group(2) or m.group(4)
        if year.startswith("19") or _preceded_by(text, m.start(), _DOB_CONTEXT):
            hits.append(Hit("dob", m.start(), m.end()))
    for m in _DATE_SPOKEN.finditer(text):
        if m.group("y19a") or m.group("y19b") or _preceded_by(text, m.start(), _DOB_CONTEXT):
            hits.append(Hit("dob", m.start(), m.end()))
    return hits + _spoken(text, "dob")


def _phone(text: str) -> list[Hit]:
    hits = []
    for m in _PHONE.finditer(text):
        if (m.group("a1") or m.group("a2")) not in _TOLL_FREE:
            hits.append(Hit("phone", m.start(), m.end()))
    for m in _PHONE_BARE.finditer(text):
        if m.group("a") not in _TOLL_FREE and _preceded_by(text, m.start(), _PHONE_CONTEXT):
            hits.append(Hit("phone", m.start(), m.end()))
    return hits + _spoken(text, "phone")


def _email(text: str) -> list[Hit]:
    return [Hit("email", m.start(), m.end()) for p in (_EMAIL, _EMAIL_SPOKEN) for m in p.finditer(text)]


def _address(text: str) -> list[Hit]:
    return [Hit("address", m.start(), m.end()) for p in (_ADDRESS, _PO_BOX) for m in p.finditer(text)]


# Order matters only for overlaps: earlier detectors win a tie on the same start and length.
DETECTORS: dict[str, Callable[[str], list[Hit]]] = {
    "medicare_number": _mbi,
    "ssn": _ssn,
    "dob": _dob,
    "phone": _phone,
    "email": _email,
    "address": _address,
}
KINDS: tuple[str, ...] = tuple(DETECTORS)


def detect(text: str) -> list[Hit]:
    """Non-overlapping hits, left to right.

    Overlapping hits merge into one hit covering their union, so no detected character
    survives redaction ("212-555-0187 Harbor View Drive" is a phone number and an address
    sharing "0187"). The merged hit keeps the kind of the earliest hit, the longest on a
    tie, then registry order.
    """
    rank = {k: i for i, k in enumerate(KINDS)}
    candidates = [h for fn in DETECTORS.values() for h in fn(text)]
    candidates.sort(key=lambda h: (h.start, -(h.end - h.start), rank[h.kind]))
    out: list[Hit] = []
    for h in candidates:
        if out and h.start < out[-1].end:
            if h.end > out[-1].end:
                out[-1] = Hit(out[-1].kind, out[-1].start, h.end)
            continue
        out.append(h)
    return out


def redact(text: str) -> tuple[str, dict[str, int]]:
    """Replace every hit with ``[REDACTED-<KIND>]``. Returns (text, counts for every kind)."""
    counts = dict.fromkeys(KINDS, 0)
    parts: list[str] = []
    cursor = 0
    for h in detect(text):
        parts.append(text[cursor:h.start])
        parts.append(f"[REDACTED-{h.kind.upper()}]")
        counts[h.kind] += 1
        cursor = h.end
    parts.append(text[cursor:])
    return "".join(parts), counts


def initials(name: str | None) -> str | None:
    """"Dana Whitfield" -> "D.W."; None/blank stays None."""
    if name is None or not name.strip():
        return None
    return "".join(f"{tok[0].upper()}." for tok in re.split(r"[\s._-]+", name.strip()) if tok)


# ------------------------------------------------------------------ scoring


def score_golden(cases: list[dict]) -> dict:
    """Precision/recall of ``detect`` on labeled cases (see fixtures/pii_golden.yaml).

    Per case and kind: TP = min(expected, detected), FP = detected - TP, FN = expected - TP.
    """
    from collections import Counter

    per_kind: dict[str, dict[str, int]] = {}
    failures = []
    for case in cases:
        expected = Counter(case.get("expect") or [])
        detected = Counter(h.kind for h in detect(case["text"]))
        for kind in set(expected) | set(detected):
            tp = min(expected[kind], detected[kind])
            b = per_kind.setdefault(kind, {"tp": 0, "fp": 0, "fn": 0})
            b["tp"] += tp
            b["fp"] += detected[kind] - tp
            b["fn"] += expected[kind] - tp
        if expected != detected:
            failures.append({"id": case["id"], "expected": dict(expected), "detected": dict(detected),
                             "limitation": bool(case.get("limitation"))})
    tp = sum(b["tp"] for b in per_kind.values())
    fp = sum(b["fp"] for b in per_kind.values())
    fn = sum(b["fn"] for b in per_kind.values())
    return {
        "cases": len(cases),
        "negatives": sum(1 for c in cases if not c.get("expect")),
        "tp": tp, "fp": fp, "fn": fn,
        "precision": tp / (tp + fp) if tp + fp else 1.0,
        "recall": tp / (tp + fn) if tp + fn else 1.0,
        "per_kind": per_kind,
        "failures": failures,
    }
