"""Minimal role auth via per-role API keys from the environment (FACULTY_API_KEY / STUDENT_API_KEY).
This is NOT a full identity system (no per-user accounts/sessions): reviewer identity comes from the
X-Reviewer header and student identity from X-Student-Roll. Replace with the college SSO for real use."""
import hmac
import logging
import os
import re
from difflib import SequenceMatcher
from functools import lru_cache

from fastapi import Header, HTTPException, Request

from backend.app.api import auth_throttle

logger = logging.getLogger(__name__)

FACULTY, STUDENT = "FACULTY_API_KEY", "STUDENT_API_KEY"
MIN_KEY_LENGTH = 32
# Long enough not to turn up by chance in a random key.
GUESSABLE_WORDS = ("change-me", "changeme", "faculty", "student", "teacher", "admin", "password", "secret", "snaptix",
                   "example", "placeholder", "qwerty")


def _key(name: str) -> str:
    return os.getenv(name, "").strip()


def _weakness(key: str) -> str | None:
    """Why a key is refused. Never quotes the key: this text is logged."""
    low = key.lower()
    if not key:
        return "is not set"
    if any(word in low for word in GUESSABLE_WORDS):
        return "contains a guessable word"
    if len(key) < MIN_KEY_LENGTH:
        return f"is shorter than {MIN_KEY_LENGTH} characters"
    steps = "".join({-1: "d", 0: "s", 1: "u"}.get(ord(b) - ord(a), ".") for a, b in zip(low, low[1:]))
    if len(set(low)) < 8 or re.search(r"(.{8,}).*\1", low) or re.search(r"d{7}|s{7}|u{7}", steps):
        return "is repetitive or a simple sequence"
    return None


@lru_cache(maxsize=8)
def _problems(faculty_key: str, student_key: str) -> tuple[str, ...]:
    found = [f"{name} {why}" for name, why in ((FACULTY, _weakness(faculty_key)), (STUDENT, _weakness(student_key))) if why]
    a, b = faculty_key.lower(), student_key.lower()
    if a and a == b:
        found.append("the two keys are identical")
    elif SequenceMatcher(None, a, b, autojunk=False).find_longest_match().size >= 12:
        found.append("the two keys are similar, so one can be guessed from the other")
    return tuple(found)


def configuration_problems() -> tuple[str, ...]:
    return _problems(_key(FACULTY), _key(STUDENT))


def log_configuration_problems() -> None:
    """Called at startup. The server still starts, but every protected endpoint answers 503 until this is fixed."""
    problems = configuration_problems()
    if problems:
        logger.error("Role keys refused: %s. Protected endpoints answer 503. Set two different random values in .env, "
                     "each from: python3 -c \"import secrets; print(secrets.token_urlsafe(32))\" and restart.",
                     "; ".join(problems))


def _matches(name: str, token: str) -> bool:
    key = _key(name)
    return bool(key) and bool(token) and hmac.compare_digest(key.encode(), token.encode())  # str would raise on non-ASCII


def _bearer(authorization: str | None) -> str:
    return authorization[7:].strip() if authorization and authorization.lower().startswith("bearer ") else ""


def _has_role(request: Request, name: str, authorization: str | None) -> bool:
    if configuration_problems():
        raise HTTPException(503, "Auth is not configured: set FACULTY_API_KEY and STUDENT_API_KEY to two different, long "
                                 "random values. The server log says what is wrong.")
    token = _bearer(authorization)
    if not token:
        return False
    is_faculty, is_student = _matches(FACULTY, token), _matches(STUDENT, token)
    valid = is_faculty if name == FACULTY else is_student
    address = request.client.host if request.client else "unknown"
    wait = auth_throttle.check(address, name, valid, guess=not (is_faculty or is_student))
    if wait:
        raise HTTPException(429, f"Too many wrong keys from this network. Try again in {wait} seconds.",
                            headers={"Retry-After": str(wait)})
    return valid


class Actor:
    def __init__(self, role: str, name: str):
        self.role, self.name = role, name


def faculty(request: Request, authorization: str | None = Header(default=None),
            x_reviewer: str = Header(default="faculty")) -> Actor:
    if not _has_role(request, FACULTY, authorization):
        raise HTTPException(401, "Faculty credentials required.")
    return Actor("faculty", x_reviewer.strip()[:100] or "faculty")


def student(request: Request, authorization: str | None = Header(default=None),
            x_student_roll: str = Header(default="")) -> Actor:
    if not _has_role(request, STUDENT, authorization) or not x_student_roll.strip():
        raise HTTPException(401, "Student credentials and X-Student-Roll required.")
    return Actor("student", x_student_roll.strip())
