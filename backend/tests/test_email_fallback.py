import smtplib

import pytest

from app.services import email as mail

real_deliver = mail.deliver  # conftest swaps mail.deliver for a fake in every test; keep the real one


def _cfg():
    return mail.SmtpConfig(host="smtp.gmail.com", port=587, security="starttls", username="me@gmail.com",
                           password="abcd efgh ijkl mnop", from_email="me@gmail.com", from_name="F", source="env")


def test_falls_back_to_ssl_465_when_587_is_cut(monkeypatch):
    calls = []

    def once(cfg, port, security, msg):
        calls.append((port, security))
        if port == 587:
            raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")

    monkeypatch.setattr(mail, "_deliver_once", once)
    real_deliver(_cfg(), "you@example.com", "Hi", "text", "<p>html</p>")
    assert calls == [(587, "starttls"), (465, "ssl")]


def test_wrong_password_does_not_retry(monkeypatch):
    calls = []

    def once(cfg, port, security, msg):
        calls.append(port)
        raise smtplib.SMTPAuthenticationError(535, b"bad credentials")

    monkeypatch.setattr(mail, "_deliver_once", once)
    with pytest.raises(mail.EmailError, match="App Password"):
        real_deliver(_cfg(), "you@example.com", "Hi", "text", "<p>html</p>")
    assert calls == [587]


def test_both_ports_blocked_says_so(monkeypatch):
    def once(cfg, port, security, msg):
        raise OSError(f"blocked {port}")

    monkeypatch.setattr(mail, "_deliver_once", once)
    with pytest.raises(mail.EmailError, match="587.*465"):
        real_deliver(_cfg(), "you@example.com", "Hi", "text", "<p>html</p>")
