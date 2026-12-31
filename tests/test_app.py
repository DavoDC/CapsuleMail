"""Tests for the web app: letter store, settings and the request guard."""

import json
import re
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
        with patch("scheduler.os.link", side_effect=OSError("killed")), pytest.raises(OSError):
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


QUESTIONS_TEXT = """# Test prompts

Two invented lines of intro.
Second intro line.

## First topic
What happened first?

## Second topic
What came next,
over two lines?
"""


class TestDraft:
    def test_default_questions_file_ships_with_the_app(self, app):
        headings = [q["heading"] for q in app.draft_form()["questions"]]
        assert headings == ["Entertainment", "Gaming", "Music", "Projects", "Work", "People",
                            "Lifestyle and hobbies", "How you are", "Gratitude", "Looking ahead", "Anything else"]
        assert app.draft_form()["title"]

    def test_personal_questions_file_is_used_instead(self, app):
        (app.root / "data").mkdir()
        (app.root / "data" / "questions.md").write_text(QUESTIONS_TEXT, encoding="utf-8")
        form = app.draft_form()
        assert form["title"] == "Test prompts"
        assert form["intro"] == "Two invented lines of intro.\nSecond intro line."
        assert [(q["heading"], q["prompt"]) for q in form["questions"]] == [
            ("First topic", "What happened first?"),
            ("Second topic", "What came next, over two lines?"),
        ]
        assert all(q["answer"] == "" for q in form["questions"])

    def test_answers_are_keyed_by_heading_and_come_back(self, app):
        (app.root / "data").mkdir()
        (app.root / "data" / "questions.md").write_text(QUESTIONS_TEXT, encoding="utf-8")
        app.save_draft({"First topic": "Invented answer"})
        form = app.draft_form()
        assert form["questions"][0]["answer"] == "Invented answer"
        assert form["questions"][1]["answer"] == ""

    def test_save_writes_the_documented_file_shape(self, app):
        app.save_draft({"Gaming": "A game"})
        stored = json.loads((app.root / "data" / "draft.json").read_text(encoding="utf-8"))
        assert stored == {"answers": {"Gaming": "A game"}}

    def test_save_merges_and_keeps_answers_whose_heading_is_gone(self, app):
        app.save_draft({"Retired heading": "Still here", "Gaming": "old"})
        app.save_draft({"Gaming": "new"})
        form = app.draft_form()
        assert {"heading": "Retired heading", "answer": "Still here"} in form["extra"]
        gaming = next(q for q in form["questions"] if q["heading"] == "Gaming")
        assert gaming["answer"] == "new"

    def test_failed_save_keeps_the_old_draft(self, app):
        app.save_draft({"Gaming": "kept"})
        with patch("service.os.replace", side_effect=OSError("killed")), pytest.raises(OSError):
            app.save_draft({"Gaming": "lost?"})
        assert app.draft_form()["questions"][1]["answer"] == "kept"

    @pytest.mark.parametrize("bad", ["text", ["list"], {"Gaming": 5}, {5: "x"}])
    def test_bad_answers_are_refused(self, app, bad):
        with pytest.raises(ValueError):
            app.save_draft(bad)
        assert not (app.root / "data" / "draft.json").exists()

    def test_clear_moves_the_draft_to_one_backup(self, app):
        app.save_draft({"Gaming": "first"})
        assert app.clear_draft() is True
        assert not (app.root / "data" / "draft.json").exists()
        assert json.loads((app.root / "data" / "draft.cleared.json").read_text(encoding="utf-8"))["answers"] == {"Gaming": "first"}
        app.save_draft({"Gaming": "second"})
        app.clear_draft()
        assert json.loads((app.root / "data" / "draft.cleared.json").read_text(encoding="utf-8"))["answers"] == {"Gaming": "second"}

    def test_clear_with_no_draft_does_nothing(self, app):
        assert app.clear_draft() is False

    def test_queueing_keeps_the_draft_unless_asked(self, app):
        app.save_draft({"Gaming": "keep me"})
        app.create_letter("Queued", "x", TOMORROW)
        assert app.draft_form()["questions"][1]["answer"] == "keep me"

    def test_queueing_with_clear_draft_clears_it_after_saving(self, app):
        app.save_draft({"Gaming": "clear me"})
        app.create_letter("Queued", "x", TOMORROW, clear_draft=True)
        assert len(app.letters()) == 1
        assert not (app.root / "data" / "draft.json").exists()
        assert (app.root / "data" / "draft.cleared.json").exists()

    def test_answers_to_print_skip_empty_ones_in_question_order(self, app):
        app.save_draft({"Music": "Invented song", "Gaming": "", "Retired": "old note"})
        assert app.draft_answers() == [("Music", "Invented song"), ("Retired", "old note")]


class TestDraftServer:
    def test_get_returns_the_form(self, server):
        status, body = _call(server + "/api/draft")
        form = json.loads(body)
        assert status == 200 and form["questions"][0]["heading"] == "Entertainment"

    def test_post_needs_the_token(self, server, app):
        status, _ = _call(server + "/api/draft", {"answers": {"Gaming": "x"}}, {"Content-Type": "application/json"})
        assert status == 403 and not (app.root / "data" / "draft.json").exists()

    def test_post_saves_answers(self, server, app):
        token = json.loads(_call(server + "/state.json")[1])["token"]
        status, _ = _call(server + "/api/draft", {"answers": {"Gaming": "typed"}},
                          {"Content-Type": "application/json", "X-Token": token})
        assert status == 200
        assert json.loads(_call(server + "/api/draft")[1])["questions"][1]["answer"] == "typed"

    def test_post_with_bad_answers_is_a_400(self, server):
        token = json.loads(_call(server + "/state.json")[1])["token"]
        status, body = _call(server + "/api/draft", {"answers": "nope"},
                             {"Content-Type": "application/json", "X-Token": token})
        assert status == 400 and json.loads(body)["error"]


class TestQuestionsPage:
    """The Questions tab sits beside Write, which stays as it was; the page never builds HTML from data."""

    HTML = (web.STATIC / "index.html").read_text(encoding="utf-8")
    JS = (web.STATIC / "app.js").read_text(encoding="utf-8")

    def test_questions_tab_sits_after_write(self):
        assert self.HTML.index('id="nav-write"') < self.HTML.index('id="nav-questions"') < self.HTML.index('id="nav-sent"')
        assert 'id="tab-questions"' in self.HTML

    def test_write_tab_is_unchanged_in_name_and_form(self):
        assert '>Write</button>' in self.HTML and 'id="write"' in self.HTML

    def test_save_button_is_in_a_sticky_bar_above_the_form(self):
        assert self.HTML.index('id="draft-save"') < self.HTML.index('id="draft-form"')
        assert 'class="sticky"' in self.HTML

    def test_write_tab_bolds_the_subject_and_shows_the_whole_letter(self):
        css = (Path(__file__).resolve().parents[1] / "src" / "static" / "app.css").read_text(encoding="utf-8")
        assert "#subject { font-weight: 700;" in css
        assert "#view { white-space: pre-wrap;" in css
        page = (Path(__file__).resolve().parents[1] / "src" / "static" / "index.html").read_text(encoding="utf-8")
        assert 'id="view" contenteditable="plaintext-only"' in page
        assert '<textarea id="body" hidden>' in page

    def test_page_never_writes_data_as_html(self):
        assert "innerHTML" not in self.JS and "insertAdjacentHTML" not in self.JS and "outerHTML" not in self.JS


class TestCompose:
    """A letter Claude drafts for the Write tab: kept in data/letter.json, queued only when the user seals it."""

    def test_save_writes_the_compose_file(self, app):
        saved = app.save_compose("Invented subject", "Invented body", TOMORROW)
        stored = json.loads((app.root / "data" / "letter.json").read_text(encoding="utf-8"))
        assert stored == saved
        assert (stored["subject"], stored["body"], stored["send_date"]) == ("Invented subject", "Invented body", TOMORROW)
        assert stored["id"]

    def test_every_compose_gets_a_new_id(self, app):
        first = app.save_compose("a", "b", TOMORROW)["id"]
        second = app.save_compose("a", "b", TOMORROW)["id"]
        assert first != second

    def test_compose_queues_nothing(self, app):
        app.save_compose("Not yet", "Still a draft", TOMORROW)
        assert app.letters() == []

    @pytest.mark.parametrize("subject,body,when", [
        ("", "x", TOMORROW), ("x", "  ", TOMORROW), ("x", "y", "nonsense"),
        ("x", "y", date.today().isoformat()),
    ])
    def test_compose_rejects_what_create_letter_rejects(self, app, subject, body, when):
        with pytest.raises(ValueError):
            app.save_compose(subject, body, when)
        assert not (app.root / "data" / "letter.json").exists()

    def test_read_is_empty_when_nothing_is_drafted(self, app):
        assert app.read_compose() == {}

    def test_read_returns_the_saved_draft(self, app):
        saved = app.save_compose("Hi", "Body", TOMORROW)
        assert app.read_compose() == saved

    def test_clear_removes_the_draft_once(self, app):
        app.save_compose("Hi", "Body", TOMORROW)
        assert app.clear_compose() is True
        assert app.read_compose() == {}
        assert app.clear_compose() is False

    def test_clear_with_an_id_only_removes_that_draft(self, app):
        saved = app.save_compose("Hi", "Body", TOMORROW)
        assert app.clear_compose(only="someone-else") is False
        assert app.read_compose() == saved

    def test_sealing_the_drafted_letter_clears_draft_and_answers(self, app):
        app.save_draft({"Gaming": "invented answer"})
        saved = app.save_compose("Hi", "Body", TOMORROW)
        app.create_letter("Hi", "Body", TOMORROW, compose_id=saved["id"])
        assert len(app.letters()) == 1
        assert app.read_compose() == {}
        assert app.draft_answers() == []

    def test_sealing_something_else_keeps_the_draft_and_answers(self, app):
        app.save_draft({"Gaming": "kept"})
        saved = app.save_compose("Hi", "Body", TOMORROW)
        app.create_letter("Own", "typed", TOMORROW, compose_id="old-id")
        assert app.read_compose() == saved
        assert app.draft_answers() == [("Gaming", "kept")]

    def test_a_refused_seal_keeps_the_draft(self, app):
        saved = app.save_compose("Hi", "Body", TOMORROW)
        with pytest.raises(ValueError):
            app.create_letter("", "Body", TOMORROW, compose_id=saved["id"])
        assert app.read_compose() == saved

    def test_an_edit_based_on_the_current_id_gets_a_new_id(self, app):
        saved = app.save_compose("Hi", "Body", TOMORROW)
        edited = app.save_compose_edit(saved["id"], "Hi again", "The user's edit", TOMORROW)
        assert edited["id"] != saved["id"]
        assert app.read_compose() == edited
        assert (edited["subject"], edited["body"]) == ("Hi again", "The user's edit")

    def test_an_edit_based_on_an_old_id_is_refused_and_keeps_claudes_version(self, app):
        first = app.save_compose("Hi", "Body", TOMORROW)
        newer = app.save_compose("Hi", "Claude recomposed", TOMORROW)
        with pytest.raises(service.StaleDraft):
            app.save_compose_edit(first["id"], "Typed", "Typed over it", TOMORROW)
        assert app.read_compose() == newer

    def test_an_edit_with_no_draft_is_refused(self, app):
        with pytest.raises(service.StaleDraft):
            app.save_compose_edit("", "Typed", "Typed", TOMORROW)
        assert app.read_compose() == {}

    @pytest.mark.parametrize("subject,body,when", [
        ("", "x", TOMORROW), ("x", "  ", TOMORROW), ("x", "y", "nonsense"),
        ("x", "y", date.today().isoformat()),
    ])
    def test_an_edit_rejects_what_compose_rejects(self, app, subject, body, when):
        saved = app.save_compose("Hi", "Body", TOMORROW)
        with pytest.raises(ValueError):
            app.save_compose_edit(saved["id"], subject, body, when)
        assert app.read_compose() == saved

    def test_sealing_after_an_edit_clears_the_draft_with_the_new_id(self, app):
        saved = app.save_compose("Hi", "Body", TOMORROW)
        edited = app.save_compose_edit(saved["id"], "Hi", "Edited", TOMORROW)
        app.create_letter("Hi", "Edited", TOMORROW, compose_id=edited["id"])
        assert len(app.letters()) == 1 and app.read_compose() == {}


class TestComposePage:
    HTML = (web.STATIC / "index.html").read_text(encoding="utf-8")
    JS = (web.STATIC / "app.js").read_text(encoding="utf-8")

    def test_hint_exists_and_starts_hidden(self):
        assert re.search(r'<p[^>]*\bid="compose-hint"[^>]*\bhidden\b', self.HTML)

    def test_page_reads_the_draft_and_asks_before_replacing_text(self):
        assert "/api/compose" in self.JS and "confirm(" in self.JS

    def test_prefill_uses_the_existing_draft_keys(self):
        for key in ("draft-subject", "draft-body", "draft-date"):
            assert key in self.JS

    def test_applied_id_is_remembered_and_sealing_sends_it(self):
        assert "localStorage" in self.JS and "compose_id" in self.JS

    def test_status_line_for_saves_exists_and_starts_hidden(self):
        assert re.search(r'<p[^>]*\bid="compose-status"[^>]*\bhidden\b', self.HTML)

    def test_page_polls_the_draft_every_two_seconds_and_only_while_write_is_shown(self):
        assert "COMPOSE_POLL = 2000" in self.JS
        assert "setInterval(pollCompose, COMPOSE_POLL)" in self.JS
        assert 'function pollCompose' in self.JS and '$("tab-write").hidden' in self.JS

    def test_edits_are_saved_back_with_the_id_they_are_based_on(self):
        assert 'post("/api/compose"' in self.JS and "base_id" in self.JS
        assert "SAVE_DELAY" in self.JS

    def test_a_refused_save_is_shown_and_never_overwrites_claude(self):
        assert "error.status === 409" in self.JS

    def test_a_declined_version_is_remembered_and_not_asked_again(self):
        assert "compose-declined" in self.JS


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

    def test_compose_endpoint_is_empty_until_claude_drafts(self, server, app):
        assert json.loads(_call(server + "/api/compose")[1]) == {}
        saved = app.save_compose("Hi", "Body", TOMORROW)
        assert json.loads(_call(server + "/api/compose")[1]) == saved

    def test_edit_endpoint_saves_and_returns_the_new_letter(self, server, app):
        saved = app.save_compose("Hi", "Body", TOMORROW)
        token = json.loads(_call(server + "/state.json")[1])["token"]
        body = {"base_id": saved["id"], "subject": "Hi", "body": "Edited", "send_date": TOMORROW}
        status, reply = _call(server + "/api/compose", body, {"Content-Type": "application/json", "X-Token": token})
        reply = json.loads(reply)
        assert status == 200 and reply["id"] != saved["id"] and reply["body"] == "Edited"
        assert app.read_compose() == reply

    def test_edit_endpoint_needs_the_token(self, server, app):
        saved = app.save_compose("Hi", "Body", TOMORROW)
        body = {"base_id": saved["id"], "subject": "Hi", "body": "Edited", "send_date": TOMORROW}
        assert _call(server + "/api/compose", body, {"Content-Type": "application/json"})[0] == 403
        assert app.read_compose() == saved

    def test_stale_edit_endpoint_is_a_409_and_keeps_claudes_version(self, server, app):
        first = app.save_compose("Hi", "Body", TOMORROW)
        newer = app.save_compose("Hi", "Claude recomposed", TOMORROW)
        token = json.loads(_call(server + "/state.json")[1])["token"]
        body = {"base_id": first["id"], "subject": "Hi", "body": "Typed", "send_date": TOMORROW}
        status, reply = _call(server + "/api/compose", body, {"Content-Type": "application/json", "X-Token": token})
        assert status == 409 and "error" in json.loads(reply)
        assert app.read_compose() == newer

    def test_edit_endpoint_with_bad_input_is_a_400(self, server, app):
        saved = app.save_compose("Hi", "Body", TOMORROW)
        token = json.loads(_call(server + "/state.json")[1])["token"]
        body = {"base_id": saved["id"], "subject": "", "body": "Edited", "send_date": TOMORROW}
        assert _call(server + "/api/compose", body, {"Content-Type": "application/json", "X-Token": token})[0] == 400
        assert app.read_compose() == saved

    def test_seal_with_the_compose_id_clears_the_draft(self, server, app):
        app.save_compose("Hi", "Body", TOMORROW)
        compose_id = app.read_compose()["id"]
        token = json.loads(_call(server + "/state.json")[1])["token"]
        body = {"subject": "Hi", "body": "Body", "send_date": TOMORROW, "compose_id": compose_id}
        status, _ = _call(server + "/api/letters", body, {"Content-Type": "application/json", "X-Token": token})
        assert status == 200 and len(app.letters()) == 1 and app.read_compose() == {}

    def test_unknown_path(self, server):
        assert _call(server + "/../config/config.yaml")[0] == 404
