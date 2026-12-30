"""backend/scripts/project_check.py: it says what is wrong, says SKIP for what it could not see, and changes nothing."""
import hashlib
import json
import threading
from argparse import Namespace
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from backend.scripts import project_check as check


def test_every_link_between_the_documents_leads_somewhere():
    assert check.broken_links() == []


def test_a_broken_link_is_named(tmp_path):
    (tmp_path / "README.md").write_text("# One `thing`\n[a](#one-thing) [b](#two) [c](docs/x.md#here) [d](docs/x.md) [e](gone.md) [f](https://x.example/y)\n```\n[g](code.md)\n```\n")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/x.md").write_text("# Here\n")
    assert check.broken_links(tmp_path) == ["README.md: #two", "README.md: gone.md"]


# ---------- backup ----------
def made(folder, days: int, name: str = "") -> object:
    at = datetime.now(timezone.utc) - timedelta(days=days)
    target = folder / (at.strftime("%Y-%m-%d_%H%M%S") + name)
    target.mkdir(parents=True)
    (target / "db").write_bytes(b"rows")
    (target / "manifest.json").write_text(json.dumps({"checksums": {"db": hashlib.sha256(b"rows").hexdigest()}}))
    return target


def test_the_newest_backup_is_judged_by_its_age_and_its_files(tmp_path):
    def result():
        return check.backup(Namespace(backups=tmp_path / "b"))[0][0]
    assert result() == check.WARN  # none
    made(tmp_path / "b", 30)
    assert result() == check.WARN  # old
    new = made(tmp_path / "b", 1)
    assert result() == check.OK
    (new / "db").write_bytes(b"other")
    assert result() == check.FAIL
    (new / "db").unlink()
    assert result() == check.FAIL


# ---------- health ----------
@pytest.fixture
def server():
    answers = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            status, headers, body = answers[self.path]
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass
    http = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    yield answers, Namespace(api=f"http://127.0.0.1:{http.server_port}", web=f"http://127.0.0.1:{http.server_port}/")
    http.shutdown()
    http.server_close()


def test_health_says_what_does_not_answer(server):
    answers, args = server
    policy = {"Content-Security-Policy": "default-src 'self'; script-src 'self' 'nonce-abc'"}
    answers.update({"/health/ready": (200, {}, b'{"checks": {"database": "ok", "storage": "ok"}}'), "/": (200, policy, b"")})
    assert [r[0] for r in check.health(args)] == [check.OK, check.OK]
    answers.update({"/health/ready": (503, {}, b'{"checks": {"database": "schema_behind", "storage": "ok"}}'), "/": (200, {}, b"")})
    assert check.health(args) == [(check.FAIL, "API", "database: schema_behind"), (check.FAIL, "pages", "the Content-Security-Policy is missing")]
    answers.update({"/health/ready": (200, {}, b"<html>another program</html>"), "/": (500, policy, b"")})
    assert [r[0] for r in check.health(args)] == [check.FAIL, check.FAIL]


def test_what_cannot_be_seen_is_never_ok(tmp_path, monkeypatch):
    nobody = "http://127.0.0.1:9"
    assert {r[0] for r in check.health(Namespace(api=nobody, web=nobody))} == {check.SKIP}
    monkeypatch.setattr(check, "_run", lambda *a, **k: (None, "not installed"))
    for part in (check.security, check.ci, check.release):
        assert {r[0] for r in part(None)} == {check.SKIP}


# ---------- GitHub ----------
def test_a_repeated_run_replaces_the_one_before_it(monkeypatch):
    monkeypatch.setattr(check, "_run", lambda *a, **k: (0, "abcdef1234\n"))
    runs = [{"name": "CI", "status": "completed", "conclusion": c, "createdAt": at} for c, at in (("success", "2"), ("failure", "1"))]
    monkeypatch.setattr(check, "_gh", lambda *a: [*runs, {"name": "Real services", "status": "in_progress", "conclusion": "", "createdAt": "1"},
                                                  {"name": "Audit", "status": "completed", "conclusion": "cancelled", "createdAt": "1"}])
    assert {name: result for result, name, _ in check.ci(None)} == {"CI: CI": check.OK, "CI: Real services": check.WARN, "CI: Audit": check.FAIL}


@pytest.mark.parametrize("state, commit, result", [("APPROVED", "new", check.OK), ("APPROVED", "old", check.WARN), ("COMMENTED", "new", check.WARN)])
def test_only_an_approval_of_the_present_commit_is_a_review(monkeypatch, state, commit, result):
    monkeypatch.setattr(check, "_run", lambda *a, **k: (0, "0"))
    pull = {"number": 1, "headRefOid": "new", "reviews": [{"state": state, "commit": {"oid": commit}}]}
    monkeypatch.setattr(check, "_gh", lambda *a: pull if a[0] == "pr" else {"protected": True})
    assert {name: r for r, name, _ in check.release(None)}["review"] == result


def test_the_exit_code_and_the_report_for_another_program(monkeypatch, capsys):
    monkeypatch.setitem(check.PARTS, "docs", lambda _: [(check.FAIL, "links", "one")])
    assert check.main(["docs", "--json"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["failed"] and out["results"] == [{"part": "docs", "result": "FAIL", "check": "links", "says": "one"}]
    monkeypatch.setitem(check.PARTS, "docs", lambda _: [(check.SKIP, "links", "one")])
    assert check.main(["docs"]) == 0 and "1 not checked" in capsys.readouterr().out
    with pytest.raises(SystemExit) as wrong:
        check.main(["everything"])
    assert wrong.value.code == 2
