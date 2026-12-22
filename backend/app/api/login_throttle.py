"""Limits password guessing at login and password change.

Two limits, both counting wrong passwords only:
- per network address (an IPv6 /64 counts as one): ADDRESS_FAILURES per ADDRESS_WINDOW, against guessing many accounts;
- per account: ACCOUNT_FAILURES per ACCOUNT_WINDOW from all addresses, against guessing one account from many.
There is no permanent lockout. While an account is limited, its owner still logs in from an address where that account
logged in during the last TRUST window, so a classmate trying passwords cannot keep its owner out. That exemption does
not cover the current-password check of a password change.

In memory, for the single Uvicorn worker this application runs with: a restart clears it."""
import math
import threading
import time
from collections import OrderedDict, deque

from backend.app.api.auth_throttle import _network

ADDRESS_FAILURES, ADDRESS_WINDOW = 20, 60
ACCOUNT_FAILURES, ACCOUNT_WINDOW = 10, 15 * 60
TRUST = 12 * 60 * 60
MAX_ENTRIES = 10_000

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


def _wait(store: OrderedDict, key, limit: int, window: int, now: float) -> int:
    times = store.get(key)
    if times and len(times) == limit and now - times[0] < window:
        return math.ceil(window - (now - times[0]))
    return 0


def wait_seconds(address: str, account: str, trust: bool = True) -> int:
    """0, or how long this address must wait before trying a password for this account. trust=False for the current
    password at a password change: whoever holds an open session there must not get the owner's exemption."""
    address, now = _network(address), _now()
    with _lock:
        wait = _wait(_by_address, address, ADDRESS_FAILURES, ADDRESS_WINDOW, now)
        trusted = trust and now - _trusted.get((address, account), -math.inf) < TRUST
        if not trusted:
            wait = max(wait, _wait(_by_account, account, ACCOUNT_FAILURES, ACCOUNT_WINDOW, now))
        return wait


def failed(address: str, account: str) -> None:
    address, now = _network(address), _now()
    with _lock:
        for store, key, limit in ((_by_address, address, ADDRESS_FAILURES), (_by_account, account, ACCOUNT_FAILURES)):
            times = store.get(key) or deque(maxlen=limit)
            times.append(now)
            _put(store, key, times)


def succeeded(address: str, account: str) -> None:
    with _lock:
        _put(_trusted, (_network(address), account), _now())


def reset() -> None:
    with _lock:
        _by_address.clear()
        _by_account.clear()
        _trusted.clear()
