"""Limits how fast one network address can try role keys.

In memory, for the single Uvicorn worker this application runs with; a restart clears it. Rules that keep real users in:
only wrong keys count, the limit clears by itself within WINDOW_SECONDS, and a key that already worked from an address
keeps working there while somebody else behind the same address is limited."""
import ipaddress
import math
import threading
import time
from collections import OrderedDict, deque

MAX_FAILURES = 20
WINDOW_SECONDS = 60
TRUST_SECONDS = 12 * 60 * 60
MAX_ENTRIES = 10_000  # bounds memory; the oldest entries go first

_lock = threading.Lock()
_failures: OrderedDict = OrderedDict()  # address -> times of its latest wrong keys
_trusted: OrderedDict = OrderedDict()  # (address, role) -> last time that role's key was accepted


def _now() -> float:
    return time.monotonic()


def _network(address: str) -> str:
    """One IPv6 user controls a whole /64, so it counts as one address."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    return address if ip.version == 4 else str(ipaddress.ip_network((int(ip), 64), strict=False))


def _remember(store: OrderedDict, key, value) -> None:
    store[key] = value
    store.move_to_end(key)
    while len(store) > MAX_ENTRIES:
        store.popitem(last=False)


def check(address: str, role: str, valid: bool, guess: bool) -> int:
    """Record one attempt. Returns 0, or the seconds to wait if the attempt must be refused without saying whether the
    key was right. `guess` marks a key that belongs to no role."""
    address, now = _network(address), _now()
    with _lock:
        if valid and now - _trusted.get((address, role), -math.inf) < TRUST_SECONDS:
            _remember(_trusted, (address, role), now)
            return 0
        failures = _failures.get(address, ())
        if len(failures) == MAX_FAILURES and now - failures[0] < WINDOW_SECONDS:
            return math.ceil(WINDOW_SECONDS - (now - failures[0]))
        if valid:
            _remember(_trusted, (address, role), now)
        elif guess:
            failures = failures or deque(maxlen=MAX_FAILURES)
            failures.append(now)
            _remember(_failures, address, failures)
        return 0


def reset() -> None:
    with _lock:
        _failures.clear()
        _trusted.clear()
