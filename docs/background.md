# Background

Why Backstop exists, and how its history was made. Moved here from the README.

## Why I built this

The question behind it: *how do you know an AI workflow still behaves correctly after
the business rule, the prompt or the underlying model changes?*

A Medicare sales floor now runs on AI: call scoring, coaching notes, QA hand-offs,
scripts, prompts and web pages that all encode what the rules say. The CMS CY2027
marketing changes apply from **1 October 2026**, two weeks before the Annual Enrollment
Period. From that date some of those artifacts are no longer right, and nothing breaks
loudly: every API stays green while the output quietly goes wrong. The same happens
when someone edits a prompt, or when a vendor swaps the model behind an endpoint.

I built Backstop as a falsifiable prototype rather than assume the problem was already
solved. It is both a full-stack application and an AI-workflow harness. It is not
affiliated with any insurance agency. The agency in it, Northwind Benefits Group, is
fictional, and every call transcript, web page and internal artifact is synthetic.

## How the history was made

This public repository starts from a single snapshot commit made in December 2026. The
development history (September to December 2026) is kept privately, because earlier
commits contained third-party material that has since been removed.

The core was built in late September 2026. The earliest dated artifacts are the
rule-source excerpts (read 2026-09-21) and the model recordings (stamped 2026-09-22 and
2026-09-23). The private history is not a development log either: the finished tree was
split into layered commits on 2026-09-25 (41 of them share one minute). Review passes
followed on 2026-09-30 (18 commits, also committed in bursts; one reworked 83 console
files) and on 2026-10-08. A red-team audit in December 2026 found real weaknesses; each
fix, its test and its numbers are listed in [RED-TEAM.md](RED-TEAM.md).

Names in the recorded model outputs were substituted after recording. The substitution
script and its manifest are included (`scripts/substitute_names.py`,
`fixtures/cassettes/name-substitution.json`), and the forward check runs here. The check
against the original text needs the private history; it ran there before publication:
933 file checks over four passes, no difference other than the names and, in the fourth
pass, the token counts set to null.

## Two more findings from the recorded runs

- **The model's own numbers contradicted its conclusion.** 18 of the 7B's 20 wrong
  disclaimer judgments under prompt v2 were false flags: its own basis put the
  disclaimer before the benefits discussion, yet it marked the call non-compliant. On
  T001 it read the disclaimer at 25 s and the benefits at 112 s. The deterministic
  contract caught what the model's explanation did not. The benefits time was wrong
  too: the transcript says 2:11, which is 131 s, and no contract checks that
  ([RED-TEAM.md](RED-TEAM.md), "Not fixed").
- **Grounding failures differ by model.** The 3B quoted a bare timestamp as its evidence
  on 31 of 60 calls; the 8B returned the JSON schema instead of an answer 12 times. The
  first version of the evidence contract passed most of those timestamps. The red-team
  audit caught it, and the hardened contract fails all 31.

The full numbers are in the [reviewer FAQ](reviewer-faq.md).
