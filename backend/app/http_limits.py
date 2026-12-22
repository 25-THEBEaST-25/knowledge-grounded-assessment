"""ASGI middleware applied to every request: body size limit and security response headers."""
from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse

from backend.app.api import auth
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


def _staff_session(scope) -> None:
    """A faculty or admin session with its CSRF token, checked as the routes check it. Raises HTTPException."""
    from backend.app.api import access  # imported here: access imports the routers' helpers
    from backend.app.db.session import new_session

    request = Request(scope)
    with new_session() as db:
        access.staff(request, None, "", db)
        db.commit()  # last_seen_at


class KeyBeforeBodyMiddleware:
    """FastAPI parses the whole body before it runs an endpoint's auth dependency. Every route that writes is for
    faculty, so the caller is checked here first: the faculty key when an Authorization header is sent, otherwise a
    faculty or admin session with its CSRF token and an allowed Origin. The endpoints keep their own checks, including
    the per-assessment ones. A future write route for students would be refused here until this is extended.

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
                authorization = Headers(scope=scope).get("authorization")
                if authorization is not None:
                    auth.faculty(Request(scope), authorization, "")
                else:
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
