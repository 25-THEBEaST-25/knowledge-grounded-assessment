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


def test_one_account_is_limited_across_addresses_then_released(clock):
    for i in range(login_throttle.ACCOUNT_FAILURES):
        login_throttle.failed(f"10.0.0.{i}", "ada@example.test")
    assert login_throttle.wait_seconds("10.0.1.1", "ada@example.test") > 0
    assert login_throttle.wait_seconds("10.0.1.1", "bob@example.test") == 0
    clock[0] += login_throttle.ACCOUNT_WINDOW
    assert login_throttle.wait_seconds("10.0.1.1", "ada@example.test") == 0


def test_the_owner_still_logs_in_from_an_address_they_used_before(clock):
    login_throttle.succeeded("192.0.2.7", "ada@example.test")
    for i in range(login_throttle.ACCOUNT_FAILURES):
        login_throttle.failed(f"10.0.0.{i}", "ada@example.test")
    assert login_throttle.wait_seconds("192.0.2.7", "ada@example.test") == 0
    assert login_throttle.wait_seconds("192.0.2.7", "ada@example.test", trust=False) > 0
    assert login_throttle.wait_seconds("10.0.0.99", "ada@example.test") > 0


def test_an_ipv6_network_counts_as_one_address(clock):
    for i in range(login_throttle.ADDRESS_FAILURES):
        login_throttle.failed(f"2001:db8::{i:x}", f"user{i}@example.test")
    assert login_throttle.wait_seconds("2001:db8::ffff", "someone@example.test") > 0
    assert login_throttle.wait_seconds("2001:db8:1::1", "someone@example.test") == 0
