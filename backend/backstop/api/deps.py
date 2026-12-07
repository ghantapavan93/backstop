"""Request dependencies: DB session, HTTP Basic auth with roles.

The user table is an env-var stub for SSO (see docs/honesty.md, "Not built
(deliberately)"). Denied requests are audit-logged.
"""

from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from sqlalchemy.orm import Session

from backstop.config import Settings, get_settings
from backstop.core import audit
from backstop.db import begin_write, get_session

security = HTTPBasic(realm="backstop", auto_error=False)

# Callers can make us write audit rows, and audit rows can never be deleted. So denials
# are sampled: at most one auth.denied row per key per window, carrying how many attempts
# it stands for. Keys are bounded by configuration, never by what a caller sends:
#   "unknown"            every username that matches no account, together (one key, so
#                        random usernames cannot each earn a permanent row)
#   "user:<name>"        bad password for a configured account
#   "role:<name>:<roles>" a signed-in user refused by a route
# The log line is still emitted on every attempt.
_DENY_WINDOW_SECONDS = 60
UNKNOWN_ACTOR = "unknown-user"
# Compared against when the username is unknown, so response time does not
# reveal which usernames exist.
_DUMMY_PASSWORD = secrets.token_urlsafe(16)


class DenialSampler:
    """At most one audit row per key per `window` seconds; the next row reports the attempts in between."""

    def __init__(self, window: float = _DENY_WINDOW_SECONDS, clock=time.monotonic):
        self.window = window
        self.clock = clock
        self._state: dict[str, tuple[float, int]] = {}  # key -> (time of last row, attempts since)
        self._lock = threading.Lock()

    def admit(self, key: str) -> int | None:
        """Count one attempt. Returns the attempts the row should report when one is due, else None."""
        now = self.clock()
        with self._lock:
            last, pending = self._state.get(key, (None, 0))
            pending += 1
            if last is not None and now - last < self.window:
                self._state[key] = (last, pending)
                return None
            self._state[key] = (now, 0)
            return pending

    def reset(self) -> None:
        with self._lock:
            self._state.clear()


denials = DenialSampler()


@dataclass(frozen=True)
class User:
    name: str
    role: str


def current_user(
    request: Request,
    credentials: Annotated[HTTPBasicCredentials | None, Depends(security)],
    settings: Annotated[Settings, Depends(get_settings)],
    session: Annotated[Session, Depends(get_session)],
) -> User:
    # The SPA sends X-Requested-With; omitting the Basic challenge for it stops
    # browsers from popping their native login dialog over the app's own form.
    from_spa = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    challenge = None if from_spa else {"WWW-Authenticate": "Basic"}
    if credentials is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not authenticated", headers=challenge)
    table = settings.user_table()
    entry = table.get(credentials.username)
    expected = entry[0] if entry is not None else _DUMMY_PASSWORD
    password_ok = secrets.compare_digest(expected.encode(), credentials.password.encode())
    if not (entry is not None and password_ok):
        # A known account is named. An unknown username is never stored, not even hashed:
        # people paste passwords into the username field, and a per-name row would let
        # random names write unbounded permanent rows. All unknown names share one actor.
        known = entry is not None
        attempts = denials.admit(f"user:{credentials.username}" if known else "unknown")
        if attempts is not None:
            begin_write(session)
            audit.record(session, actor=credentials.username[: audit.ACTOR_MAX] if known else UNKNOWN_ACTOR,
                         role="unauthenticated", event_type="auth.denied", entity_type="auth", entity_id="basic",
                         payload={"reason": "bad credentials" if known else "unknown username",
                                  "attempts": attempts, "window_seconds": _DENY_WINDOW_SECONDS})
            session.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid credentials", headers=challenge)
    return User(name=credentials.username, role=entry[1])


def require_role(*roles: str):
    def _dep(user: Annotated[User, Depends(current_user)], session: Annotated[Session, Depends(get_session)]) -> User:
        if user.role not in roles:
            attempts = denials.admit(f"role:{user.name}:{','.join(sorted(roles))}")
            if attempts is not None:
                begin_write(session)
                audit.record(session, actor=user.name, event_type="auth.denied", entity_type="auth",
                             entity_id="role", payload={"required": list(roles), "role": user.role,
                                                        "attempts": attempts, "window_seconds": _DENY_WINDOW_SECONDS})
                session.commit()
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"role '{user.role}' may not do this")
        return user

    # Read by /api/me's consistency test: the permission table must match what routes enforce.
    _dep.required_roles = frozenset(roles)  # type: ignore[attr-defined]
    return _dep


SessionDep = Annotated[Session, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
UserDep = Annotated[User, Depends(current_user)]
