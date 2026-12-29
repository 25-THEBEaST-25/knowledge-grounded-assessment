"""Individual accounts: login, logout, password changes, invitations, registration and administration.

The session made here is the only way into the other routes (api/access.py).
Session cookie: HttpOnly, SameSite=Lax, Path=/; Secure with the __Host- prefix unless SESSION_COOKIE_SECURE=false
(local development over plain HTTP). Every request that changes something must also carry X-CSRF-Token, and a
request whose Origin is not one of CORS_ORIGINS is refused."""
import hmac
import logging
import os
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import Field
from sqlalchemy.orm import Session

from backend.app import origins
from backend.app.api import login_throttle
from backend.app.db import models as m
from backend.app.db.session import get_db
from backend.app.schemas.request_body import RequestBody
from backend.app.services import audit, invitations, mailer, passwords, sessions

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["Accounts"])

CSRF_HEADER = "X-CSRF-Token"
WRONG_LOGIN = "Email or password is wrong."
NOT_LOGGED_IN = "Not logged in, or the session has ended. Log in again."


def cookie_secure() -> bool:
    return os.getenv("SESSION_COOKIE_SECURE", "true").strip().lower() not in ("false", "0", "no")


def cookie_name() -> str:
    # __Host-: the browser accepts it only from a secure origin, for Path=/ and without Domain, so no other site or
    # subdomain can plant or overwrite it.
    return "__Host-snaptix_session" if cookie_secure() else "snaptix_session"


def allowed_origins() -> set[str]:
    return set(origins.allowed())


def normalize_email(email: str) -> str:
    return email.strip().lower()


def _address(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def refuse_cross_site(request: Request) -> None:
    """Browsers send Origin on every cross-origin request and on same-origin POSTs; programs such as curl send none
    and are no CSRF risk."""
    origin = request.headers.get("origin")
    if (origin is not None and origin not in allowed_origins()) or request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "Request from another site refused.")


def current(request: Request, db: Session = Depends(get_db)) -> sessions.Current:
    cur = sessions.resolve(db, request.cookies.get(cookie_name()))
    if cur is None:
        raise HTTPException(401, NOT_LOGGED_IN)
    db.commit()  # last_seen_at
    return cur


def current_for_change(request: Request, cur: sessions.Current = Depends(current)) -> sessions.Current:
    refuse_cross_site(request)
    sent = request.headers.get(CSRF_HEADER, "")
    if not hmac.compare_digest(sent.encode(), cur.csrf.encode()):
        raise HTTPException(403, f"Missing or wrong {CSRF_HEADER} header. Reload the page and try again.")
    return cur


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(cookie_name(), token, max_age=int(sessions.ABSOLUTE.total_seconds()), path="/",
                        httponly=True, secure=cookie_secure(), samesite="lax")


def _clear_cookie(response: Response) -> None:
    response.delete_cookie(cookie_name(), path="/", httponly=True, secure=cookie_secure(), samesite="lax")


def _view(db: Session, cur: sessions.Current) -> dict:
    u = cur.user
    student = db.query(m.Student).filter_by(user_id=u.id).first()
    return {"user": {"id": str(u.id), "name": u.name, "email": u.email, "role": u.role,
                     "roll_no": student.roll_no if student else None},
            "csrf_token": cur.csrf, "session_expires_at": sessions.expires_at(cur.session).isoformat()}


class LoginIn(RequestBody):
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=4 * passwords.MAX_LENGTH)


class PasswordChangeIn(RequestBody):
    current_password: str = Field(min_length=1, max_length=4 * passwords.MAX_LENGTH)
    new_password: str = Field(min_length=1, max_length=4 * passwords.MAX_LENGTH)


def _start_attempt(address: str, account: str, trust: bool = True) -> login_throttle.Attempt:
    try:
        return login_throttle.start(address, account, trust=trust)
    except login_throttle.Throttled as exc:
        raise HTTPException(429, f"Too many wrong passwords. Try again in {exc.wait} seconds.",
                            headers={"Retry-After": str(exc.wait)})


def _busy() -> HTTPException:
    return HTTPException(503, "The server is busy checking other passwords. Try again in a few seconds.",
                         headers={"Retry-After": str(passwords.RETRY_AFTER_SECONDS)})


def _check(attempt: login_throttle.Attempt, stored_hash: str | None, password: str) -> bool:
    """One Argon2id check inside the concurrency limit. Busy: the attempt is uncounted and the client told to retry."""
    try:
        return passwords.verify(stored_hash, password)
    except passwords.PasswordCheckBusy:
        attempt.cancel()
        raise _busy()


def _start_session(db: Session, request: Request, response: Response, user: m.User) -> sessions.Current:
    token = sessions.create(db, user, request.headers.get("user-agent", ""))
    db.flush()
    _set_cookie(response, token)
    return sessions.resolve(db, token)


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    refuse_cross_site(request)
    email, address = normalize_email(body.email), _address(request)
    attempt = _start_attempt(address, email)  # counted before the expensive check
    user = db.query(m.User).filter_by(email=email).first()
    # Always one full Argon2id check, so the answer time does not tell whether the email has an account.
    ok = _check(attempt, user.password_hash if user else None, body.password)
    if not ok or not user.is_active:
        logger.info("Failed login from %s", address)
        raise HTTPException(401, WRONG_LOGIN)
    attempt.succeeded()

    old = sessions.resolve(db, request.cookies.get(cookie_name()))
    if old is not None:  # a new token at every login: a cookie planted before login is worth nothing after it
        sessions.revoke(db, old.session)
    if passwords.needs_rehash(user.password_hash):
        try:
            user.password_hash = passwords.hash_password(body.password)
        except passwords.PasswordCheckBusy:
            pass  # the old hash still works; it is upgraded at a later login
    user.last_login_at = sessions.now()
    sessions.purge_expired(db)
    cur = _start_session(db, request, response, user)
    audit.log(db, user, "auth.login", "user", user.id, {})
    db.commit()
    return _view(db, cur)


@router.post("/logout")
def logout(response: Response, db: Session = Depends(get_db), cur: sessions.Current = Depends(current_for_change)):
    sessions.revoke(db, cur.session)
    audit.log(db, cur.user, "auth.logout", "user", cur.user.id, {})
    db.commit()
    _clear_cookie(response)
    return {"ok": True}


@router.get("/me")
def me(db: Session = Depends(get_db), cur: sessions.Current = Depends(current)):
    return _view(db, cur)


@router.post("/password")
def change_password(body: PasswordChangeIn, request: Request, response: Response, db: Session = Depends(get_db),
                    cur: sessions.Current = Depends(current_for_change)):
    """Ends every session of the user, this one included, and starts a new one: a copy of any earlier cookie, also of
    the one used here, is worthless afterwards. The response carries the new cookie and CSRF token."""
    user, address = cur.user, _address(request)
    attempt = _start_attempt(address, user.email, trust=False)
    if not _check(attempt, user.password_hash, body.current_password):
        raise HTTPException(403, "The current password is wrong.")
    attempt.succeeded()
    if passwords.normalize(body.new_password) == passwords.normalize(body.current_password):
        raise HTTPException(422, "Choose a password different from the current one.")
    try:
        passwords.check_policy(body.new_password, email=user.email, name=user.name)
    except passwords.PasswordPolicyError as exc:
        raise HTTPException(422, str(exc))
    try:
        user.password_hash = passwords.hash_password(body.new_password)
    except passwords.PasswordCheckBusy:
        raise _busy()
    user.password_changed_at = sessions.now()
    ended = sessions.revoke_all(db, user.id)
    new = _start_session(db, request, response, user)
    audit.log(db, user, "auth.password_changed", "user", user.id, {"sessions_ended": ended})
    db.commit()
    return {**_view(db, new), "sessions_ended": ended}


# ---------- invitations, registration, password resets, administration (PR 2) ----------
def require(*roles: str):
    """Session of an active user with one of these roles; 403 for other roles. Reads only."""
    def dependency(cur: sessions.Current = Depends(current)) -> sessions.Current:
        if cur.user.role not in roles:
            raise HTTPException(403, "Your account cannot do this.")
        return cur
    return dependency


def require_for_change(*roles: str):
    """As require(), plus the CSRF token and Origin check, for requests that change something."""
    def dependency(cur: sessions.Current = Depends(current_for_change)) -> sessions.Current:
        if cur.user.role not in roles:
            raise HTTPException(403, "Your account cannot do this.")
        return cur
    return dependency


def _uuid(value: str | None, what: str):
    if value is None:
        return None
    try:
        return uuid.UUID(str(value))
    except ValueError:
        raise HTTPException(404, f"{what} not found.")


def _refusal(exc: Exception) -> HTTPException:
    if isinstance(exc, invitations.InvalidCode):
        return HTTPException(400, invitations.INVALID_CODE)
    if isinstance(exc, (invitations.AccountError, passwords.PasswordPolicyError)):
        return HTTPException(422, str(exc))
    if isinstance(exc, invitations.NotAllowed):
        return HTTPException(403, str(exc))
    if isinstance(exc, invitations.Conflict):
        return HTTPException(409, str(exc))
    if isinstance(exc, LookupError):
        return HTTPException(404, str(exc))
    raise exc


REFUSED = (invitations.InvalidCode, invitations.AccountError, passwords.PasswordPolicyError, invitations.NotAllowed,
           invitations.Conflict, LookupError)


class RegisterIn(RequestBody):
    code: str = Field(min_length=1, max_length=200)
    email: str = Field(min_length=1, max_length=320)
    name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=4 * passwords.MAX_LENGTH)


class ResetIn(RequestBody):
    code: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=1, max_length=4 * passwords.MAX_LENGTH)


class InviteIn(RequestBody):
    role: str = Field(min_length=1, max_length=20)
    roll_no: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=320)
    assessment_id: str | None = Field(default=None, max_length=64)
    expires_in_hours: int = Field(default=invitations.INVITE_HOURS_DEFAULT, ge=1, le=invitations.INVITE_HOURS_MAX)


def _code_attempt(request: Request, code: str, run):
    """Registration and password resets: counted like wrong passwords, so codes cannot be tried quickly. The limit is
    per address and per code, never one shared counter: ten wrong codes must not block everyone's registration. An
    attempt with a valid code that fails for another reason (weak password, email taken, busy server) is not counted."""
    refuse_cross_site(request)
    attempt = _start_attempt(_address(request), "code:" + invitations.code_hash(code)[:32])
    try:
        result = run()
    except invitations.InvalidCode as exc:
        raise _refusal(exc)
    except passwords.PasswordCheckBusy:
        attempt.cancel()
        raise _busy()
    except REFUSED as exc:
        attempt.cancel()
        raise _refusal(exc)
    attempt.cancel()
    return result


@router.post("/register")
def register(body: RegisterIn, request: Request, response: Response, db: Session = Depends(get_db)):
    """Create an account with an invitation code and log in. The role and roll number come from the invitation."""
    try:
        user = _code_attempt(request, body.code, lambda: invitations.register(
            db, code=body.code, email=body.email, name=body.name, password=body.password))
    except HTTPException:
        db.rollback()
        raise
    login_throttle.trust(_address(request), user.email)  # the next login from here is not limited per account
    user.last_login_at = sessions.now()
    cur = _start_session(db, request, response, user)
    db.commit()
    return _view(db, cur)


@router.post("/reset-password")
def reset_password(body: ResetIn, request: Request, db: Session = Depends(get_db)):
    """Set a new password with an admin-issued reset code. Every session of the account ends; log in again."""
    try:
        _code_attempt(request, body.code,
                      lambda: invitations.use_reset(db, code=body.code, new_password=body.new_password))
    except HTTPException:
        db.rollback()
        raise
    db.commit()
    return {"ok": True}


@router.post("/invites", status_code=201)
def create_invite(body: InviteIn, db: Session = Depends(get_db),
                  cur: sessions.Current = Depends(require_for_change("admin", "faculty"))):
    """Returns the code once. Only its hash is stored: if it is lost, revoke the invitation and create a new one."""
    try:
        inv, code = invitations.create_invite(db, cur.user, role=body.role, roll_no=body.roll_no, email=body.email,
                                              assessment_id=_uuid(body.assessment_id, "Assessment"),
                                              hours=body.expires_in_hours)
    except REFUSED as exc:
        db.rollback()
        raise _refusal(exc)
    db.commit()
    delivery = _deliver(db, cur.user, "invite", inv.id, inv.email,
                        lambda: mailer.send_invitation(inv.email, code, inv.role, body.expires_in_hours))
    return {**invitations.invite_view(inv), "code": code, "delivery": delivery}


def _deliver(db: Session, actor: m.User, entity: str, entity_id, to: str | None, send) -> str:
    """Email a code when SMTP is configured and there is an address: emailed | failed | not_configured | no_email.
    The code is returned to the creator whatever happens, and it is never logged or audited."""
    if not to:
        return "no_email"
    if not mailer.configured():
        return "not_configured"
    try:
        send()
        outcome = "emailed"
    except mailer.MailError:
        outcome = "failed"
    audit.log(db, actor, f"{entity}.email_{outcome}", entity, entity_id, {})
    db.commit()
    return outcome


@router.get("/invites")
def list_invites(db: Session = Depends(get_db), cur: sessions.Current = Depends(require("admin", "faculty"))):
    """Admins see every invitation, faculty their own. Codes are never shown again."""
    q = db.query(m.Invite).order_by(m.Invite.created_at.desc())
    if cur.user.role != "admin":
        q = q.filter_by(created_by=cur.user.id)
    return [invitations.invite_view(i) for i in q.limit(500)]


@router.post("/invites/{invite_id}/revoke")
def revoke_invite(invite_id: str, db: Session = Depends(get_db),
                  cur: sessions.Current = Depends(require_for_change("admin", "faculty"))):
    try:
        inv = invitations.revoke_invite(db, cur.user, _uuid(invite_id, "Invitation"))
    except REFUSED as exc:
        db.rollback()
        raise _refusal(exc)
    db.commit()
    return invitations.invite_view(inv)


@router.get("/admin/users")
def list_users(db: Session = Depends(get_db), cur: sessions.Current = Depends(require("admin"))):
    users = db.query(m.User).order_by(m.User.created_at).limit(5000).all()
    audit.log(db, cur.user, "admin.users_listed", "user", cur.user.id, {"count": len(users)})
    db.commit()
    return [invitations.user_view(db, u) for u in users]


def _admin_user_change(user_id: str, db: Session, cur: sessions.Current, change):
    try:
        out = change(_uuid(user_id, "User"))
    except REFUSED as exc:
        db.rollback()
        raise _refusal(exc)
    db.commit()
    return out


@router.post("/admin/users/{user_id}/deactivate")
def deactivate_user(user_id: str, db: Session = Depends(get_db),
                    cur: sessions.Current = Depends(require_for_change("admin"))):
    """Every session of the account ends at once; reactivating does not bring them back."""
    return _admin_user_change(user_id, db, cur, lambda uid: invitations.user_view(
        db, invitations.set_active(db, cur.user, uid, False)))


@router.post("/admin/users/{user_id}/activate")
def activate_user(user_id: str, db: Session = Depends(get_db),
                  cur: sessions.Current = Depends(require_for_change("admin"))):
    return _admin_user_change(user_id, db, cur, lambda uid: invitations.user_view(
        db, invitations.set_active(db, cur.user, uid, True)))


@router.post("/admin/users/{user_id}/reset-code", status_code=201)
def create_reset_code(user_id: str, db: Session = Depends(get_db),
                      cur: sessions.Current = Depends(require_for_change("admin"))):
    """A single-use code, valid 24 hours, for someone who has forgotten their password. Shown once; any earlier open
    code for the account is revoked."""
    def change(uid):
        reset, code = invitations.create_reset(db, cur.user, uid)
        return {"user_id": str(uid), "code": code, "expires_at": sessions._aware(reset.expires_at).isoformat()}
    out = _admin_user_change(user_id, db, cur, change)
    user = db.get(m.User, uuid.UUID(out["user_id"]))
    out["delivery"] = _deliver(db, cur.user, "password_reset", user.id, user.email,
                               lambda: mailer.send_reset(user.email, out["code"]))
    return out
