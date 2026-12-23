"""Limits password guessing at login and password change.

Two limits, both counting wrong passwords only (each attempt is counted before its check, and uncounted when the
password was right):
- per network address (an IPv6 /64 counts as one): ADDRESS_FAILURES per ADDRESS_WINDOW, against guessing many accounts;
- per account: ACCOUNT_FAILURES per ACCOUNT_WINDOW from all addresses, against guessing one account from many.
There is no permanent lockout. While an account is limited, its owner still logs in from an address where that account
logged in during the last TRUST window, so a classmate trying passwords cannot keep its owner out. That exemption does
not cover the current-password check of a password change.

In memory, for the single Uvicorn worker this application runs with: a restart clears it."""
import ipaddress
import math
import threading
import time
from collections import OrderedDict, deque


ADDRESS_FAILURES, ADDRESS_WINDOW = 20, 60
ACCOUNT_FAILURES, ACCOUNT_WINDOW = 10, 15 * 60
TRUST = 12 * 60 * 60
MAX_ENTRIES = 10_000



def _network(address: str) -> str:
    """One IPv6 user controls a whole /64, so it counts as one address."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    return address if ip.version == 4 else str(ipaddress.ip_network((int(ip), 64), strict=False))


_lock = threading.Lock()
_by_address: OrderedDict = OrderedDict()
_by_account: OrderedDict = OrderedDict()
_trusted: OrderedDict = OrderedDict()  # (address, account) -> last successful login


def _now() -> float:
    return time.monotonic()


def _put(store: OrderedDict, key, value) -> None:
    store[key] = value
    store.move_to_end(key)
    while len(store) > MAX_ENTRIES:
        store.popitem(last=False)


def _recent(store: OrderedDict, key, window: int, now: float) -> deque:
    """The times of this key's counted attempts within the window; older ones are dropped. Never truncated by length:
    cutting off the oldest entry while it still counts would forget an attempt."""
    times = store.get(key)
    if times is None:
        return deque()
    while times and now - times[0] >= window:
        times.popleft()
    return times


def _wait(store: OrderedDict, key, limit: int, window: int, now: float) -> int:
    times = _recent(store, key, window, now)
    if len(times) < limit:
        return 0
    return max(1, math.ceil(times[len(times) - limit] + window - now))  # until enough of them have expired


class Throttled(Exception):
    def __init__(self, wait: int):
        super().__init__(f"wait {wait} s")
        self.wait = wait


class Attempt:
    """One password attempt, already counted as wrong. Counting it before the check means simultaneous requests cannot
    get past the limit by all being checked before any of them is recorded."""

    def __init__(self, address: str, account: str, at: float):
        self.address, self.account, self.at = address, account, at

    def _uncount(self) -> None:
        for store, key in ((_by_address, self.address), (_by_account, self.account)):
            times = store.get(key)
            if times and self.at in times:
                times.remove(self.at)

    def succeeded(self) -> None:
        """The password was right: it no longer counts, and this address is trusted for this account."""
        with _lock:
            self._uncount()
            _put(_trusted, (self.address, self.account), _now())

    def cancel(self) -> None:
        """No password was checked (the server was busy): it no longer counts."""
        with _lock:
            self._uncount()


def _wait_seconds(address: str, account: str, trust: bool, now: float) -> int:
    wait = _wait(_by_address, address, ADDRESS_FAILURES, ADDRESS_WINDOW, now)
    if not (trust and now - _trusted.get((address, account), -math.inf) < TRUST):
        wait = max(wait, _wait(_by_account, account, ACCOUNT_FAILURES, ACCOUNT_WINDOW, now))
    return wait


def start(address: str, account: str, trust: bool = True) -> Attempt:
    """Count one attempt before its password is checked, or raise Throttled. trust=False for the current password at a
    password change: whoever holds an open session there must not get the owner's exemption."""
    address, now = _network(address), _now()
    with _lock:
        wait = _wait_seconds(address, account, trust, now)
        if wait:
            raise Throttled(wait)
        for store, key, window in ((_by_address, address, ADDRESS_WINDOW), (_by_account, account, ACCOUNT_WINDOW)):
            times = _recent(store, key, window, now)
            times.append(now)
            _put(store, key, times)
        return Attempt(address, account, now)


def trust(address: str, account: str) -> None:
    """Trust this address for this account without counting an attempt (after a registration with a valid code)."""
    with _lock:
        _put(_trusted, (_network(address), account), _now())


def reset() -> None:
    with _lock:
        _by_address.clear()
        _by_account.clear()
        _trusted.clear()
