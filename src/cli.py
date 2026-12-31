"""Queue, list and cancel letters without opening the web page.

python src/cli.py add --subject S --date YYYY-MM-DD [--body-file F]   body from stdin without --body-file
python src/cli.py list
python src/cli.py cancel ID
python src/cli.py send-now --subject S --yes [--body-file F]          emails it straight away
python src/cli.py draft [--clear]                                     answers saved in the draft
python src/cli.py compose --subject S --date YYYY-MM-DD --body-file F  drafts a letter for the Write tab
python src/cli.py compose --clear                                     removes the drafted letter
python src/cli.py compose --show                                      prints the drafted letter as it is now, the user's edits included

Add --json to any command. Queued letters are delivered by the running app, never by this command.
add --clear-draft also clears the draft once the letter is queued (only when the user says yes).
compose queues nothing: the user reviews, edits and seals the drafted letter in the Write tab.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import service


def _body(path: str | None) -> str:
    data = Path(path).read_bytes() if path else sys.stdin.buffer.read()
    return data.decode("utf-8-sig")


def _run(args, app: service.App) -> tuple[dict, str]:
    """Return the JSON result and the plain text one."""
    if args.command == "list":
        letters = app.letters()
        lines = [f"{x['send_date']}  {'sent' if x['sent'] else 'waiting'}  {x['subject']}  ({x['id']})"
                 for x in letters]
        return {"letters": letters}, "\n".join(lines) or "No letters."
    if args.command == "cancel":
        app.cancel_letter(args.id)
        return {"cancelled": args.id}, f"Cancelled {args.id}"
    if args.command == "add":
        name = app.create_letter(args.subject, _body(args.body_file), args.date, clear_draft=args.clear_draft)
        return {"id": name, "send_date": args.date}, f"Queued for {args.date}: {name}"
    if args.command == "compose":
        if args.show:  # what the Write tab holds now, the user's edits included
            letter = app.read_compose()
            if not letter:
                return {"letter": None}, "No drafted letter."
            text = f"Subject: {letter['subject']}\nDate: {letter['send_date']}\n\n{letter['body']}"
            return {"id": letter["id"], "subject": letter["subject"], "send_date": letter["send_date"],
                    "body": letter["body"]}, text
        if args.clear:
            cleared = app.clear_compose()
            return {"cleared": cleared}, "Drafted letter cleared." if cleared else "No drafted letter to clear."
        if not (args.subject and args.date and args.body_file):
            raise ValueError("compose needs --subject, --date and --body-file (or --show, or --clear).")
        letter = app.save_compose(args.subject, _body(args.body_file), args.date)
        text = f"Drafted for {letter['send_date']}. Review and seal it in the Write tab; nothing is queued."
        return {"id": letter["id"], "send_date": letter["send_date"]}, text
    if args.command == "draft":
        if args.clear:
            cleared = app.clear_draft()
            return {"cleared": cleared}, "Draft cleared." if cleared else "No draft to clear."
        pairs = app.draft_answers()
        text = "\n\n".join(f"## {heading}\n{answer.strip()}" for heading, answer in pairs)
        return {"answers": dict(pairs)}, text or "No draft answers."
    if not args.yes:
        raise ValueError("send-now emails the letter straight away: add --yes to confirm.")
    name = app.send_now(args.subject, _body(args.body_file))
    return {"id": name, "sent": True}, f"Sent: {name}"


def main(argv: list[str] | None = None, app: service.App | None = None) -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add", parents=[common], help="queue a letter for a date")
    add.add_argument("--date", required=True, help="YYYY-MM-DD, after today")
    add.add_argument("--clear-draft", action="store_true", help="also clear the draft once queued")
    now = commands.add_parser("send-now", parents=[common], help="email a letter straight away")
    now.add_argument("--yes", action="store_true", help="confirm sending")
    for writer in (add, now):
        writer.add_argument("--subject", required=True)
        writer.add_argument("--body-file", help="UTF-8 file; stdin when left out")
    commands.add_parser("list", parents=[common], help="waiting and sent letters")
    compose = commands.add_parser("compose", parents=[common], help="draft a letter for the Write tab, or --clear it")
    compose.add_argument("--subject")
    compose.add_argument("--date", help="YYYY-MM-DD, after today")
    compose.add_argument("--body-file", help="UTF-8 file with the letter")
    compose.add_argument("--clear", action="store_true", help="remove the drafted letter")
    compose.add_argument("--show", action="store_true", help="print the drafted letter as it is now")
    draft = commands.add_parser("draft", parents=[common], help="print the saved answers, or --clear them")
    draft.add_argument("--clear", action="store_true", help="move the draft to draft.cleared.json")
    cancel = commands.add_parser("cancel", parents=[common], help="move a letter to cancelled/")
    cancel.add_argument("id")
    args = parser.parse_args(argv)
    try:
        result, text = _run(args, app or service.App())
    except (ValueError, OSError) as error:
        if args.json:
            print(json.dumps({"error": str(error)}))
        else:
            print(f"error: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result) if args.json else text)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
