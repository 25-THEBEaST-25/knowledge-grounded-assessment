"""The browser origins allowed to call the API with the session cookie: CORS_ORIGINS, comma-separated.

One list serves both CORS (which origins may read responses and send credentials) and the Origin check on requests
that change something (api/accounts.py). Each entry must be an exact origin, scheme://host[:port], matched exactly:
no wildcard, path, query or trailing slash. Anything else is dropped and logged, never widened into a pattern, so a
typo fails closed (the browser is refused) instead of open."""
import logging
import os
import re

logger = logging.getLogger(__name__)

DEFAULT = "http://localhost:3000,http://localhost:8000"  # the frontend and the API's own pages in local development
_ORIGIN = re.compile(r"^https?://(?:[a-z0-9-]+(?:\.[a-z0-9-]+)*|\[[0-9a-f:]+\])(?::\d{1,5})?$")


def _parse(raw: str) -> tuple[list[str], list[str]]:
    good, bad = [], []
    for entry in (e.strip() for e in raw.split(",")):
        if not entry:
            continue
        (good if _ORIGIN.match(entry) and entry == entry.lower() else bad).append(entry)
    return list(dict.fromkeys(good)), bad


def allowed() -> list[str]:
    return _parse(os.getenv("CORS_ORIGINS", DEFAULT))[0]


def log_problems() -> None:
    """Called at startup. Refused entries are named so they can be fixed; the server still starts."""
    good, bad = _parse(os.getenv("CORS_ORIGINS", DEFAULT))
    if bad:
        logger.error("CORS_ORIGINS entries refused (each must be an exact lower-case origin such as "
                     "http://localhost:3000, with no wildcard, path or trailing slash): %s", ", ".join(bad))
    if not good:
        logger.error("CORS_ORIGINS allows no origin: browsers cannot use the API.")
