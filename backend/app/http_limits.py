"""ASGI middleware applied to every request: body size limit and security response headers."""
from fastapi import HTTPException
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from backend.app.services.materials_service import max_upload_bytes

TOO_LARGE = "Request is too large."


def max_body_bytes() -> int:
    """Twice the upload limit, so a file slightly over it still gets the endpoint's own, clearer message."""
    return 2 * max(max_upload_bytes(), 1024 * 1024)


class BodySizeLimitMiddleware:
    """FastAPI parses the whole body before it checks the API key, so without this anyone who can reach the server
    could fill its memory or temp disk."""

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
