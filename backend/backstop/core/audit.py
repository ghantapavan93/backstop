"""Append-only audit log.

Every state change in Backstop goes through `record`. The catalog below is the
complete vocabulary; the UI filters on it and tests assert on it.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import event, select, text
from sqlalchemy.orm import Session

from backstop.models import AuditEvent, utcnow

ACTOR_MAX = 64  # AuditEvent.actor column width; Postgres rejects longer values.

EVENT_TYPES = {
    "rules.reloaded",
    "rule.version_created",
    "rule.version_closed",
    "rule.version_annotated",
    "rule.proposal_renumbered",
    "contract.version_created",
    "rule.source_checked",
    "export.generated",
    "evidence.exported",
    "ingest.completed",
    "scan.started",
    "scan.completed",
    "artifact.content_changed",
    "artifact.unchanged",
    "artifact.fetch_error",
    "edge.confirmed",
    "edge.proposed",
    "edge.rejected",
    "edge.superseded",
    "edge.restored",
    "staleness.evaluated",
    "task.opened",
    "task.transitioned",
    "task.transition_rejected",
    "run.started",
    "run.completed",
    "run.failed",
    "run.deduplicated",
    "run.egress_refused",
    "test_case.created",
    "test_case.approved",
    "auth.denied",
    "access.reviewed",
    "audit.checkpoint",
    "sandbox.artifact_checked",
    "sandbox.transcript_checked",
}


SYSTEM_ROLE = "system"
# Rows written by `backstop demo` to seed honestly-labelled examples (actors
# "demo-seed:<persona>"). Never a configured user, never a real decision.
DEMO_SEED_ROLE = "demo-seed"
GENESIS = "0" * 64
_CHAIN_KEY = "backstop.audit.last_hash"
_PG_CHAIN_LOCK = 0x42AC_7001  # pg_advisory_xact_lock key serialising chain appends


def role_for(actor: str) -> str:
    """Resolve an actor to its role without inventing anything.

    ``system:<component>`` is automation. ``demo-seed:<persona>`` is an example
    the demo seeded (labelled as such everywhere it shows). A configured username
    maps to its configured role. Anything else (test fixtures, unknown names) is
    "unknown".
    """
    if actor.startswith("system:"):
        return SYSTEM_ROLE
    if actor.startswith("demo-seed:"):
        return DEMO_SEED_ROLE
    from backstop.config import get_settings

    try:
        entry = get_settings().user_table().get(actor)
    except ValueError:
        entry = None
    return entry[1] if entry else "unknown"


def _as_utc(ts: datetime) -> datetime:
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


def row_digest(prev_hash: str, *, ts: datetime, actor: str, actor_role: str, event_type: str,
               entity_type: str, entity_id: str, payload: dict[str, Any], correlation_id: str | None) -> str:
    canonical = json.dumps(
        {"ts": _as_utc(ts).isoformat(timespec="microseconds"), "actor": actor, "actor_role": actor_role,
         "event_type": event_type, "entity_type": entity_type, "entity_id": entity_id, "payload": payload,
         "correlation_id": correlation_id},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str,
    )
    return hashlib.sha256((prev_hash + canonical).encode("utf-8")).hexdigest()


# SQLite has no advisory locks: one process-wide lock serialises chain appends from
# first read of the tip until the transaction ends (commit or rollback).
_SQLITE_CHAIN_LOCK = threading.Lock()
_SQLITE_LOCK_HELD = "backstop.audit.sqlite_lock_held"
_SQLITE_LOCK_TIMEOUT_S = 10


class AuditChainBusy(RuntimeError):
    """Another writer held the SQLite audit-chain lock past the timeout; the API answers 503."""


def _last_hash(session: Session) -> str:
    cached = session.info.get(_CHAIN_KEY)
    if cached is not None:
        return cached
    bind = session.get_bind()
    if bind.dialect.name == "postgresql":
        # Held until this transaction ends, so concurrent writers append in turn
        # instead of forking the chain from the same predecessor.
        session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _PG_CHAIN_LOCK})
    elif bind.dialect.name == "sqlite" and not session.info.get(_SQLITE_LOCK_HELD):
        # Bounded wait: a session that never ends its transaction must not hang every
        # writer. After the timeout the append is refused, never made unlocked: two
        # unlocked writers can read the same tip and fork the chain.
        if not _SQLITE_CHAIN_LOCK.acquire(timeout=_SQLITE_LOCK_TIMEOUT_S):
            logging.getLogger("backstop.audit").warning("audit chain lock not acquired in %ss", _SQLITE_LOCK_TIMEOUT_S)
            raise AuditChainBusy(f"audit chain lock not acquired in {_SQLITE_LOCK_TIMEOUT_S} s")
        session.info[_SQLITE_LOCK_HELD] = True
    last = session.scalar(select(AuditEvent.row_hash).order_by(AuditEvent.id.desc()).limit(1))
    return last or GENESIS


@event.listens_for(Session, "after_commit")
@event.listens_for(Session, "after_rollback")
@event.listens_for(Session, "after_soft_rollback")
def _forget_chain_tip(session: Session, *args) -> None:
    session.info.pop(_CHAIN_KEY, None)
    if session.info.pop(_SQLITE_LOCK_HELD, None):
        _SQLITE_CHAIN_LOCK.release()


def record(
    session: Session,
    *,
    actor: str,
    event_type: str,
    entity_type: str,
    entity_id: str,
    payload: dict[str, Any] | None = None,
    role: str | None = None,
    correlation_id: str | None = None,
) -> AuditEvent:
    if event_type not in EVENT_TYPES:
        raise ValueError(f"unknown audit event type: {event_type}")
    from backstop.logging_setup import request_id_var

    actor = actor[:ACTOR_MAX]
    actor_role = role or role_for(actor)
    if correlation_id is None:
        rid = request_id_var.get()
        correlation_id = None if rid == "-" else rid[:64]
    payload = payload or {}
    ts = utcnow()
    prev_hash = _last_hash(session)
    row_hash = row_digest(prev_hash, ts=ts, actor=actor, actor_role=actor_role, event_type=event_type,
                          entity_type=entity_type, entity_id=entity_id, payload=payload,
                          correlation_id=correlation_id)
    event = AuditEvent(
        ts=ts,
        actor=actor,
        actor_role=actor_role,
        event_type=event_type,
        entity_type=entity_type,
        entity_id=entity_id,
        payload=payload,
        correlation_id=correlation_id,
        prev_hash=prev_hash,
        row_hash=row_hash,
    )
    session.add(event)
    session.info[_CHAIN_KEY] = row_hash
    return event


def verify_chain(session: Session, checkpoint: tuple[int, str] | None = None, *,
                 after: tuple[int, str] | None = None, head: tuple[int, str] | None = None) -> dict[str, Any]:
    """Recompute every row's hash in id order. Reports the first break, if any.

    The chain alone is tamper-evident, not tamper-proof: someone able to drop the
    append-only triggers could rewrite every row and recompute a consistent chain.
    A checkpoint closes that gap. It is (row id, row hash) taken earlier and kept
    outside the database; if the chain no longer contains that exact hash at that
    row, history before the checkpoint was rewritten, and the result is not ok.

    ``after`` = (row id, row hash) of a row already verified: only later rows are
    checked, linking from that hash. ``checked`` then counts the later rows only.

    ``head`` = (row id, row hash) from the head anchor, which the app moves forward
    outside the database after every commit that appends audit rows. A chain that
    links perfectly but no longer contains that row has lost its newest rows: tail
    truncation, which the links alone cannot show.
    """
    expected_prev = after[1] if after else GENESIS
    checked = 0
    tip_id: int | None = after[0] if after else None
    seen_at_checkpoint: str | None = None
    seen_at_head: str | None = None
    rows = select(AuditEvent).order_by(AuditEvent.id)
    if after is not None:
        rows = rows.where(AuditEvent.id > after[0])
    for row in session.scalars(rows).yield_per(500):
        digest = row_digest(row.prev_hash, ts=row.ts, actor=row.actor, actor_role=row.actor_role,
                            event_type=row.event_type, entity_type=row.entity_type, entity_id=row.entity_id,
                            payload=row.payload or {}, correlation_id=row.correlation_id)
        if row.prev_hash != expected_prev or digest != row.row_hash:
            return {"ok": False, "checked": checked, "first_broken_id": row.id,
                    "reason": "prev_hash does not link" if row.prev_hash != expected_prev else "row content changed",
                    "tip": expected_prev, "tip_id": tip_id, "checkpoint": _checkpoint_result(checkpoint, None)}
        if checkpoint is not None and row.id == checkpoint[0]:
            seen_at_checkpoint = row.row_hash
        if head is not None and row.id == head[0]:
            seen_at_head = row.row_hash
        expected_prev = row.row_hash
        tip_id = row.id
        checked += 1
    if head is not None and after is not None and head[0] <= after[0]:
        # The anchored row is inside the prefix verified earlier: read it directly.
        seen_at_head = session.scalar(select(AuditEvent.row_hash).where(AuditEvent.id == head[0]))
    result: dict[str, Any] = {"ok": True, "checked": checked, "first_broken_id": None, "reason": None, "tip": expected_prev,
              "tip_id": tip_id, "checkpoint": _checkpoint_result(checkpoint, seen_at_checkpoint),
              "head_anchor": _head_result(head, seen_at_head)}
    for check in ("checkpoint", "head_anchor"):
        if result[check] is not None and not result[check]["matches"] and result["ok"]:
            result["ok"] = False
            result["reason"] = result[check]["reason"]
    return result


def _checkpoint_result(checkpoint: tuple[int, str] | None, seen: str | None) -> dict[str, Any] | None:
    if checkpoint is None:
        return None
    through_id, tip = checkpoint
    if seen is None:
        reason = f"row {through_id} is missing from the chain: history was removed or rewritten"
    elif seen != tip:
        reason = f"row {through_id} no longer carries the checkpoint hash: history before it was rewritten"
    else:
        reason = None
    return {"through_id": through_id, "tip": tip, "matches": reason is None, "reason": reason}


def _head_result(head: tuple[int, str] | None, seen: str | None) -> dict[str, Any] | None:
    if head is None:
        return None
    head_id, head_hash = head
    if seen is None:
        reason = (f"row {head_id}, the newest row the head anchor recorded, is missing from the chain: "
                  "the newest audit rows were deleted")
    elif seen != head_hash:
        reason = f"row {head_id} no longer carries the hash the head anchor recorded: it was rewritten"
    else:
        reason = None
    return {"through_id": head_id, "tip": head_hash, "matches": reason is None, "reason": reason}


# ---------------------------------------------------------------- head anchor
#
# The chain shows an edited or re-linked row, but not a deleted tail: drop the newest N
# rows and what is left still links. The head anchor is the newest (row id, row hash),
# written OUTSIDE the database after every commit that appends audit rows. Verification
# then requires the chain to still contain that row. It only moves forward, and only
# when the row it last recorded is still there, so a deletion keeps failing verification
# even after new rows are appended (ids continue past a gap on Postgres).
#
# It sits on local disk here: someone with both database and filesystem access can edit
# both. Production would write it to write-once storage (S3 Object Lock).

_ANCHOR_LOCK = threading.Lock()
_PENDING_HEAD = "backstop.audit.pending_head"
log = logging.getLogger("backstop.audit")


def anchor_path(session: Session) -> Path | None:
    """Where this database's head anchor lives; None for an in-memory database.

    BACKSTOP_AUDIT_ANCHOR_PATH names a file, or an existing directory that then holds one
    file per database. Unset: beside a SQLite file, or under .backstop/ in the repo.
    """
    from backstop.config import REPO_ROOT, get_settings

    configured = get_settings().audit_anchor_path
    if configured is not None and not configured.is_dir():
        return configured
    url = session.get_bind().engine.url
    if url.get_backend_name() == "sqlite":
        if not url.database or url.database == ":memory:":
            return None
        db_file = Path(url.database)
        return (configured or db_file.parent) / f"{db_file.name}.audit-head.json"
    digest = hashlib.sha256(url.render_as_string(hide_password=True).encode()).hexdigest()[:16]
    return (configured or REPO_ROOT / ".backstop") / f"audit-head-{digest}.json"


def _read_anchor(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _first_hash(executor: Any) -> str | None:
    """`executor` is a Session or a Connection."""
    return executor.execute(select(AuditEvent.row_hash).order_by(AuditEvent.id).limit(1)).scalar()


def head_anchor(session: Session) -> tuple[int, str] | None:
    """(row id, row hash) the anchor holds for this chain, or None when there is none.

    An anchor written for a different chain (the database was reset, so its first row
    differs) does not apply. An anchor beside an EMPTY audit table does: the log was wiped.
    """
    path = anchor_path(session)
    doc = _read_anchor(path) if path is not None else None
    if not doc:
        return None
    first = _first_hash(session)
    if first is not None and first != doc.get("genesis"):
        return None
    return int(doc["head_id"]), str(doc["head_hash"])


def _advance_anchor(session: Session, head_id: int, head_hash: str) -> None:
    path = anchor_path(session)
    if path is None:
        return
    # Called after commit, when the session can no longer emit SQL: read on a fresh connection.
    with _ANCHOR_LOCK, session.get_bind().engine.connect().execution_options(sqlite_read_only=True) as conn:
        doc = _read_anchor(path)
        genesis = _first_hash(conn)
        if doc and head_id <= int(doc["head_id"]) and doc.get("genesis") == genesis:
            return  # an older commit finishing late; the anchor is already ahead
        if doc and doc.get("genesis") == genesis:
            still_there = conn.execute(
                select(AuditEvent.row_hash).where(AuditEvent.id == int(doc["head_id"]))).scalar()
            if still_there != doc["head_hash"]:
                # The row the anchor recorded is gone or changed. Do not move past the gap:
                # verification keeps reporting it until someone with access investigates.
                log.error("audit head anchor: row %s is missing or changed; not advancing past it", doc["head_id"])
                return
        elif doc:
            log.warning("audit head anchor %s belonged to a different chain (database reset); replacing it", path)
        new = {"genesis": genesis, "head_id": head_id, "head_hash": head_hash,
               "updated_at": utcnow().isoformat(timespec="seconds")}
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(new), encoding="utf-8")
        os.replace(tmp, path)


@event.listens_for(Session, "after_flush")
def _note_appended_rows(session: Session, flush_context) -> None:
    rows = [o for o in session.new if isinstance(o, AuditEvent) and o.id is not None]
    if rows:
        top = max(rows, key=lambda r: r.id)
        pending = session.info.get(_PENDING_HEAD)
        if pending is None or top.id > pending[0]:
            session.info[_PENDING_HEAD] = (top.id, top.row_hash)


@event.listens_for(Session, "after_commit")
def _move_anchor(session: Session) -> None:
    pending = session.info.pop(_PENDING_HEAD, None)
    if pending is None:
        return
    try:
        _advance_anchor(session, *pending)
    except Exception:  # noqa: BLE001 - the commit already happened; never fail it afterwards
        log.exception("could not move the audit head anchor")


@event.listens_for(Session, "after_rollback")
@event.listens_for(Session, "after_soft_rollback")
def _drop_pending_head(session: Session, *args) -> None:
    session.info.pop(_PENDING_HEAD, None)
