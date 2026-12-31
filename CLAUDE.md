# CapsuleMail

Local scheduled email: write letters in a one-page web app, or drop `.md` files in a folder; each is emailed on its date.

## Run

```
pip install -r config/requirements.txt
scripts\run-app.bat                 # web app on http://localhost:8480/ (sends due letters while running)
python src/web.py --check | --stop
python src/main.py                  # no web page: the sender alone
```

## Writing a letter with the user

No need to open the page:

1. Draft the letter together. Ask for the subject and the delivery date.
2. Show the full draft, subject and date. Queue only after the user says yes.
3. Save the body to a temporary file outside the repo, run `python src/cli.py add --subject "..." --date YYYY-MM-DD --body-file <file> --json`, then delete the file.
4. Confirm with `python src/cli.py list` and `python src/web.py --check` (letters are only delivered while the app runs; `--launch` starts it).

Personal prompts for a letter go in `data/questions.md` (git-ignored; `src/questions.md` is the generic default). The user answers them in the Questions tab, which autosaves to `data/draft.json`. Read the answers with `python src/cli.py draft` (`--json` works too). Queue with `add --clear-draft` only after the user's explicit yes; otherwise the draft stays. `draft --clear` moves it aside to `data/draft.cleared.json`.

`cancel <id>` moves a letter to `cancelled/`. `send-now --yes` emails immediately: only when the user asks for that send and says yes to it, every time. Never change the recipient. Existing letters are sealed surprises: do not open the files.

## Verify

```
python scripts/verify.py            # tests + headless Chrome over every page state
```

## Key paths

- `src/web.py` - server, request guard, lifecycle, hot reload (code restarts it, static files are read per request)
- `src/service.py` - letters, settings, sending
- `src/cli.py` - add, list, cancel, send-now, draft from the command line
- `src/questions.md` - the generic questions; `data/questions.md` (personal) replaces it when present
- `data/questions.md` - personal prompts (git-ignored)
- `data/draft.json` - saved answers, keyed by question heading (git-ignored)
- `src/scheduler.py` - file name dates and delivered header
- `src/sender.py` - subject parsing and SMTP
- `src/static/` - the page; design rules in `docs/DESIGN.md`
- `config/email.json` - address, app password, recipient (git-ignored, edited by hand)
- `config/config.yaml` - paths and schedule (git-ignored)
- `data/` - letters (default), logs, screenshots (git-ignored)

The web page and the command line are thin front ends: saving, validation and sending exist once, in `service.App`.

## Page state

`/state.json` (letters, settings without the password, last failure, token), `/api/build`, `?fixture=full|empty|setup`, `#setup`, `window.__debug.help()`.

## Safety rules

- Never commit `config/email.json`, `config/config.yaml` or anything in `data/`
- This repo is public and letters are personal: never commit a letter, a draft or any letter text
- The server binds loopback only; every write needs the per-launch token
- A test email uses a real SMTP connection: check the inbox before calling sending done
- Never send a test email unasked: say so before any send, delivery is already proven
