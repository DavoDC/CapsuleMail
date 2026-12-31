"""Delivery health (login without sending), build line and autostart."""

import json
import os
import smtplib
import sys
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
import autostart
import service
import web


class FakeSMTP:
    calls = []
    password_ok = True

    def __init__(self, host, port, timeout=None):
        FakeSMTP.calls = [("connect", host)]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def ehlo(self):
        pass

    def starttls(self, context=None):
        pass

    def login(self, user, password):
        if not FakeSMTP.password_ok:
            raise smtplib.SMTPAuthenticationError(535, b"bad")
        FakeSMTP.calls.append(("login", user))

    def sendmail(self, *args):
        raise AssertionError("a health check must never send")


@pytest.fixture
def app(tmp_path):
    app = service.App(config_path=tmp_path / "config.yaml", root=tmp_path)
    app.email_path.write_text('{"provider": "gmail", "email": "a@example.com", "app_password": "pw"}',
                              encoding="utf-8")
    FakeSMTP.password_ok = True
    with patch("sender.smtplib.SMTP", FakeSMTP):
        yield app


def test_check_logs_in_without_sending(app):
    app.check_login()
    assert FakeSMTP.calls == [("connect", "smtp.gmail.com"), ("login", "a@example.com")]
    assert app.health()["login"]["ok"] is True


def test_refused_password_is_recorded(app):
    FakeSMTP.password_ok = False
    app.check_login()
    login = app.health()["login"]
    assert login["ok"] is False and "password" in login["error"]


def test_recent_result_is_not_repeated(app):
    app.check_login()
    FakeSMTP.calls = []
    app.check_login(max_age=3600)
    assert FakeSMTP.calls == []


def test_refused_password_stops_automatic_sign_ins(app):
    app.create_letter("s", "b", "2999-01-01")
    due = app.letters_dir() / "futureme-letter-2000-01-01-SEND-2000-01-02.md"
    due.write_text("Subject: s\n\nb\n", encoding="utf-8")
    FakeSMTP.password_ok = False
    app.send_due()
    FakeSMTP.calls = []
    app.send_due()
    app.check_login(max_age=60)
    assert FakeSMTP.calls == []
    app.check_login()  # "Check again" is a person asking, so it does try
    assert FakeSMTP.calls


def test_password_pasted_into_email_json_is_used(app):
    app.check_login()
    path = app.config_path.parent / "email.json"
    path.write_text('{"provider": "gmail", "email": "c@example.com", "app_password": "ab cd", "recipient": ""}',
                    encoding="utf-8")
    later = app.health_path.stat().st_mtime + 5
    os.utime(path, (later, later))
    assert app.health()["login"] is None  # the old result was for other details
    config = app.config()
    assert config["smtp"]["app_password"] == "abcd"
    assert config["recipients"]["primary"] == "c@example.com"


def _save(app, **changes):
    mail = {"provider": "gmail", "email": "a@example.com", "app_password": "pw", "recipient": "", **changes}
    app.email_path.write_text(json.dumps(mail), encoding="utf-8")
    later = app.health_path.stat().st_mtime + 5
    os.utime(app.email_path, (later, later))


def test_saving_the_same_details_keeps_the_results(app):
    with patch("service.send_message"):
        app.send_test()
    _save(app)
    health = service.App(config_path=app.config_path, root=app.root).health()  # as after a restart
    assert health["tested"] and health["login"]["ok"]


def test_new_recipient_needs_a_new_test_but_keeps_the_sign_in(app):
    with patch("service.send_message"):
        app.send_test()
    _save(app, recipient="other@example.com")
    assert app.health()["tested"] is None
    assert app.health()["login"]["ok"]


def test_a_save_during_startup_still_restarts(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setattr(web, "SRC", tmp_path)
    monkeypatch.setattr(web, "STARTED", {tmp_path / "a.py": 0.0})  # loaded before the last save
    monkeypatch.setattr(web.time, "sleep", lambda seconds: None)
    httpd = MagicMock(restart=False)
    web.watch_and_restart(httpd, lambda: None)
    assert httpd.restart


def test_ensure_respects_a_deliberate_stop(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "STOPPED", tmp_path / "stopped")
    started = []
    monkeypatch.setattr(web, "running", lambda: False)
    monkeypatch.setattr(web, "launch", lambda open_page: started.append(open_page) or 0)
    web.ensure()
    web.mark_stopped()
    web.ensure()
    assert started == [False]


@pytest.mark.parametrize("flag", ["--ensure", "--launch --no-browser"])
def test_autostart_commands_never_open_a_console(flag):
    command = autostart.command(flag)
    assert "pythonw" in command and command.endswith(flag)


def test_build_line_today_and_older():
    now = datetime(2026, 12, 31, 18, 0)
    assert web.stamp("abc", datetime(2026, 12, 31, 17, 6), now) == "abc 5:06pm"
    assert web.stamp("abc+dirty", datetime(2026, 1, 2, 9, 0), now) == "abc+dirty 02/01/2026 9:00am"
