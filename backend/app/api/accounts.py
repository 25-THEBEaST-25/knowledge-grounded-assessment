"""Individual accounts: login, logout, the current user and password changes (PR 1 of the accounts milestone).

These routes do not open any other endpoint: the assessment workflow still accepts only the role keys until PR 3/5.
Session cookie: HttpOnly, SameSite=Lax, Path=/; Secure with the __Host- prefix unless SESSION_COOKIE_SECURE=false
(local development over plain HTTP). Every request that changes something must also carry X-CSRF-Token, and a
request whose Origin is not one of CORS_ORIGINS is refused."""
import hmac
import logging
import os

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.api import login_throttle
from backend.app.db import models as m
from backend.app.db.session import get_db
from backend.app.services import audit, passwords, sessions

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
    return {o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",") if o.strip()}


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


class LoginIn(BaseModel):
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=4 * passwords.MAX_LENGTH)


class PasswordChangeIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=4 * passwords.MAX_LENGTH)
    new_password: str = Field(min_length=1, max_length=4 * passwords.MAX_LENGTH)


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    refuse_cross_site(request)
    email, address = normalize_email(body.email), _address(request)
    wait = login_throttle.wait_seconds(address, email)
    if wait:
        raise HTTPException(429, f"Too many wrong passwords. Try again in {wait} seconds.",
                            headers={"Retry-After": str(wait)})
    user = db.query(m.User).filter_by(email=email).first()
    # Always one full Argon2id check, so the answer time does not tell whether the email has an account.
    ok = passwords.verify(user.password_hash if user else None, body.password)
    if not ok or not user.is_active:
        login_throttle.failed(address, email)
        logger.info("Failed login from %s", address)
        raise HTTPException(401, WRONG_LOGIN)
    login_throttle.succeeded(address, email)

    old = sessions.resolve(db, request.cookies.get(cookie_name()))
    if old is not None:  # a new token at every login: a cookie planted before login is worth nothing after it
        sessions.revoke(db, old.session)
    if passwords.needs_rehash(user.password_hash):
        user.password_hash = passwords.hash_password(body.password)
    user.last_login_at = sessions.now()
    token = sessions.create(db, user, request.headers.get("user-agent", ""))
    audit.log(db, user.name, "auth.login", "user", user.id, {})
    db.commit()
    _set_cookie(response, token)
    cur = sessions.resolve(db, token)
    return _view(db, cur)


@router.post("/logout")
def logout(response: Response, db: Session = Depends(get_db), cur: sessions.Current = Depends(current_for_change)):
    sessions.revoke(db, cur.session)
    audit.log(db, cur.user.name, "auth.logout", "user", cur.user.id, {})
    db.commit()
    _clear_cookie(response)
    return {"ok": True}


@router.get("/me")
def me(db: Session = Depends(get_db), cur: sessions.Current = Depends(current)):
    return _view(db, cur)


@router.post("/password")
def change_password(body: PasswordChangeIn, request: Request, db: Session = Depends(get_db),
                    cur: sessions.Current = Depends(current_for_change)):
    user, address = cur.user, _address(request)
    wait = login_throttle.wait_seconds(address, user.email, trust=False)
    if wait:
        raise HTTPException(429, f"Too many wrong passwords. Try again in {wait} seconds.",
                            headers={"Retry-After": str(wait)})
    if not passwords.verify(user.password_hash, body.current_password):
        login_throttle.failed(address, user.email)
        raise HTTPException(403, "The current password is wrong.")
    if passwords.normalize(body.new_password) == passwords.normalize(body.current_password):
        raise HTTPException(422, "Choose a password different from the current one.")
    try:
        passwords.check_policy(body.new_password, email=user.email, name=user.name)
    except passwords.PasswordPolicyError as exc:
        raise HTTPException(422, str(exc))
    user.password_hash = passwords.hash_password(body.new_password)
    user.password_changed_at = sessions.now()
    revoked = sessions.revoke_all(db, user.id, keep=cur.session.id)
    audit.log(db, user.name, "auth.password_changed", "user", user.id, {"other_sessions_ended": revoked})
    db.commit()
    return {"ok": True, "other_sessions_ended": revoked}
