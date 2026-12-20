"""Test-only role keys for endpoints protected by backend/app/api/auth.py. Fake values, never real keys."""
import pytest

FACULTY_KEY = "tf-Qm7xVb2LkR9sWc4HnZ8pYd3GjT6uEa"
STUDENT_KEY = "ts-5oNhK1wPzXe0CfMi7BqRg9UyAl4DtJv"
FACULTY_HEADERS = {"Authorization": f"Bearer {FACULTY_KEY}"}
STUDENT_HEADERS = {"Authorization": f"Bearer {STUDENT_KEY}", "X-Student-Roll": "R001"}


@pytest.fixture()
def role_keys(monkeypatch):
    monkeypatch.setenv("FACULTY_API_KEY", FACULTY_KEY)
    monkeypatch.setenv("STUDENT_API_KEY", STUDENT_KEY)
