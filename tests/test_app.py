"""Tests for the web app: letter store, settings and the request guard."""

import json
import sys
import threading
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
import scheduler
import service
import web
from sender import parse_letter

TOMORROW = (date.today() + timedelta(days=1)).isoformat()


@pytest.fixture
def app(tmp_path):
    return service.App(config_path=tmp_path / "config.yaml", root=tmp_path)


def _ready(app, email="a@example.com"):
    mail = {"provider": "gmail", "email": email, "app_password": "pw", "recipient": ""}
    app.email_path.write_text(json.dumps(mail), encoding="utf-8")


class TestLetters:
    def test_create_then_list(self, app):
        app.create_letter("Hello there", "Dear me", TOMORROW)
        [letter] = app.letters()
        assert (letter["subject"], letter["send_date"], letter["sent"]) == ("Hello there", TOMORROW, False)
        assert app.read_letter(letter["id"])["body"] == "Dear me"

    def test_two_letters_same_day_do_not_overwrite(self, app):
        app.create_letter("One", "a", TOMORROW)
        app.create_letter("Two", "b", TOMORROW)
        assert sorted(x["subject"] for x in app.letters()) == ["One", "Two"]

    @pytest.mark.parametrize("subject,body,when", [
        ("", "x", TOMORROW), ("x", "  ", TOMORROW), ("x", "y", "nonsense"),
        ("x", "y", date.today().isoformat()),
    ])
    def test_create_rejects_bad_input(self, app, subject, body, when):
        with pytest.raises(ValueError):
            app.create_letter(subject, body, when)

    def test_cancel_moves_file_and_keeps_it(self, app):
        app.create_letter("Bye", "x", TOMORROW)
        app.cancel_letter(app.letters()[0]["id"])
        assert app.letters() == []
        assert len(list((app.letters_dir() / "cancelled").glob("*.md"))) == 1

    @pytest.mark.parametrize("bad", ["../secret-SEND-2030-01-01.md", "nope.md", ""])
    def test_unknown_or_traversing_id_is_rejected(self, app, bad):
        with pytest.raises(ValueError):
            app.read_letter(bad)


class TestNothingIsLost:
    """A kill or restart in the middle of a write must not damage a letter."""

    def test_interrupted_delivery_mark_keeps_the_letter(self, app):
        app.create_letter("Keep", "precious words", TOMORROW)
        path = app.letters_dir() / app.letters()[0]["id"]
        before = path.read_text(encoding="utf-8")
        with patch("scheduler.os.replace", side_effect=OSError("killed")), pytest.raises(OSError):
            scheduler.mark_delivered(str(path), "now")
        assert path.read_text(encoding="utf-8") == before

    def test_interrupted_save_leaves_no_half_letter(self, app):
        with patch("scheduler.os.replace", side_effect=OSError("killed")), pytest.raises(OSError):
            app.create_letter("Half", "x", TOMORROW)
        assert app.letters() == []


class TestSettings:
    def test_not_ready_without_config(self, app):
        assert app.settings()["ready"] is False

    def test_password_is_never_returned(self, app):
        _ready(app)
        settings = app.settings()
        assert settings["ready"] and settings["has_password"]
        assert "pw" not in json.dumps(settings)

    def test_blank_recipient_means_the_sending_address(self, app):
        _ready(app, "b@example.com")
        assert app.config()["recipients"]["primary"] == "b@example.com"


class TestSending:
    def test_due_letter_is_sent_once(self, app):
        _ready(app)
        path = app.letters_dir() / "futureme-letter-2020-01-01-SEND-2021-01-01.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("Subject: Old\n\nhi", encoding="utf-8")
        with patch("main.send_letter") as send, patch("service.check_login"):
            app.send_due()
            app.send_due()
        assert send.call_count == 1
        assert app.letters()[0]["sent"] is True

    def test_nothing_is_sent_when_not_set_up(self, app):
        with patch("main.send_letter") as send:
            app.send_due()
        send.assert_not_called()


class TestParseLetter:
    def test_subject_line_wins_and_leaves_the_body(self):
        assert parse_letter("Subject: Hi\n\nBody", "a-SEND-2030-01-01.md") == ("Hi", "Body")

    def test_bold_subject_after_a_header(self):
        subject, _ = parse_letter("# Note\n\n**Subject: Trip**\n\nx", "a.md")
        assert subject == "Trip"

    def test_falls_back_to_file_name_and_drops_status(self):
        assert parse_letter("Status: Delivered x\nBody", "my-note.md") == ("My Note", "Body")


@pytest.fixture
def server(app):
    httpd = web.make_server(app, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def _call(url, data=None, headers=None):
    request = urllib.request.Request(url, data=None if data is None else json.dumps(data).encode(), headers=headers or {})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=5) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8")


class TestServer:
    def test_state_and_page(self, server):
        status, body = _call(server + "/state.json")
        assert status == 200 and json.loads(body)["schema_version"] == 1
        assert _call(server + "/")[0] == 200

    def test_foreign_host_is_refused(self, server):
        assert _call(server + "/state.json", headers={"Host": "evil.example"})[0] == 403

    def test_write_needs_the_token(self, server, app):
        body = {"subject": "s", "body": "b", "send_date": TOMORROW}
        assert _call(server + "/api/letters", body, {"Content-Type": "application/json"})[0] == 403
        assert app.letters() == []
        token = json.loads(_call(server + "/state.json")[1])["token"]
        status, _ = _call(server + "/api/letters", body, {"Content-Type": "application/json", "X-Token": token})
        assert status == 200 and len(app.letters()) == 1

    def test_fixture_never_touches_real_letters(self, server, app):
        status, body = _call(server + "/state.json?fixture=full")
        assert status == 200 and json.loads(body)["letters"] and app.letters() == []

    def test_unknown_path(self, server):
        assert _call(server + "/../config/config.yaml")[0] == 404
