"""Who may do what — the table behind GET /api/me.

Every row is derived from, or tested against, the code that enforces it:

* review-task decisions come from `state_machine` (DECIDER_ROLES, REPUBLISH_ROLES,
  and the fact that anyone may pick a task up);
* write endpoints list the (method, path) they guard; a test walks the app's
  routes and fails if any `require_role(...)` disagrees with this table or is
  missing from it;
* "open stale-artifact tasks" is OPEN_STALE_TASK_ROLES, which `api/rules.py`
  passes to require_role on POST /api/rules/{code}/impact/evaluate.

Nothing here grants anything: it describes. Enforcement stays where it is.
"""

from __future__ import annotations

from dataclasses import dataclass

from backstop.config import VALID_ROLES
from backstop.core import state_machine as sm
from backstop.harness.corpus import HOLDOUT_PREFIX

ROLE_ORDER = ("analyst", "engineer", "admin")
assert set(ROLE_ORDER) == VALID_ROLES

# The roles every engineer/admin-only endpoint names in require_role(...).
OPERATOR_ROLES = frozenset({"engineer", "admin"})
# Governance: who has access, which rule corpus is adopted, and anchoring the audit trail.
ADMIN_ROLES = frozenset({"admin"})
EVERYONE = frozenset(VALID_ROLES)
# Who may open STALE_ASSET tasks from a rule's impact (api/rules.py guards the endpoint with it).
OPEN_STALE_TASK_ROLES = OPERATOR_ROLES
# Who may read a held-out call's text, labels, model output or per-call evidence. The held-out
# calls test whether a prompt change generalises, so the people who write and review prompts
# do not read them; everyone sees their aggregate results. Every route that can return a
# call's text, labels, model output or evidence enforces it through withhold_held_out:
# api/runs.py, api/ops.py (run export), api/review.py (test cases) and core/evidence.py.
HELD_OUT_READER_ROLES = ADMIN_ROLES
HELD_OUT_RESTRICTED = (
    "Held-out calls are restricted to admins, so they stay out of prompt writing. "
    "Their aggregate results are on the run and compare pages."
)


def is_held_out(code: str, synthetic: bool) -> bool:
    """A call from the held-out draw (H001-H060). Ingested calls are never held out."""
    return synthetic and code.startswith(HOLDOUT_PREFIX)


def may_read_held_out(role: str) -> bool:
    return role in HELD_OUT_READER_ROLES


def withhold_held_out(role: str, code: str, synthetic: bool) -> bool:
    """True when this role must not see the detail of this call (it is held out and the role
    is not a reader). Outcomes and aggregates stay visible; text, labels and evidence do not."""
    return is_held_out(code, synthetic) and not may_read_held_out(role)


RESTRICTED_EVIDENCE = {"restricted": HELD_OUT_RESTRICTED}

ROLE_INFO: dict[str, tuple[str, str]] = {
    "analyst": (
        "QA Compliance Analyst",
        "Reads everything except the held-out calls' detail and decides review tasks (verify, dismiss, "
        "uphold, override). Does not start runs or scans, change rules, republish artifacts or approve "
        "test cases.",
    ),
    "engineer": (
        "AI Enablement Engineer",
        "Everything an analyst can do, plus starting runs and scans, proposing rule versions, ingesting "
        "transcripts, republishing artifacts and approving test cases someone else created.",
    ),
    "admin": (
        "Administrator",
        "Governs the platform: everything an engineer can do, plus the access review (who can do what, "
        "default passwords, denied attempts), adopting the rule corpus into the running system, reading "
        "the held-out calls, and taking audit checkpoints kept outside the database. Accounts come from BACKSTOP_USERS, a stand-in for SSO.",
    ),
}


@dataclass(frozen=True)
class Action:
    action: str
    label: str
    roles: frozenset[str]
    rule: str  # extra condition, in words a reviewer can check ("" when the role is the whole rule)
    endpoints: tuple[tuple[str, str], ...] = ()  # (METHOD, path) guarded by require_role


def _pick_up_roles() -> frozenset[str]:
    return frozenset(r for r in VALID_ROLES if sm.IN_REVIEW in sm.allowed_for_role("STALE_ASSET", sm.OPEN, r))


ACTIONS: tuple[Action, ...] = (
    Action("view", "View rules, artifacts, runs, the review queue and the audit log", EVERYONE, ""),
    Action("read_held_out", "Read held-out calls: transcript, labels, model output and per-call evidence",
           HELD_OUT_READER_ROLES, "everyone sees their aggregate results; the detail stays out of prompt writing"),
    Action("pick_up_tasks", "Pick up a review task (open → in review)", _pick_up_roles(),
           "the review state machine lets anyone start a review"),
    Action("decide_tasks", "Decide review tasks (verify, dismiss, uphold, override)", frozenset(sm.DECIDER_ROLES),
           "dismiss, uphold and override need a reason code"),
    Action("republish", "Mark a verified stale artifact as republished", frozenset(sm.REPUBLISH_ROLES),
           "the task must be verified first"),
    Action("approve_test_cases", "Approve a test case (a different person from its creator)", OPERATOR_ROLES,
           "never one you created yourself: two-person rule",
           (("POST", "/api/test-cases/{case_id}/approve"),)),
    Action("start_runs", "Start a harness run", OPERATOR_ROLES, "", (("POST", "/api/runs"),)),
    Action("start_scans", "Scan the artifact inventory", OPERATOR_ROLES, "", (("POST", "/api/scans"),)),
    Action("check_rule_sources", "Check the regulators' source pages for changed text", OPERATOR_ROLES, "",
           (("POST", "/api/sources/check"),)),
    Action("propose_rule_versions", "Propose a new rule version (what-if)", OPERATOR_ROLES, "",
           (("POST", "/api/rules/{code}/versions"),)),
    Action("reload_rules", "Adopt the rule corpus from git into the running system", ADMIN_ROLES,
           "it changes what every later run is checked against: engineers propose versions, an admin adopts",
           (("POST", "/api/rules/reload"),)),
    Action("review_access", "Review access: accounts, roles, default passwords, denied attempts", ADMIN_ROLES,
           "every review is itself audit-logged",
           (("GET", "/api/admin/access"),)),
    Action("checkpoint_audit", "Take an audit checkpoint to keep outside the database", ADMIN_ROLES,
           "refused while the chain is broken; anyone can later verify a checkpoint",
           (("GET", "/api/admin/audit-checkpoints"), ("POST", "/api/admin/audit-checkpoints"))),
    Action("ingest_transcripts", "Ingest transcripts from an export file", OPERATOR_ROLES, "",
           (("POST", "/api/ingest/transcripts"),)),
    Action("open_stale_tasks", "Open stale-artifact review tasks from a rule's impact", OPEN_STALE_TASK_ROLES,
           "reading the impact never opens tasks, for any role",
           (("POST", "/api/rules/{code}/impact/evaluate"),)),
    Action("export_evidence", "Export evidence bundles and run results", EVERYONE,
           "every export is audit-logged"),
    Action("use_sandbox", "Check pasted text in the sandbox", EVERYONE,
           "rate-limited per user; nothing pasted is stored"),
)


def _names(roles: frozenset[str]) -> str:
    ordered = [r for r in ROLE_ORDER if r in roles]
    if set(ordered) == VALID_ROLES:
        return "any signed-in role"
    return " or ".join(ordered)


def permissions_for(role: str) -> list[dict]:
    out = []
    for a in ACTIONS:
        allowed = role in a.roles
        who = _names(a.roles)
        if allowed:
            why = f"Allowed for {who}" + (f"; {a.rule}" if a.rule else "") + "."
        else:
            why = f"Not allowed: only {who} may do this" + (f" ({a.rule})" if a.rule else "") + "."
        out.append({"action": a.action, "label": a.label, "allowed": allowed, "why": why})
    return out


def roles_overview() -> list[dict]:
    return [
        {"role": r, "label": ROLE_INFO[r][0], "description": ROLE_INFO[r][1],
         "can": [a.action for a in ACTIONS if r in a.roles]}
        for r in ROLE_ORDER
    ]


def me(name: str, role: str) -> dict:
    label, description = ROLE_INFO[role]
    return {"name": name, "role": role, "role_label": label, "role_description": description,
            "permissions": permissions_for(role), "roles": roles_overview()}
