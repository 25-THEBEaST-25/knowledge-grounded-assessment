"""Optional email delivery of invitation and password-reset codes.

Off unless SMTP_HOST, SMTP_FROM and APP_URL are all set. Then an invitation bound to an email address, and a reset code,
are also sent to that address, with a link of the form APP_URL/register#code=... (the code is in the fragment, which
browsers never send to a server, so it stays out of web logs). The creator still sees the code once, as without email:
delivery can fail, and the code is never stored.

    SMTP_HOST, SMTP_PORT (587)      the mail server
    SMTP_SECURITY                   starttls (default) | ssl | none  ("none" only for a server on this computer)
    SMTP_USERNAME, SMTP_PASSWORD    if the server needs a login
    SMTP_FROM                       the sender address
    APP_URL                         the frontend's address, e.g. https://snaptix.example.edu

Codes and passwords are never logged; a failure is logged with its type only. SMTP_TIMEOUT_SECONDS (default 10) bounds
how long a request waits for the server."""
import logging
import os
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import quote

logger = logging.getLogger(__name__)
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class MailError(RuntimeError):
    """The message could not be sent. str() is safe to show: it never contains the code."""


def configured() -> bool:
    return bool(os.getenv("SMTP_HOST") and os.getenv("SMTP_FROM") and os.getenv("APP_URL"))


def _timeout() -> float:
    try:
        return min(max(float(os.getenv("SMTP_TIMEOUT_SECONDS", "10")), 1.0), 60.0)
    except ValueError:
        return 10.0


def code_link(page: str, code: str) -> str:
    return f"{os.environ['APP_URL'].rstrip('/')}/{page}#code={quote(code, safe='')}"


def send(to: str, subject: str, body: str) -> None:
    host = os.environ["SMTP_HOST"]
    security = os.getenv("SMTP_SECURITY", "starttls").strip().lower()
    if security not in ("starttls", "ssl", "none"):
        raise MailError("SMTP_SECURITY must be starttls, ssl or none.")
    if security == "none" and host not in LOCAL_HOSTS:
        raise MailError("Refusing to send a code without encryption to a mail server on another computer.")
    port = int(os.getenv("SMTP_PORT", "465" if security == "ssl" else "587"))
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = os.environ["SMTP_FROM"], to, subject
    msg.set_content(body)
    context = ssl.create_default_context()  # verifies the server's certificate and host name
    try:
        if security == "ssl":
            server = smtplib.SMTP_SSL(host, port, timeout=_timeout(), context=context)
        else:
            server = smtplib.SMTP(host, port, timeout=_timeout())
        with server:
            if security == "starttls":
                server.starttls(context=context)
            if os.getenv("SMTP_USERNAME"):
                server.login(os.environ["SMTP_USERNAME"], os.getenv("SMTP_PASSWORD", ""))
            server.send_message(msg)
    except (OSError, smtplib.SMTPException) as exc:
        logger.warning("Email delivery failed (%s).", type(exc).__name__)
        raise MailError(f"The email could not be sent ({type(exc).__name__}).") from None


def send_invitation(to: str, code: str, role: str, hours: int) -> None:
    send(to, "Your SNAPTIX invitation",
         f"You have been invited to create a SNAPTIX {role} account.\n\n"
         f"Open this link within {hours} hours and choose a password:\n{code_link('register', code)}\n\n"
         "The link works once. If you did not expect this, ignore this email.\n")


def send_reset(to: str, code: str) -> None:
    send(to, "Reset your SNAPTIX password",
         "An administrator issued a code to reset your SNAPTIX password.\n\n"
         f"Open this link within 24 hours to choose a new password:\n{code_link('reset-password', code)}\n\n"
         "The link works once. If you did not ask for this, tell your administrator.\n")
