# CapsuleMail

Local scheduled email: write letters in a one-page web app, or drop `.md` files in a folder; each is emailed on its date.

## Run

```
pip install -r config/requirements.txt
scripts\run-app.bat                 # web app on http://localhost:8480/ (sends due letters while running)
python src/web.py --check | --stop
python src/main.py                  # no web page: the sender alone
```

## Verify

```
python scripts/verify.py            # tests + headless Chrome over every page state
```

## Key paths

- `src/web.py` - server, request guard, lifecycle, hot reload (code restarts it, static files are read per request)
- `src/service.py` - letters, settings, sending
- `src/scheduler.py` - file name dates and delivered header
- `src/sender.py` - subject parsing and SMTP
- `src/static/` - the page; design rules in `docs/DESIGN.md`
- `config/email.json` - address, app password, recipient (git-ignored, edited by hand)
- `config/config.yaml` - paths and schedule (git-ignored)
- `data/` - letters (default), logs, screenshots (git-ignored)

## Page state

`/state.json` (letters, settings without the password, last failure, token), `/api/build`, `?fixture=full|empty|setup`, `#setup`, `window.__debug.help()`.

## Safety rules

- Never commit `config/email.json`, `config/config.yaml` or anything in `data/`
- The server binds loopback only; every write needs the per-launch token
- A test email uses a real SMTP connection: check the inbox before calling sending done
