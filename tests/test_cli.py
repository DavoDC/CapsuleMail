"""Tests for the command line: add, list, cancel and send-now."""

import io
import json
import sys
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
import cli
import scheduler
import service
import web

TOMORROW = (date.today() + timedelta(days=1)).isoformat()


@pytest.fixture
def app(tmp_path):
    return service.App(config_path=tmp_path / "config.yaml", root=tmp_path)


def _ready(app):
    mail = {"provider": "gmail", "email": "a@example.com", "app_password": "pw", "recipient": ""}
    app.email_path.write_text(json.dumps(mail), encoding="utf-8")


def run(app, capsys, *args, body=""):
    stdin = io.TextIOWrapper(io.BytesIO(body.encode("utf-8")), encoding="cp1252")
    with patch("sys.stdin", stdin):
        code = cli.main([*args, "--json"], app=app)
    return code, json.loads(capsys.readouterr().out)


def test_the_command_line_only_goes_through_the_app():
    """Saving, validating and sending live once, in service.App."""
    source = Path(cli.__file__).read_text(encoding="utf-8")
    imports = {line.split()[1] for line in source.splitlines() if line.startswith(("import ", "from "))}
    assert imports == {"argparse", "json", "sys", "pathlib", "service"}


def test_add_reads_utf8_from_stdin_then_lists_and_cancels(app, capsys):
    code, added = run(app, capsys, "add", "--subject", "Hi", "--date", TOMORROW, body="Dear me \u2615")
    assert (code, added["send_date"]) == (0, TOMORROW)
    assert app.read_letter(added["id"])["body"] == "Dear me \u2615"
    assert [x["id"] for x in run(app, capsys, "list")[1]["letters"]] == [added["id"]]
    assert run(app, capsys, "cancel", added["id"])[0] == 0
    assert run(app, capsys, "list")[1]["letters"] == []


def test_a_queued_letter_shows_as_waiting_in_the_web_page_state(app, capsys):
    added = run(app, capsys, "add", "--subject", "Hi", "--date", TOMORROW, body="x")[1]
    [letter] = web.state(app, "token")["letters"]
    assert (letter["id"], letter["subject"], letter["sent"]) == (added["id"], "Hi", False)


def test_add_reads_a_body_file_and_never_sends(app, capsys, tmp_path):
    _ready(app)  # conftest fails the test if anything opens a mail connection
    draft = tmp_path / "draft.txt"
    draft.write_text("\ufeffFrom a file", encoding="utf-8")
    code, added = run(app, capsys, "add", "--subject", "Hi", "--date", TOMORROW, "--body-file", str(draft))
    assert code == 0
    assert app.read_letter(added["id"])["body"] == "From a file"


@pytest.mark.parametrize("args", [
    ("add", "--subject", "Hi", "--date", date.today().isoformat()),
    ("add", "--subject", "Hi", "--date", TOMORROW, "--body-file", "missing.txt"),
    ("cancel", "nope.md"),
])
def test_bad_input_is_reported_not_raised(app, capsys, args):
    code, result = run(app, capsys, *args, body="x")
    assert code == 1 and result["error"]
    assert app.letters() == []


def test_plain_list_is_readable(app, capsys):
    app.create_letter("Hi there", "x", TOMORROW)
    assert cli.main(["list"], app=app) == 0
    out = capsys.readouterr().out
    assert TOMORROW in out and "waiting" in out and "Hi there" in out


def test_send_now_needs_yes(app, capsys):
    _ready(app)
    with patch("service.send_message") as send:
        code, result = run(app, capsys, "send-now", "--subject", "Now", body="x")
    assert code == 1 and "--yes" in result["error"]
    send.assert_not_called()


def test_send_now_sends_once_and_records_it_as_delivered(app, capsys):
    _ready(app)
    with patch("service.send_message") as send:
        code, sent = run(app, capsys, "send-now", "--subject", "Now", "--yes", body="Hello")
    assert code == 0
    assert send.call_args[0][:2] == ("Now", "Hello")
    [letter] = app.letters()
    assert (letter["id"], letter["sent"]) == (sent["id"], True)
    assert scheduler.get_pending_letters(str(app.letters_dir())) == []
    assert "delivered" in (app.root / "data" / "logs" / "deliveries.csv").read_text(encoding="utf-8")


def test_send_now_failure_saves_nothing(app, capsys):
    _ready(app)
    with patch("service.send_message", side_effect=OSError("offline")):
        code, result = run(app, capsys, "send-now", "--subject", "Now", "--yes", body="x")
    assert code == 1 and "offline" in result["error"]
    assert app.letters() == []


def test_add_clear_draft_empties_the_draft_only_when_asked(app, capsys):
    app.save_draft({"Gaming": "invented"})
    run(app, capsys, "add", "--subject", "Hi", "--date", TOMORROW, body="x")
    assert app.draft_answers() == [("Gaming", "invented")]
    run(app, capsys, "add", "--subject", "Yes", "--date", TOMORROW, "--clear-draft", body="x")
    assert app.draft_answers() == []
    assert (app.root / "data" / "draft.cleared.json").exists()


def test_draft_prints_non_empty_answers_as_headings(app, capsys):
    app.save_draft({"Music": "Invented song", "Gaming": ""})
    assert cli.main(["draft"], app=app) == 0
    assert capsys.readouterr().out == "## Music\nInvented song\n"


def test_draft_json_lists_answers(app, capsys):
    app.save_draft({"Music": "Invented song"})
    code, result = run(app, capsys, "draft")
    assert code == 0 and result == {"answers": {"Music": "Invented song"}}


def test_empty_draft_says_so(app, capsys):
    assert cli.main(["draft"], app=app) == 0
    assert "No draft answers." in capsys.readouterr().out


def test_draft_clear_moves_it_aside(app, capsys):
    app.save_draft({"Music": "Invented song"})
    code, result = run(app, capsys, "draft", "--clear")
    assert code == 0 and result == {"cleared": True}
    assert app.draft_answers() == []
    code, result = run(app, capsys, "draft", "--clear")
    assert code == 0 and result == {"cleared": False}


def test_compose_saves_a_draft_and_queues_nothing(app, capsys, tmp_path):
    body_file = tmp_path / "draft.txt"
    body_file.write_text("Dear me", encoding="utf-8")
    code, result = run(app, capsys, "compose", "--subject", "Hi", "--date", TOMORROW, "--body-file", str(body_file))
    assert (code, result["send_date"]) == (0, TOMORROW)
    assert app.read_compose()["id"] == result["id"] and app.read_compose()["body"] == "Dear me"
    assert app.letters() == []


def test_compose_without_a_body_file_is_refused(app, capsys):
    code, result = run(app, capsys, "compose", "--subject", "Hi", "--date", TOMORROW)
    assert code == 1 and "--body-file" in result["error"]
    assert app.read_compose() == {}


def test_compose_clear_removes_the_draft(app, capsys, tmp_path):
    body_file = tmp_path / "draft.txt"
    body_file.write_text("x", encoding="utf-8")
    run(app, capsys, "compose", "--subject", "Hi", "--date", TOMORROW, "--body-file", str(body_file))
    assert run(app, capsys, "compose", "--clear") == (0, {"cleared": True})
    assert run(app, capsys, "compose", "--clear") == (0, {"cleared": False})


def test_a_name_taken_by_another_process_is_not_overwritten(app):
    first = app.letters_dir() / app.create_letter("One", "a", TOMORROW)
    with pytest.raises(FileExistsError):
        scheduler.write_new(first, "other")
    assert "One" in first.read_text(encoding="utf-8")
    assert list(app.letters_dir().glob("*.tmp")) == []
    second = app.create_letter("Two", "b", TOMORROW)
    assert second != first.name and len(app.letters()) == 2


def test_compose_show_prints_the_draft_with_the_users_edits(app, capsys, tmp_path):
    body_file = tmp_path / "draft.txt"
    body_file.write_text("Claude's text", encoding="utf-8")
    run(app, capsys, "compose", "--subject", "Hi", "--date", TOMORROW, "--body-file", str(body_file))
    draft = app.read_compose()
    app.save_compose_edit(draft["id"], "Hi, edited", "The user's words", TOMORROW)
    code, result = run(app, capsys, "compose", "--show")
    assert code == 0
    assert (result["subject"], result["send_date"], result["body"]) == ("Hi, edited", TOMORROW, "The user's words")
    assert result["id"] == app.read_compose()["id"]
    assert app.read_compose()["body"] == "The user's words"


def test_compose_show_text_gives_subject_date_then_body(app, capsys):
    app.save_compose("Hi", "Dear me", TOMORROW)
    assert cli.main(["compose", "--show"], app=app) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[:3] == ["Subject: Hi", f"Date: {TOMORROW}", ""]
    assert "\n".join(lines[3:]).strip() == "Dear me"


def test_compose_show_with_no_draft_says_so(app, capsys):
    assert run(app, capsys, "compose", "--show") == (0, {"letter": None})
