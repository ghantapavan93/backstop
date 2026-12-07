# ADR-007 — Synthetic pages and data, frozen; real only where it is the law

**Status:** accepted · 2026-09-22 · amended 2026-12-06

## Context

A prototype built on guesses about private systems is attackable in the
first minute. A prototype that touches real beneficiary data is a liability
conversation. A demo that depends on the live network is a demo that fails.
A public project that names a real company, its people or its web pages ends up
about that company, not about the engineering.

## Decision

- **Real:** the rules and their citations (regulations, the Federal Register,
  CFR text), and the recorded output of real models.
- **Synthetic:** every web page, internal artifact and call transcript. The
  agency is fictional (Northwind Benefits Group, `.example` domains). Synthetic
  status is a column (`assets.is_synthetic`, `transcripts.synthetic`) and a
  badge, not a footnote. Medicare numbers in the corpus use the MBI shape with
  characters a real MBI cannot contain.
- **Frozen:** pages are scanned from `fixtures/pages/`; the demo never needs the
  network (`BACKSTOP_CRAWLER_LIVE=false` by default). Live crawling, when turned
  on, uses an identified user agent, a 2-second delay, no login and no form
  submission.
- **Never:** beneficiary records, real recordings or transcripts, CRM exports,
  carrier statements, consent artifacts. Not requested, not used.
- The `C-PII-01` contract enforces that even synthetic PII never appears in
  workflow output prose.

## Consequences

- The blast-radius demo shows the mechanism on pages written to carry the rule
  statements an agency's site typically carries, without any private access.
- The crawl is a coverage check an operator could point at its own estate; the
  private-system adapters are the next step, not a precondition.

## Amendment, 2026-12-06

The first version scanned six excerpts of real public web pages, and the
synthetic transcripts used a real business name. Both were replaced: the pages by
synthetic ones that produce the same matcher results, the name by a fictional one
(byte-for-byte in the recordings, `fixtures/cassettes/name-substitution.json`).
A second pass did the same for the five insurance carriers the transcripts named,
and the frontend's mock data lost its real carriers and hospital. Rules built on the
CY2027 final rule cite the CFR and the Federal Register directly instead of a stored
copy of a law-firm summary. The earlier content stays in the private development
history; this repository starts from a snapshot without it. The check that only the
names changed in the recordings ran against that history before publication.

A third pass, after a further review, replaced the county names the same way, and a
fourth set the recorded token counts to null, because they were measured on the original
names. The synthetic pages and the matcher-suite sentences taken from real pages were
rewritten from scratch in neutral wording, and named vendor systems were removed. The
history check covers all four passes: 933 file checks, no difference other than the names
and the cleared counts.
