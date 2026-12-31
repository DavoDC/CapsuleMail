# CapsuleMail

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/davodc)

Write a letter to your future self, pick when it should arrive, and forget about it. CapsuleMail is a small local web app that emails it to you on that day. No SaaS account, no paid tier, no delay limit.

*Inspired by D-Mail from Steins;Gate.*

## Why

| Service | Problem |
|---------|---------|
| futureme.org | Now paid-only |
| emailfuture.com | Manual confirmation click every time; dated UX |
| later.io | Free tier capped at 1 year |
| Boomerang | Only delays drafts, no standalone scheduling |

## Start

```bash
pip install -r config/requirements.txt
```

Double-click `scripts\run-app.bat` (or run `python src/web.py` on any system) and open <http://localhost:8480/>.

1. Create `config/email.json` (git-ignored): `{"provider": "gmail", "email": "", "app_password": "", "recipient": ""}`. `provider` is `gmail` or `outlook`; a blank `recipient` means the sending address. Then open **Setup** and press **Send test email**.
2. On **Write**, write a letter, choose 1 month, 6 months, 1 year, 5 years or any date, press **Seal letter**.

**Sent** lists waiting and delivered letters by subject and date. Reading one takes three confirmations, so you do not peek by accident. **Cancel** moves a letter to a `cancelled` folder; nothing is deleted.

**Setup** shows whether delivery will work. **Check again** signs in to your mail server without sending anything, and the app does the same once a day.

**Letters are only delivered while CapsuleMail is running.** It checks every hour, and sends anything overdue as soon as it starts. On Windows, this starts it at logon and restarts it within 5 minutes if it dies:

```bash
python src/web.py --autostart on
```

**Quit** in the tray menu, or `python src/web.py --stop`, keeps it stopped until you start it again. It is local only: the server listens on this computer and nowhere else.

## Command line

The same letters, without opening the page. A letter queued here shows under **Sent** within seconds, even in a page that is already open, and the running app delivers it.

```bash
python src/cli.py add --subject "Hello" --date 2031-05-10 --body-file letter.txt   # or pipe the body in
python src/cli.py list
python src/cli.py cancel <id from list>
python src/cli.py send-now --subject "Hello" --body-file letter.txt --yes          # emails it immediately
python src/cli.py compose --subject "Hello" --date 2031-05-10 --body-file letter.txt  # drafts it for the Write tab
python src/cli.py compose --show                                                   # prints the drafted letter as it is now, your edits included
python src/cli.py compose --clear                                                  # removes the drafted letter
```

**Compose** is the preferred way to have a letter written for you. The letter appears in the **Write** tab with a note that it was drafted, and nothing is queued. You read it, change anything you like, and press **Seal letter**; only that queues it. A new draft replaces the old one. Sealing the drafted letter also clears the saved answers from **Questions**.

Claude and you can edit the draft together, live. Your changes to the subject, letter and date save back to the draft about a second after you stop typing, and a new draft from Claude appears in the open page within a couple of seconds, without a reload. If you have typed something the page has not saved yet, it asks before replacing your text; a version you decline is not asked about again. A save based on an older draft is refused, so it never overwrites a newer version. Claude reads the draft with `compose --show` before changing it, so your edits are kept.

Add `--json` for machine-readable output.

## Questions and drafts

The **Questions** tab, next to **Write**, has one box per prompt. Answers save as you type, or straight away with **Save** or Ctrl+S, and the **Write** tab is unchanged. `src/questions.md` holds generic prompts, one `## Heading` each with a line under it. To use your own prompts, copy it to `data/questions.md` (git-ignored); that file is used instead. Answers are saved in `data/draft.json`, keyed by heading, so editing the prompts never moves an answer to a different question. Answers whose heading was removed are kept in the tab under their old heading.

```bash
python src/cli.py draft                 # print the saved answers as "## Heading" + text
python src/cli.py draft --clear         # move the draft aside to data/draft.cleared.json
python src/cli.py add ... --clear-draft # also clear the draft once the letter is queued
```

## Email accounts

Gmail works with an [app password](https://myaccount.google.com/apppasswords). Outlook.com has been turning password sign-in off for mail programs, so it may refuse one.

## Your letters are files

Each letter is a markdown file named `futureme-letter-WRITTEN-SEND-SENDDATE.md`, for example `futureme-letter-2026-05-10-SEND-2031-05-10.md`. You can also drop your own files in the folder; anything with `SEND-YYYY-MM-DD` at the end of its name is picked up. A `Subject:` line sets the email subject. After delivery the file gets a `Status: Delivered` header and a line is added to `data/logs/deliveries.csv`.

The folder is `data/letters` unless `config/config.yaml` says otherwise (see `config/config.example.yaml`). Your app password lives in `config/email.json`, in plain text and git-ignored.

Without the web page, `python src/main.py` runs the sender alone.

## Check

```bash
python scripts/verify.py
```

## License

MIT
