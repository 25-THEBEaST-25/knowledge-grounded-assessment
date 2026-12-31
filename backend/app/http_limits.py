"""ASGI middleware applied to every request: body size limit and security response headers."""
from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse

from backend.app import usage_limits
from backend.app.services.materials_service import max_upload_bytes

TOO_LARGE = "Request is too large."


def max_body_bytes() -> int:
    """Twice the upload limit, so a file slightly over it still gets the endpoint's own, clearer message."""
    return 2 * max(max_upload_bytes(), 1024 * 1024)


class BodySizeLimitMiddleware:
    """Bounds the memory and temp disk one request can use."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = max_body_bytes()
        declared = Headers(scope=scope).get("content-length", "")
        if declared.isdigit() and int(declared) > limit:
            return await JSONResponse({"detail": TOO_LARGE}, status_code=413)(scope, receive, send)

        received = 0

        async def limited_receive():  # Content-Length may be absent (chunked)
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise HTTPException(413, TOO_LARGE)
            return message

        await self.app(scope, limited_receive, send)


AUTH_PREFIX = "/auth/"
AUTH_BODY_LIMIT = 8 * 1024  # login and password change carry a few short fields; they run before any key or session


def _limited(scope, receive, limit: int):
    """Refuse a request body over `limit` bytes, declared or streamed."""
    declared = Headers(scope=scope).get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        return None
    received = 0

    async def limited_receive():
        nonlocal received
        message = await receive()
        received += len(message.get("body", b""))
        if received > limit:
            raise HTTPException(413, TOO_LARGE)
        return message

    return limited_receive


STUDENT_PREFIX = "/students/me/"


def _staff_session(scope) -> None:
    """The session a write needs, with its CSRF token, checked as the routes check it: a student session under
    /students/me/, otherwise a faculty or admin one. Expensive work is also counted here, before a large body is read. Raises
    HTTPException."""
    from backend.app.api import access  # imported here: access imports the routers' helpers
    from backend.app.db.session import new_session

    request = Request(scope)
    with new_session() as db:
        if scope["path"].startswith(STUDENT_PREFIX):
            caller = access.student(request, db)
        else:
            caller = access.staff(request, db)
        account, role = caller.user.id, caller.role
        db.commit()  # last_seen_at
    request.state.account = account  # for the log of a refused upload (malware_scan.py)
    if usage_limits.is_heavy(scope["method"], scope["path"]):
        wait = usage_limits.wait_seconds(account, role)
        if wait:
            raise HTTPException(429, f"Too many uploads or evaluations from your account within an hour. Nothing was "
                                     f"changed. Try again in {max(1, round(wait / 60))} min.",
                                headers={"Retry-After": str(wait)})


class AuthBeforeBodyMiddleware:
    """FastAPI parses the whole body before it runs an endpoint's auth dependency, so the caller of every write is
    checked here first: a session with its CSRF token and an allowed Origin. Under /students/me/ (a student's own
    upload) it must be a student session; everywhere else a faculty or admin one. The endpoints keep their own
    checks, including the per-assessment ones.

    The one exception is /auth/ (login, registration, account administration): those requests may have no session by
    design. They get a small body limit here instead, and their routes check the session and CSRF token themselves."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith(AUTH_PREFIX):
            limited_receive = _limited(scope, receive, AUTH_BODY_LIMIT)
            if limited_receive is None:
                return await JSONResponse({"detail": TOO_LARGE}, status_code=413)(scope, receive, send)
            return await self.app(scope, limited_receive, send)
        if scope["type"] == "http" and scope["method"] not in ("GET", "HEAD", "OPTIONS"):
            try:
                await run_in_threadpool(_staff_session, scope)  # a database lookup: not on the event loop
            except HTTPException as exc:
                return await JSONResponse({"detail": exc.detail}, status_code=exc.status_code,
                                          headers=exc.headers)(scope, receive, send)
        await self.app(scope, receive, send)


class SecurityHeadersMiddleware:
    """nosniff: an uploaded file is never interpreted as anything but the type we send. no-store: marks and answer
    sheets do not stay in the cache of a shared computer."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, send_with_headers)
