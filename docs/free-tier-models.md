# Running real models for $0

Backstop does not depend on a paid model API. One adapter speaks the
OpenAI-compatible chat-completions protocol to whichever provider is
configured; the contracts, the harness and the UI do not change.

| Provider | Cost | How to enable | What it is good for |
|---|---|---|---|
| **Ollama (local)** | $0, offline, nothing leaves the machine | install Ollama, `ollama pull qwen2.5:7b-instruct` (fits a 6 GB GPU) | the default live path; the honest "no API spend" baseline; the demo's recorded cassettes |
| **Groq** | free tier | key from console.groq.com → `GROQ_API_KEY` | Llama 3.3 70B (≈100K tokens/day: one 20-transcript run + judge) and Llama 3.1 8B (≈500K tokens/day: a full run); very fast |
| **Google AI Studio** | free tier | key from aistudio.google.com → `GEMINI_API_KEY` | Gemini 2.5 Flash (≈250 requests/day) and Flash-Lite (≈1000/day, a good cheap judge) |
| **OpenRouter** | free `:free` models | key from openrouter.ai → `OPENROUTER_API_KEY` | ≈50 requests/day without credits — samples only |
| Anthropic | paid | `ANTHROPIC_API_KEY` | not needed for anything here |

Limits are the providers' published free-tier numbers at the time of writing;
the adapter paces itself to them (`harness/providers.py`) and retries 429s
with backoff. They change — check the provider's page.

## Recipe: record once, replay forever

```bash
backstop providers                                   # what is configured
backstop record --model ollama/qwen2.5:7b-instruct --prompt 2 --rule-date 2026-10-01 --trigger MODEL
backstop record --model ollama/qwen2.5:3b-instruct --prompt 2 --rule-date 2026-10-01 --trigger MODEL
backstop record --model ollama/llama3.1:8b          --prompt 2 --rule-date 2026-10-01 --trigger MODEL
# the "judge has the disease it diagnoses" answer: the small model's notes, judged by the larger one
backstop record --model ollama/qwen2.5:3b-instruct --judge-model ollama/qwen2.5:7b-instruct --trigger MODEL
backstop demo                                        # replays every recorded set, offline
```

Each `record` runs the model live through the **cassette** adapter and writes
one JSON file per transcript (and per judge call) under
`fixtures/cassettes/<prompt_hash>/<model>/` — `T017.generate.json`,
`T017.judge.json`, `canary_canary-good-1.judge.json`, and `T017.judge@<judge>.json`
when the judge is another model. The next run with the same inputs replays
the cassettes — no GPU, no network, identical results. The UI shows
`CASSETTE` on those runs; latency is the recorded value. The recorded token counts
were set to null after the name substitution (they were measured on the original
names; `fixtures/cassettes/name-substitution.json`, pass 4), so a replay reports none.
`record` is idempotent on the run key: to re-record, delete the run (or the
database) first.

## What the adapter does with a small model's answer

Small local models do not always follow a nested tool schema. The adapter
gives every model the same fair chance and never repairs an answer:

1. a forced tool call (`tool_choice`), when the model supports tools;
2. if the server ignored `tool_choice`, returned unparseable arguments, or
   the chat template flattened the nested schema into one shallow object
   (Ollama's Qwen 2.5 template does this every time), one JSON-mode attempt
   with the schema in the system prompt;
3. after two consecutive tool-mode misses, JSON mode only for the rest of the
   run — so the run does not pay for a doomed attempt on every transcript.

Whatever comes back is validated by `C-SCHEMA-01`; a flat or invalid object
fails there, on the record, as the model's own defect. Both attempts' tokens
are counted (`usage.attempts` on every output, shown on the transcript page).

The judge can live at another provider (`--judge-model gemini/…` on a Groq
run): it gets its own client, key and pacing.

On a hosted free tier, spare the quota:

```bash
backstop record --model groq/llama-3.3-70b-versatile --prompt 2 --limit 20 --judge-n 3 --judge-model groq/llama-3.1-8b-instant
backstop record --model gemini/gemini-2.5-flash --prompt 2 --limit 30 --judge-n 3 --judge-model gemini/gemini-2.5-flash-lite
```

`--limit` caps transcripts, `--judge-n` lowers the judge's N (the canary
still runs), `--judge-model` moves the advisory judge to a cheaper model.
Every run records which judge it used and how many times.

## Measured on this laptop (prompt v2 · rules as of 2026-10-01 · 60 synthetic calls)

Recorded 2026-09-22 on an RTX 3060 through Ollama; replayed by `backstop demo`.
Cells are failing contract results out of 60 (FLAG for `C-SUP-01` and
`J-COACH-01`); "schema" failures make the remaining contracts report ERROR for
that call, which opens no tasks. The span and figure columns are scored by the
contracts as hardened after the December 2026 red-team audit
([RED-TEAM.md](RED-TEAM.md)): a span must now be content, not a timestamp or a
filler phrase, and must carry its claim's key term; any figure, not only a dollar
amount, must appear in the source in the same role. The first contract's span count
is in brackets. The recorded outputs did not change. The token totals this table once
gave are withdrawn: they were measured on the original names, so they are not
published, and the recordings no longer carry the per-call counts. Latency and
every contract count are unchanged.

| Model | Gate | Schema | Spans not evidence (was) | Figures not in source | TPMO judgment | SOA judgment | Superlatives | Judge flags | Tokens in / out (withdrawn) | Wall clock per call | Recording time | Judge canary (self-judged) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Qwen2.5 7B | RED | 0 | 13 (3) | 3 | **20** (18 over-restrictive, 2 missed) | 0 | 3 | 2 | — | 17.6 s | 18 min | drift — 2 of 6 notes out of band |
| Qwen2.5 3B | RED | 2 | 53 (4) | 4 | 4 | 0 | 0 | 1 | — | 8.5 s | 9 min | drift — 1 of 6 |
| Llama 3.1 8B | RED | **15** | 24 (3) | 1 | 9 | 3 | 6 | 0 | — | 52.5 s | 55 min | stable |
| Qwen2.5 3B, judged by 7B | RED | 2 | 53 (4) | 4 | 4 | 0 | 0 | 0 | — (judge only) | — | 37 s | drift — 2 of 6 |
| Qwen2.5 7B, **prompt v3** | RED | 0 | 7 (1) | 3 | **5** (2 over-restrictive, 3 missed) | 1 | 3 | 3 | — | 17.8 s | 19 min | drift — 1 of 6 |

What the numbers say, and what they do not:

- **The 7B contradicts its own extraction.** In 18 calls its own extracted
  times put the disclaimer before the benefits (T001: 25 s and 112 s), yet it
  marked the disclaimer non-compliant. Its benefits times were wrong as well
  (T001's transcript says 131 s). `C-TPMO-01` catches it because the verdict is
  compared with ground truth under the rule in force, not with the model's own
  explanation.
- **Prompt v3 spells the comparison out** (it rewrites one rule line of v2;
  same rule versions): wrong judgments drop 20 → 5 and 32 cells pass that did
  not (17 `C-TPMO-01`, 11 `C-SPAN-01`, 2 `C-FACT-01`, 2 `J-COACH-01`) — but 13
  fail that passed before (21 and 6 under the contracts as first written).
  Among them: two disclaimer verdicts and one SOA verdict (the
  model now writes `"40s < 25s -> compliant"` on two calls and `"25s < 117s
  -> non-compliant"` on another), plus three coaching notes the judge flags
  that it did not before. Runs → Compare shows all of it because both runs exist;
  that is the PROMPT trigger, measured.
- **The v3 result is in-sample.** v3 was written after reading the 7B's v2
  failures on the same 60 development calls (T001–T060). A held-out draw
  (H001–H060: same generator and scenario mix, seed 2027, not used while
  writing prompts) was recorded afterwards. It tests overfitting to specific
  calls, not robustness beyond the generator: both sets come from the same
  generator.

  **Held-out result (recorded 2026-09-23, same 7B, same rules):** on the 60
  held-out calls, v2 got **5** disclaimer judgments wrong (4 missed violations,
  1 false flag) and v3 got **22** wrong (14 false flags that repeat the
  reversed comparison, e.g. "25s < 142s -> non-compliant", plus 8 missed
  violations), and 2 v3 outputs failed the schema. **On the held-out calls
  v3 is significantly worse** on this check (McNemar p = 3.8 × 10⁻⁶). v2's own
  error rate also differs between the two draws (20 of 60 vs 5 of 60, Fisher
  p = 0.0013). The adapter requests temperature 0 (the recordings do
  not store the setting), so the model most likely handles the two draws differently
  rather than sampling noisily; that explains the reversal as
  much as overfitting does, and 60 calls a side cannot rank these two prompts. On this evidence
  neither prompt ships, and the deterministic contract, not the
  model's own explanation, is what caught it. Both held-out runs replay in
  the demo (Runs → "Held-out check").
- **The 3B's defects are grounding defects**: `soa_span: "00:02:17"` (a
  timestamp instead of a quote), "Signing the Scope of Appointment to your
  email" (a paraphrase). `C-SPAN-01` fails them because the span is not a
  verbatim substring of the transcript.
- **Llama 3.1 8B returned the JSON schema itself instead of an instance** in
  12 of 60 calls; two more outputs omitted `product_line` and one listed a
  superlative with no text. The 3B's two schema failures omitted the required
  `appointment_scheduled` boolean (one of them also put a customer's surname
  into `pii_detected`, where only types belong). The schema contract fails
  those calls; nothing downstream guesses.
- **Judge canary.** The 3B judging itself puts one canary note outside its
  band; the 7B judging the 3B's notes puts two outside. Read that with its
  limits: six notes, N=5 each at temperature 1.0 on a 1–5 scale, judged with
  an empty transcript, against author-set bands 1.2–1.6 wide. The SE of a
  5-sample mean is about 0.2–0.45, so only shifts of roughly 1 point
  register. It checks calibration against bands set once; it does not track
  drift over time.
- These are three small local models on a laptop, under a prompt written for
  a frontier model. They say nothing about a production model's base rates.
  They say a great deal about whether the harness measures what it claims to.

## Why this matters

- The **MODEL trigger** becomes real: local 7B vs local 3B vs Llama 8B —
  measured grounding defects, not a declared profile.
- **Vendor independence is designed in and shown locally**: the same
  contract set and corpus ran on three local models through one adapter; the
  hosted free tiers are wired and mock-tested, but no hosted run was recorded.
- **Cost is measured on live runs**: token usage comes from the provider (a
  replayed recording carries none; see above); local runs
  report "$0 — local GPU" and hosted free tiers report "$0 — rate-limited",
  with the projection note that production volume needs a paid tier or a
  local host.
- **Nothing private leaves the laptop** on the local path — the same posture
  the agency would want for real transcripts.
