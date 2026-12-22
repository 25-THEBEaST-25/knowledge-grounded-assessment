"""Credentialed CORS only for exact, configured origins (backend/app/origins.py)."""
import pytest
from fastapi.testclient import TestClient

from backend.app import origins
from backend.app.main import app

client = TestClient(app)


def preflight(origin: str):
    return client.options("/auth/me", headers={"Origin": origin, "Access-Control-Request-Method": "POST",
                                               "Access-Control-Request-Headers": "x-csrf-token,content-type"})


@pytest.mark.parametrize("origin", ["http://localhost:3000", "http://localhost:8000"])
def test_the_local_origins_may_send_credentials(origin):
    r = preflight(origin)
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == origin  # the exact origin, never *
    assert r.headers["access-control-allow-credentials"] == "true"
    assert "x-csrf-token" in r.headers["access-control-allow-headers"].lower()
    simple = client.get("/health", headers={"Origin": origin})
    assert simple.headers["access-control-allow-origin"] == origin


@pytest.mark.parametrize("origin", ["https://evil.example", "http://localhost:3001", "http://localhost:3000.evil.example",
                                    "http://127.0.0.1:3000", "null"])
def test_other_origins_get_no_cors_permission(origin):
    assert "access-control-allow-origin" not in preflight(origin).headers
    assert "access-control-allow-origin" not in client.get("/health", headers={"Origin": origin}).headers


@pytest.mark.parametrize("raw, good, bad", [
    ("http://localhost:3000, https://app.example.edu", ["http://localhost:3000", "https://app.example.edu"], []),
    ("*", [], ["*"]),
    ("https://*.example.edu", [], ["https://*.example.edu"]),
    ("http://localhost:3000/", [], ["http://localhost:3000/"]),
    ("https://app.example.edu/path", [], ["https://app.example.edu/path"]),
    ("HTTP://LOCALHOST:3000", [], ["HTTP://LOCALHOST:3000"]),
    ("ftp://files.example.edu", [], ["ftp://files.example.edu"]),
    ("http://[::1]:3000,http://localhost:3000,http://localhost:3000", ["http://[::1]:3000", "http://localhost:3000"], []),
])
def test_only_exact_origins_are_accepted_and_nothing_is_widened(raw, good, bad):
    assert origins._parse(raw) == (good, bad)


def test_a_wildcard_never_allows_any_origin(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "*")
    assert origins.allowed() == []
    from backend.app.api import accounts
    assert accounts.allowed_origins() == set()
