"""Password hashing (Argon2id) and the password rules.

Rules follow NIST SP 800-63B: length matters, composition rules do not. Passwords are NFKC-normalised first, so the
same password typed on two keyboards that encode an accented letter differently still matches. Error messages never
quote the password: they may be logged."""
import secrets
import threading
import unicodedata
from contextlib import contextmanager

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MIN_LENGTH = 15
MAX_LENGTH = 128  # bounds the hashing work one request can ask for

# Each Argon2id check takes 64 MiB. Without a limit, 40 simultaneous logins (FastAPI's thread pool) used 2.5 GB.
MAX_CONCURRENT = 4  # about 256 MiB at most
WAIT_SECONDS = 0.25  # a check takes about 25 ms, so a real user rarely waits; a flood is turned away quickly
RETRY_AFTER_SECONDS = 2

# Common passwords long enough to pass the length rule. Shorter ones are refused by length already.
COMMON = frozenset({
    "123456789012345", "1234567890123456", "passwordpassword", "password1234567", "qwertyuiopasdfg",
    "qwertyuiopasdfgh", "iloveyouiloveyou", "abcdefghijklmnop", "aaaaaaaaaaaaaaa", "111111111111111",
    "letmeinletmein1", "welcome12345678", "changemechangeme", "snaptixsnaptix1", "administrator123",
})

# argon2-cffi's default is RFC 9106's low-memory profile: Argon2id, 3 passes, 64 MiB, 4 lanes.
_hasher = PasswordHasher()
# A real hash of a password nobody knows: unknown emails are checked against it, so they take as long as known ones.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(32))


class PasswordPolicyError(ValueError):
    pass


class PasswordCheckBusy(RuntimeError):
    """MAX_CONCURRENT checks are already running: answer 503 with Retry-After instead of using more memory."""


_slots = threading.BoundedSemaphore(MAX_CONCURRENT)


@contextmanager
def _slot():
    if not _slots.acquire(timeout=WAIT_SECONDS):
        raise PasswordCheckBusy("Too many password checks at once.")
    try:
        yield
    finally:  # also on an exception inside the check; BoundedSemaphore raises if released twice
        _slots.release()


def normalize(password: str) -> str:
    return unicodedata.normalize("NFKC", password)


def check_policy(password: str, *, email: str = "", name: str = "") -> None:
    pw = normalize(password)
    if len(pw) < MIN_LENGTH:
        raise PasswordPolicyError(f"Use at least {MIN_LENGTH} characters. A few unrelated words work well.")
    if len(pw) > MAX_LENGTH:
        raise PasswordPolicyError(f"Use at most {MAX_LENGTH} characters.")
    low = pw.lower()
    if low in COMMON or len(set(low)) < 5:
        raise PasswordPolicyError("This password is too common or too repetitive.")
    for own in (email.split("@")[0], name):
        own = own.strip().lower()
        if len(own) >= 4 and own in low:
            raise PasswordPolicyError("Do not use your name or email address in your password.")


def hash_password(password: str) -> str:
    """Raises PasswordCheckBusy when MAX_CONCURRENT checks are running."""
    with _slot():
        return _hasher.hash(normalize(password))


def verify(stored_hash: str | None, password: str) -> bool:
    """False for a wrong password, a missing hash or a damaged one. A missing hash is checked against a dummy one, so
    an unknown or password-less account answers as slowly as a real one. Raises PasswordCheckBusy when MAX_CONCURRENT
    checks are running."""
    if len(password) > 4 * MAX_LENGTH:  # never hash an arbitrarily long input
        password = ""
    try:
        with _slot():
            matched = _hasher.verify(stored_hash or _DUMMY_HASH, normalize(password))
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
    return matched and bool(stored_hash)  # the dummy hash never counts as a match


def needs_rehash(stored_hash: str) -> bool:
    return _hasher.check_needs_rehash(stored_hash)
