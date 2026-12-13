"""Test-only role keys for endpoints protected by backend/app/api/auth.py. Fake values, never real keys."""
import pytest

FACULTY_KEY = "test-faculty-key"
STUDENT_KEY = "test-student-key"
FACULTY_HEADERS = {"Authorization": f"Bearer {FACULTY_KEY}"}
STUDENT_HEADERS = {"Authorization": f"Bearer {STUDENT_KEY}", "X-Student-Roll": "R001"}


@pytest.fixture()
def role_keys(monkeypatch):
    monkeypatch.setenv("FACULTY_API_KEY", FACULTY_KEY)
    monkeypatch.setenv("STUDENT_API_KEY", STUDENT_KEY)
