"""Outgoing email over SMTP (free with a Gmail App Password) and the branded templates we send.

Settings come from the dashboard (API Configuration > Email, stored in system_settings, password
encrypted) and fall back to SMTP_* in .env.
"""
from __future__ import annotations

import html
import logging
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.security import decrypt_secret
from ..db.models import SystemSetting

log = logging.getLogger("factory.email")
SMTP_KEY = "smtp"


class EmailError(RuntimeError):
    pass


@dataclass
class SmtpConfig:
    host: str
    port: int
    security: str
    username: str
    password: str
    from_email: str
    from_name: str
    source: str  # "dashboard" | "env" | "none"

    @property
    def configured(self) -> bool:
        return bool(self.host and self.from_email and (self.password or not self.username))


def smtp_config(s: Session) -> SmtpConfig:
    env = get_settings()
    row = s.get(SystemSetting, SMTP_KEY)
    v = (row.value or {}) if row else {}
    pwd = decrypt_secret(row.secret_enc) if row and row.secret_enc else ""
    if row and v.get("host") and v.get("username") and pwd:
        return SmtpConfig(host=v["host"], port=int(v.get("port") or 587), security=v.get("security") or "starttls",
                          username=v["username"], password=pwd, from_email=v.get("from_email") or v["username"],
                          from_name=v.get("from_name") or env.smtp_from_name, source="dashboard")
    cfg = SmtpConfig(host=env.smtp_host, port=env.smtp_port, security=env.smtp_security, username=env.smtp_username,
                     password=env.smtp_password, from_email=env.smtp_from_email or env.smtp_username,
                     from_name=env.smtp_from_name, source="env")
    if not (cfg.configured and cfg.username):
        cfg.source = "none"
    return cfg


def email_ready(s: Session) -> bool:
    return smtp_config(s).source != "none"


def deliver(cfg: SmtpConfig, to: str, subject: str, text: str, html_body: str) -> None:
    """Send one message. Raises EmailError with a readable reason."""
    msg = EmailMessage()
    msg["From"] = formataddr((cfg.from_name, cfg.from_email))
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain=cfg.from_email.split("@")[-1] or None)
    msg.set_content(text)
    msg.add_alternative(html_body, subtype="html")
    try:
        _deliver_once(cfg, cfg.port, cfg.security, msg)
    except smtplib.SMTPAuthenticationError as exc:
        raise EmailError("The mail server rejected the username or password. For Gmail, use a 16-letter App "
                         "Password (not your normal password) and make sure 2-Step Verification is on.") from exc
    except (smtplib.SMTPException, OSError) as exc:
        # Some networks (cloud servers especially) cut port 587; Gmail and most providers also take SSL on 465.
        if cfg.security == "starttls" and cfg.port == 587 and not isinstance(exc, smtplib.SMTPResponseException):
            log.warning("SMTP %s:587 failed (%s); retrying with SSL on port 465", cfg.host, exc)
            try:
                _deliver_once(cfg, 465, "ssl", msg)
                return
            except smtplib.SMTPAuthenticationError as exc2:
                raise EmailError("The mail server rejected the username or password. For Gmail, use a 16-letter "
                                 "App Password (not your normal password) and make sure 2-Step Verification is "
                                 "on.") from exc2
            except (smtplib.SMTPException, OSError) as exc2:
                raise EmailError(f"Could not send email via {cfg.host} on port 587 ({exc}) or 465 ({exc2}). "
                                 "The server may be blocking outgoing mail.") from exc2
        raise EmailError(f"Could not send email via {cfg.host}:{cfg.port}: {exc}") from exc


def _deliver_once(cfg: "SmtpConfig", port: int, security: str, msg: EmailMessage) -> None:
    ctx = ssl.create_default_context()
    if security == "ssl":
        server = smtplib.SMTP_SSL(cfg.host, port, timeout=20, context=ctx)
    else:
        server = smtplib.SMTP(cfg.host, port, timeout=20)
    with server:
        server.ehlo()
        if security == "starttls":
            server.starttls(context=ctx)
            server.ehlo()
        if cfg.username and server.has_extn("auth"):
            server.login(cfg.username, cfg.password.replace(" ", ""))
        server.send_message(msg)


def send(s: Session, to: str, subject: str, text: str, html_body: str) -> None:
    cfg = smtp_config(s)
    if cfg.source == "none":
        raise EmailError("Outgoing email is not set up yet. Add it in API Configuration > Email.")
    deliver(cfg, to, subject, text, html_body)


def send_quietly(to: str, subject: str, text: str, html_body: str) -> None:
    """Background-task variant: logs failures instead of raising (the HTTP response has already gone)."""
    from ..db.session import system_session
    try:
        with system_session() as s:
            send(s, to, subject, text, html_body)
    except Exception as exc:  # noqa: BLE001 - never crash a background task
        log.error("email to %s failed: %s", to, exc)


# ------------------------------------------------------------------------------------- templates
def _layout(title: str, intro: str, code: str | None, button: tuple[str, str] | None, outro: str) -> str:
    app = html.escape(get_settings().app_name)
    code_block = "" if not code else f"""
      <tr><td style="padding:8px 32px 0 32px">
        <div style="font-size:13px;color:#6b7280;margin-bottom:8px">Your code</div>
        <div style="font-family:'SFMono-Regular',Consolas,monospace;font-size:34px;font-weight:700;letter-spacing:10px;
                    color:#111827;background:#f3f0ff;border:1px solid #e4dcff;border-radius:12px;padding:16px 0;text-align:center">{html.escape(code)}</div>
      </td></tr>"""
    button_block = "" if not button else f"""
      <tr><td style="padding:24px 32px 0 32px" align="center">
        <a href="{html.escape(button[1], quote=True)}" style="display:inline-block;background:#6d28d9;color:#ffffff;text-decoration:none;
           font-weight:600;font-size:15px;padding:13px 28px;border-radius:10px">{html.escape(button[0])}</a>
        <div style="font-size:12px;color:#9ca3af;margin-top:12px;word-break:break-all">Or paste this link into your browser:<br>
          <a href="{html.escape(button[1], quote=True)}" style="color:#6d28d9">{html.escape(button[1])}</a></div>
      </td></tr>"""
    return f"""<!doctype html><html><body style="margin:0;background:#f4f5fb;font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f5fb;padding:32px 12px"><tr><td align="center">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:520px;background:#ffffff;border-radius:16px;overflow:hidden;border:1px solid #e5e7eb">
    <tr><td style="background:linear-gradient(135deg,#6d28d9,#4f46e5);padding:22px 32px;color:#ffffff;font-weight:700;font-size:17px">{app}</td></tr>
    <tr><td style="padding:28px 32px 0 32px">
      <h1 style="margin:0 0 10px 0;font-size:21px;color:#111827">{html.escape(title)}</h1>
      <p style="margin:0;font-size:15px;line-height:1.6;color:#374151">{intro}</p>
    </td></tr>{code_block}{button_block}
    <tr><td style="padding:24px 32px 28px 32px;font-size:13px;line-height:1.6;color:#6b7280">{outro}</td></tr>
  </table>
  <div style="font-size:12px;color:#9ca3af;margin-top:16px">Sent by {app}. This is an automated message, replies are not read.</div>
</td></tr></table></body></html>"""


def verification_email(first_name: str, code: str, link: str, minutes: int) -> tuple[str, str, str]:
    name = first_name or "there"
    subject = f"{code} is your verification code"
    text = (f"Hi {name},\n\nWelcome to {get_settings().app_name}! Confirm your email address with this code:\n\n"
            f"    {code}\n\nor open this link:\n{link}\n\nThe code and link expire in {minutes} minutes.\n"
            "If you did not create an account, you can ignore this email.\n")
    body = _layout("Confirm your email address",
                   f"Hi {html.escape(name)}, welcome aboard! Enter this code on the verification page, or click the button below.",
                   code, ("Verify my email", link),
                   f"The code and link expire in {minutes} minutes. If you did not create an account, you can safely ignore this email.")
    return subject, text, body


def reset_email(first_name: str, code: str, link: str, minutes: int) -> tuple[str, str, str]:
    name = first_name or "there"
    subject = f"{code} is your password reset code"
    text = (f"Hi {name},\n\nWe received a request to reset your password. Use this code:\n\n    {code}\n\n"
            f"or open this link:\n{link}\n\nThe code and link expire in {minutes} minutes.\n"
            "If you did not ask for this, ignore this email: your password stays the same.\n")
    body = _layout("Reset your password",
                   f"Hi {html.escape(name)}, we received a request to reset your password. Use this code or the button below.",
                   code, ("Choose a new password", link),
                   f"The code and link expire in {minutes} minutes. If you did not ask for this, ignore this email: your password stays the same.")
    return subject, text, body


def already_registered_email(first_name: str, login_link: str, reset_link: str) -> tuple[str, str, str]:
    name = first_name or "there"
    subject = "You already have an account"
    text = (f"Hi {name},\n\nSomeone (hopefully you) tried to sign up with this email, but it already has an account.\n"
            f"Sign in: {login_link}\nForgot your password? {reset_link}\n\nIf this was not you, no action is needed.\n")
    body = _layout("You already have an account",
                   f"Hi {html.escape(name)}, someone (hopefully you) tried to create an account with this email address, but one already exists.",
                   None, ("Sign in", login_link),
                   f'Forgot your password? <a href="{html.escape(reset_link, quote=True)}" style="color:#6d28d9">Reset it here</a>. '
                   "If this was not you, no action is needed.")
    return subject, text, body


ROLE_LABELS = {"owner": "Owner", "admin": "Administrator", "publisher": "Publisher", "editor": "Editor",
               "analyst": "Analyst"}


def invitation_email(inviter: str, workspace: str, role: str, link: str, days: int) -> tuple[str, str, str]:
    app_name = get_settings().app_name
    label = ROLE_LABELS.get(role, role)
    subject = f"{inviter} invited you to {workspace} on {app_name}"
    text = (f"Hi,\n\n{inviter} invited you to join the workspace \"{workspace}\" on {app_name} as {label}.\n"
            f"Accept the invitation: {link}\n\nThe link works for {days} days. "
            "If you were not expecting this, you can ignore this email.\n")
    body = _layout(f"Join {workspace}",
                   f"{html.escape(inviter)} invited you to join the workspace <b>{html.escape(workspace)}</b> "
                   f"as <b>{html.escape(label)}</b>.",
                   None, ("Accept invitation", link),
                   f"The link works for {days} days. If you were not expecting this, you can ignore this email.")
    return subject, text, body


def smtp_test_email() -> tuple[str, str, str]:
    subject = f"{get_settings().app_name}: test email"
    text = "Your outgoing email works. Sign-up codes and password resets will be sent from this address.\n"
    body = _layout("Email is working", "Your outgoing email is set up correctly. Sign-up codes and password "
                   "reset emails will be sent from this address.", None, None, "You can close this email.")
    return subject, text, body
