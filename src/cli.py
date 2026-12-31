"""Queue, list and cancel letters without opening the web page.

python src/cli.py add --subject S --date YYYY-MM-DD [--body-file F]   body from stdin without --body-file
python src/cli.py list
python src/cli.py cancel ID
python src/cli.py send-now --subject S --yes [--body-file F]          emails it straight away

Add --json to any command. Queued letters are delivered by the running app, never by this command.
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
        name = app.create_letter(args.subject, _body(args.body_file), args.date)
        return {"id": name, "send_date": args.date}, f"Queued for {args.date}: {name}"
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
    now = commands.add_parser("send-now", parents=[common], help="email a letter straight away")
    now.add_argument("--yes", action="store_true", help="confirm sending")
    for writer in (add, now):
        writer.add_argument("--subject", required=True)
        writer.add_argument("--body-file", help="UTF-8 file; stdin when left out")
    commands.add_parser("list", parents=[common], help="waiting and sent letters")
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
