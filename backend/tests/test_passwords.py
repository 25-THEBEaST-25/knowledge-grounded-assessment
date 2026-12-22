"""Password hashing and rules, and the login guessing limits."""
import pytest

from backend.app.api import login_throttle
from backend.app.services import passwords
from backend.tests.account_helpers import OTHER_PASSWORD, PASSWORD


def test_hashes_are_argon2id_with_the_rfc_9106_low_memory_parameters():
    h = passwords.hash_password(PASSWORD)
    assert h.startswith("$argon2id$v=19$m=65536,t=3,p=4$")
    assert PASSWORD not in h
    assert passwords.hash_password(PASSWORD) != h  # a new salt every time
    assert not passwords.needs_rehash(h)


def test_verify_accepts_only_the_right_password():
    h = passwords.hash_password(PASSWORD)
    assert passwords.verify(h, PASSWORD)
    assert not passwords.verify(h, OTHER_PASSWORD)
    assert not passwords.verify(h, PASSWORD.upper())


@pytest.mark.parametrize("stored", [None, "", "not a hash", "$argon2id$v=19$m=65536,t=3,p=4$broken"])
def test_a_missing_or_damaged_hash_never_matches(stored, monkeypatch):
    assert passwords.verify(stored, PASSWORD) is False
    dummy = "known dummy password for this test 4f1c9a"
    monkeypatch.setattr(passwords, "_DUMMY_HASH", passwords.hash_password(dummy))
    assert passwords.verify(stored, dummy) is False  # even the dummy hash's own password


def test_an_overlong_password_is_refused_without_hashing_it():
    h = passwords.hash_password(PASSWORD)
    assert passwords.verify(h, PASSWORD + "x" * 10_000) is False


def test_the_same_password_typed_with_composed_or_decomposed_accents_matches():
    composed, decomposed = "caf\u00e9 lantern orbit 47", "cafe\u0301 lantern orbit 47"
    assert passwords.verify(passwords.hash_password(composed), decomposed)


@pytest.mark.parametrize("password, reason", [
    ("fourteen chars", "at least 15"),
    ("x" * 129, "at most 128"),
    ("passwordpassword", "too common"),
    ("abababababababab", "too repetitive"),
    ("my ada example pass phrase", "name or email"),
    ("lovelace-is-my-password-1", "name or email"),
])
def test_weak_passwords_are_refused_with_a_reason(password, reason):
    with pytest.raises(passwords.PasswordPolicyError, match=reason):
        passwords.check_policy(password, email="lovelace@example.test", name="Ada Example")


def test_long_unrelated_words_are_accepted_without_composition_rules():
    passwords.check_policy("plum kettle orbit lantern", email="ada@example.test", name="Ada Example")


def test_policy_messages_never_quote_the_password():
    with pytest.raises(passwords.PasswordPolicyError) as exc:
        passwords.check_policy("secretsecret1")
    assert "secretsecret1" not in str(exc.value)


# ---------- guessing limits ----------
@pytest.fixture()
def clock(monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(login_throttle, "_now", lambda: t[0])
    return t


def blocked(address, account, trust=True) -> bool:
    """Whether a new attempt would be refused. A permitted probe is counted, so it is uncounted again."""
    try:
        login_throttle.start(address, account, trust=trust).cancel()
        return False
    except login_throttle.Throttled as exc:
        assert exc.wait > 0
        return True


def wrong(address, account):
    login_throttle.start(address, account)  # counted, never succeeded: a wrong password


def test_one_account_is_limited_across_addresses_then_released(clock):
    for i in range(login_throttle.ACCOUNT_FAILURES):
        wrong(f"10.0.0.{i}", "ada@example.test")
    assert blocked("10.0.1.1", "ada@example.test")
    assert not blocked("10.0.1.1", "bob@example.test")
    clock[0] += login_throttle.ACCOUNT_WINDOW
    assert not blocked("10.0.1.1", "ada@example.test")


def test_the_owner_still_logs_in_from_an_address_they_used_before(clock):
    login_throttle.start("192.0.2.7", "ada@example.test").succeeded()
    for i in range(login_throttle.ACCOUNT_FAILURES):
        wrong(f"10.0.0.{i}", "ada@example.test")
    assert not blocked("192.0.2.7", "ada@example.test")
    assert blocked("192.0.2.7", "ada@example.test", trust=False)
    assert blocked("10.0.0.99", "ada@example.test")


def test_an_ipv6_network_counts_as_one_address(clock):
    for i in range(login_throttle.ADDRESS_FAILURES):
        wrong(f"2001:db8::{i:x}", f"user{i}@example.test")
    assert blocked("2001:db8::ffff", "someone@example.test")
    assert not blocked("2001:db8:1::1", "someone@example.test")


def test_attempts_count_before_their_check_and_right_or_cancelled_ones_are_uncounted(clock):
    pending = [login_throttle.start("10.9.9.9", f"u{i}@example.test") for i in range(login_throttle.ADDRESS_FAILURES)]
    assert blocked("10.9.9.9", "late@example.test")  # all still being checked: the limit already holds
    pending[0].succeeded()
    pending[1].cancel()
    login_throttle.start("10.9.9.9", "a@example.test")
    login_throttle.start("10.9.9.9", "b@example.test")
    assert blocked("10.9.9.9", "late@example.test")


# ---------- at most four checks at once ----------
class SlowHasher:
    """Stands in for Argon2id: records how many checks run at once and holds each until released."""

    def __init__(self, fail=False, matches=True):
        import threading
        self.lock, self.running, self.peak, self.calls, self.fail = threading.Lock(), 0, 0, 0, fail
        self.matches = matches
        self.release = threading.Event()

    def _work(self):
        with self.lock:
            self.running += 1
            self.calls += 1
            self.peak = max(self.peak, self.running)
        try:
            self.release.wait(20)  # generous for slow CI; released as soon as the test has checked
            if self.fail:
                raise RuntimeError("hashing library failed")
        finally:
            with self.lock:
                self.running -= 1

    def verify(self, stored, password):
        self._work()
        if not self.matches:
            from argon2.exceptions import VerifyMismatchError
            raise VerifyMismatchError()
        return True

    def hash(self, password):
        self._work()
        return "$argon2id$fake"


def test_no_more_than_four_checks_run_at_once_and_the_rest_are_refused(monkeypatch):
    import time
    from concurrent.futures import ThreadPoolExecutor, wait
    slow = SlowHasher()
    monkeypatch.setattr(passwords, "_hasher", slow)
    with ThreadPoolExecutor(12) as ex:
        futures = [ex.submit(passwords.verify, "$argon2id$x", PASSWORD) for _ in range(12)]
        deadline = time.monotonic() + 15
        while sum(f.done() for f in futures) < 12 - passwords.MAX_CONCURRENT and time.monotonic() < deadline:
            time.sleep(0.02)
        assert slow.running == passwords.MAX_CONCURRENT  # four held, the other eight already turned away
        slow.release.set()
        wait(futures, timeout=5)
    refused = [f for f in futures if isinstance(f.exception(), passwords.PasswordCheckBusy)]
    assert slow.peak == passwords.MAX_CONCURRENT and slow.calls == passwords.MAX_CONCURRENT
    assert len(refused) == 12 - passwords.MAX_CONCURRENT
    assert passwords._slots._value == passwords.MAX_CONCURRENT


def test_a_slot_is_released_after_an_error_and_after_hashing(monkeypatch):
    slow = SlowHasher(fail=True)
    slow.release.set()
    monkeypatch.setattr(passwords, "_hasher", slow)
    for _ in range(3 * passwords.MAX_CONCURRENT):
        with pytest.raises(RuntimeError):
            passwords.verify("$argon2id$x", PASSWORD)
        with pytest.raises(RuntimeError):
            passwords.hash_password(PASSWORD)
    slow.fail = False
    assert passwords.verify("$argon2id$x", PASSWORD) is True  # all four slots are free again
    assert passwords._slots._value == passwords.MAX_CONCURRENT


def test_hashing_waits_for_a_slot_too(monkeypatch):
    slow = SlowHasher()
    monkeypatch.setattr(passwords, "_hasher", slow)
    for _ in range(passwords.MAX_CONCURRENT):
        assert passwords._slots.acquire(timeout=1)
    try:
        with pytest.raises(passwords.PasswordCheckBusy):
            passwords.hash_password(PASSWORD)
        with pytest.raises(passwords.PasswordCheckBusy):
            passwords.verify("$argon2id$x", PASSWORD)
        assert slow.calls == 0  # refused before any hashing started
    finally:
        for _ in range(passwords.MAX_CONCURRENT):
            passwords._slots.release()
