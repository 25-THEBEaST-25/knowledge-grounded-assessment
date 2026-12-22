"""Database-backed login sessions.

The cookie carries a random 256-bit token. The database keeps only its SHA-256, so neither a database copy nor a backup
can be replayed as a login. A session ends after IDLE of inactivity, at expires_at whatever the activity, at logout, when
its user is deactivated, and (all but the current one) when the password changes.

The CSRF token is an HMAC of the session token: the server can recompute it on every request without storing it, and
nobody can derive it without the cookie, which scripts cannot read (HttpOnly)."""
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, update
from sqlalchemy.orm import Session

from backend.app.db import models as m

IDLE = timedelta(hours=2)
ABSOLUTE = timedelta(hours=12)
TOUCH_EVERY = timedelta(minutes=1)  # last_seen_at is written at most this often, not on every request
KEEP_ENDED = timedelta(days=7)  # ended sessions stay this long for reference, then are deleted at a login


def now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    """SQLite returns naive datetimes for timezone-aware columns; they were stored as UTC."""
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def csrf_token(token: str) -> str:
    return hmac.new(token.encode(), b"snaptix-csrf-v1", hashlib.sha256).hexdigest()


@dataclass
class Current:
    user: m.User
    session: m.UserSession
    token: str

    @property
    def csrf(self) -> str:
        return csrf_token(self.token)


def create(db: Session, user: m.User, user_agent: str = "") -> str:
    """Start a session and return its token, to be set as the cookie. Never stored or logged in clear."""
    token = secrets.token_urlsafe(32)
    at = now()
    db.add(m.UserSession(user_id=user.id, token_hash=token_hash(token), created_at=at, last_seen_at=at,
                         expires_at=at + ABSOLUTE, user_agent=(user_agent or "")[:200]))
    return token


def expires_at(session: m.UserSession) -> datetime:
    """When this session ends if nothing else happens: idle limit or absolute limit, whichever comes first."""
    return min(_aware(session.last_seen_at) + IDLE, _aware(session.expires_at))


def resolve(db: Session, token: str | None) -> Current | None:
    """The live session and active user for a cookie value, or None. Refreshes last_seen_at (committed by caller)."""
    if not token or len(token) > 200:
        return None
    s = db.query(m.UserSession).filter_by(token_hash=token_hash(token)).first()
    at = now()
    if s is None or s.revoked_at is not None or at >= expires_at(s):
        return None
    user = db.get(m.User, s.user_id)
    if user is None or not user.is_active:
        return None
    if at - _aware(s.last_seen_at) >= TOUCH_EVERY:
        s.last_seen_at = at
    return Current(user=user, session=s, token=token)


def revoke(db: Session, session: m.UserSession) -> None:
    if session.revoked_at is None:
        session.revoked_at = now()


def revoke_all(db: Session, user_id, keep=None) -> int:
    """Revoke every live session of a user except `keep` (a session id). Returns how many were revoked."""
    q = update(m.UserSession).where(m.UserSession.user_id == user_id, m.UserSession.revoked_at.is_(None))
    if keep is not None:
        q = q.where(m.UserSession.id != keep)
    return db.execute(q.values(revoked_at=now())).rowcount or 0


def purge_expired(db: Session) -> int:
    """Delete sessions whose absolute end passed more than KEEP_ENDED ago. They can never be used again; logins, logouts
    and password changes stay in the audit log."""
    return db.execute(delete(m.UserSession).where(m.UserSession.expires_at < now() - KEEP_ENDED),
                      execution_options={"synchronize_session": False}).rowcount or 0
