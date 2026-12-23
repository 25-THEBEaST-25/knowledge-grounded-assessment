"""Email delivery of invitation and reset codes: off unless configured, encrypted, never logged, never blocking."""
import logging
import smtplib

import pytest

from backend.app.services import mailer
from backend.tests.account_helpers import client, csrf, db_engine, fast_hashing, login, make_user  # noqa: F401


class FakeSMTP:
    """Records what would be sent. `fail` makes the connection fail as a down server would."""
    sent: list = []
    fail = False
    tls = []

    def __init__(self, host, port, timeout=None, context=None):
        if FakeSMTP.fail:
            raise ConnectionRefusedError("down")
        self.host, self.port, self.timeout = host, port, timeout

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context=None):
        FakeSMTP.tls.append(context is not None)

    def login(self, user, password):
        self.user = user

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)


@pytest.fixture()
def smtp(monkeypatch):
    FakeSMTP.sent, FakeSMTP.fail, FakeSMTP.tls = [], False, []
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    for k, v in {"SMTP_HOST": "mail.example.test", "SMTP_FROM": "snaptix@example.test",
                 "APP_URL": "https://snaptix.example.test/"}.items():
        monkeypatch.setenv(k, v)
    return FakeSMTP


def admin(c):
    make_user(email="head@example.test", role="admin")
    assert login(c, email="head@example.test").status_code == 200
    return csrf(c)


def test_without_smtp_nothing_is_sent_and_the_code_is_shown_once(client, monkeypatch):
    for k in ("SMTP_HOST", "SMTP_FROM", "APP_URL"):
        monkeypatch.delenv(k, raising=False)
    h = admin(client)
    r = client.post("/auth/invites", json={"role": "faculty", "email": "new@example.test"}, headers=h)
    assert r.status_code == 201 and r.json()["delivery"] == "not_configured" and r.json()["code"]


def test_an_invitation_is_emailed_with_the_code_in_the_link_fragment(client, smtp, caplog):
    h = admin(client)
    caplog.set_level(logging.DEBUG)
    r = client.post("/auth/invites", json={"role": "faculty", "email": "new@example.test"}, headers=h)
    body = r.json()
    assert r.status_code == 201 and body["delivery"] == "emailed"
    msg = smtp.sent[0]
    assert msg["To"] == "new@example.test" and smtp.tls == [True]
    assert f"https://snaptix.example.test/register#code={body['code']}" in msg.get_content()
    assert body["code"] not in caplog.text  # codes never reach the logs


def test_an_invitation_without_an_email_is_not_sent(client, smtp):
    h = admin(client)
    r = client.post("/auth/invites", json={"role": "faculty"}, headers=h)
    assert r.json()["delivery"] == "no_email" and smtp.sent == []


def test_a_mail_failure_keeps_the_invitation_and_says_so(client, smtp, caplog):
    smtp.fail = True
    h = admin(client)
    r = client.post("/auth/invites", json={"role": "faculty", "email": "new@example.test"}, headers=h)
    assert r.status_code == 201 and r.json()["delivery"] == "failed" and r.json()["code"]
    assert "ConnectionRefusedError" in caplog.text and r.json()["code"] not in caplog.text
    assert client.get("/auth/invites", headers=h).json()[0]["state"] == "open"  # still usable by hand


def test_a_reset_code_is_emailed_to_the_account(client, smtp):
    h = admin(client)
    uid = make_user(email="prof@example.test", role="faculty")
    r = client.post(f"/auth/admin/users/{uid}/reset-code", headers=h)
    assert r.status_code == 201 and r.json()["delivery"] == "emailed"
    assert smtp.sent[0]["To"] == "prof@example.test"
    assert "/reset-password#code=" in smtp.sent[0].get_content()


def test_codes_are_never_sent_unencrypted_to_another_computer(smtp, monkeypatch):
    monkeypatch.setenv("SMTP_SECURITY", "none")
    with pytest.raises(mailer.MailError, match="without encryption"):
        mailer.send("a@example.test", "s", "b")
    monkeypatch.setenv("SMTP_HOST", "localhost")  # a relay on this computer (e.g. for development)
    mailer.send("a@example.test", "s", "b")
    assert smtp.tls == [] and len(smtp.sent) == 1
    monkeypatch.setenv("SMTP_SECURITY", "plain")
    with pytest.raises(mailer.MailError, match="SMTP_SECURITY"):
        mailer.send("a@example.test", "s", "b")
