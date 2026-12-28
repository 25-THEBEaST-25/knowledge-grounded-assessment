"""How often one account may start expensive work: uploads, text recognition and calls to the paid AI provider.

It stops a runaway script, a stuck retry loop or a stolen session from filling the disk or running up a bill. It is no
quota: the defaults are far above a class of 60 being uploaded, read and evaluated within an hour.

Counted per account before the request body is read (http_limits.py). In memory, for the single Uvicorn worker this
application runs with: a restart clears it."""
import logging
import math
import os
import re
import threading
import time
from collections import OrderedDict, deque

logger = logging.getLogger(__name__)
WINDOW = 60 * 60
MAX_ENTRIES = 10_000
DEFAULTS = {"HEAVY_REQUESTS_PER_HOUR": 600, "STUDENT_UPLOADS_PER_HOUR": 30}

# Every route that stores a file, reads one or asks the AI provider. test_usage_limits.py checks that each one exists.
_ID = r"[^/]+"
HEAVY = tuple(re.compile(p) for p in (
    rf"/assessments/{_ID}/documents", rf"/assessments/{_ID}/approve", rf"/assessments/{_ID}/submissions",
    rf"/submissions/{_ID}/process", rf"/submissions/{_ID}/evaluate",
    r"/materials/ingest", r"/materials/approve", r"/evaluation/evaluate",
    r"/handwritten/ocr", r"/handwritten/segment", r"/handwritten/evaluate",
    rf"/students/me/assessments/{_ID}/submissions",
))

_lock = threading.Lock()
_started: OrderedDict = OrderedDict()  # account id -> times within the window


def is_heavy(method: str, path: str) -> bool:
    return method == "POST" and any(p.fullmatch(path) for p in HEAVY)


def limit_for(role: str) -> int:
    """Requests an hour. A missing or unusable setting means the default: a typing mistake must not switch it off."""
    name = "STUDENT_UPLOADS_PER_HOUR" if role == "student" else "HEAVY_REQUESTS_PER_HOUR"
    try:
        value = int(os.getenv(name, ""))
    except ValueError:
        return DEFAULTS[name]
    return value if value > 0 else DEFAULTS[name]


def wait_seconds(account, role: str) -> int:
    """Count one request. 0 if it may start, else the seconds until the next one may; a refused one is not counted."""
    now, limit = time.monotonic(), limit_for(role)
    with _lock:
        times = _started.setdefault(account, deque())
        _started.move_to_end(account)
        while times and now - times[0] >= WINDOW:
            times.popleft()
        if len(times) >= limit:
            logger.warning("Account %s reached its limit of %d expensive requests an hour.", account, limit)
            return max(1, math.ceil(times[len(times) - limit] + WINDOW - now))
        times.append(now)
        while len(_started) > MAX_ENTRIES:
            _started.popitem(last=False)
    return 0


def reset() -> None:
    with _lock:
        _started.clear()
