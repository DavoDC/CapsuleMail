"""What the web app can do: list, write and cancel letters, settings, sending."""

import hashlib
import json
import os
import smtplib
import threading
import time
import uuid
from datetime import date, datetime
from pathlib import Path

import yaml

import autostart
import main as daemon
from scheduler import get_pending_letters, parse_send_date, delivered, write_new
from sender import check_login, parse_letter, send_message

ROOT = Path(__file__).parent.parent
DEFAULT_QUESTIONS = Path(__file__).parent / "questions.md"


def parse_questions(text: str) -> dict:
    """A "# title", intro lines, then one "## Heading" per question with its prompt under it."""
    title, intro, questions, current = None, [], [], None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("## "):
            current = {"heading": line[3:].strip(), "prompt": []}
            questions.append(current)
        elif not line:
            continue
        elif line.startswith("# ") and current is None and title is None:
            title = line[2:].strip()
        elif current is None:
            intro.append(line)
        else:
            current["prompt"].append(line)
    return {"title": title or "Questions for a letter", "intro": "\n".join(intro),
            "questions": [{"heading": q["heading"], "prompt": " ".join(q["prompt"])} for q in questions]}


def _write_json(path: Path, data: dict) -> None:
    """Replace the file in one step, so a crash leaves the old file or the new one, never half of each."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    try:
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


class StaleDraft(ValueError):
    """An edit was based on a drafted letter that has since been replaced."""


class App:
    def __init__(self, config_path: Path | None = None, root: Path = ROOT):
        self.root = Path(root)
        self.config_path = Path(config_path or self.root / "config" / "config.yaml")
        self.lock = threading.Lock()
        self.draft_lock = threading.Lock()
        self.compose_lock = threading.Lock()
        self.health_path = self.root / "data" / "health.json"
        self.email_path = self.config_path.parent / "email.json"
        self.draft_path = self.root / "data" / "draft.json"
        self.cleared_path = self.root / "data" / "draft.cleared.json"
        self.compose_path = self.root / "data" / "letter.json"

    # settings

    def config(self) -> dict:
        data = {}
        if self.config_path.exists():
            data = yaml.safe_load(self.config_path.read_text(encoding="utf-8")) or {}
        for key in ("smtp", "recipients", "paths", "scheduling"):
            data.setdefault(key, {})
        if self.email_path.exists():
            try:
                mail = json.loads(self.email_path.read_text(encoding="utf-8-sig"))
            except ValueError:
                raise ValueError("config/email.json is not valid JSON.") from None
            data["smtp"].update(provider=mail.get("provider") or "gmail", email=mail.get("email", "").strip(),
                                app_password="".join(mail.get("app_password", "").split()))
            data["recipients"]["primary"] = mail.get("recipient", "").strip() or data["smtp"]["email"]
        for key, default in (("letters_dir", "data/letters"), ("logs_dir", "data/logs")):
            path = Path(data["paths"].get(key) or default)
            data["paths"][key] = str(path if path.is_absolute() else self.root / path)
        return data

    def letters_dir(self) -> Path:
        return Path(self.config()["paths"]["letters_dir"])

    def settings(self) -> dict:
        config = self.config()
        smtp = config["smtp"]
        email = smtp.get("email", "")
        password = smtp.get("app_password", "")
        placeholder = email.startswith("your.email") or password.startswith("xxxx")
        return {
            "provider": smtp.get("provider", "gmail"),
            "email": "" if placeholder else email,
            "recipient": "" if placeholder else config["recipients"].get("primary", ""),
            "has_password": bool(password) and not placeholder,
            "ready": bool(email and password) and not placeholder,
            "letters_dir": config["paths"]["letters_dir"],
        }

    # letters

    def _path(self, letter_id: str) -> Path:
        folder = self.letters_dir()
        path = folder / str(letter_id)
        if Path(str(letter_id)).name != letter_id or parse_send_date(path.name) is None or not path.is_file():
            raise ValueError("Letter not found.")
        return path

    def letters(self) -> list[dict]:
        result = []
        for path in self.letters_dir().glob("*.md"):
            when = parse_send_date(path.name)
            if when is None:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            result.append({
                "id": path.name,
                "subject": parse_letter(text, path.name)[0],
                "send_date": when.isoformat(),
                "days": (when - date.today()).days,
                "sent": text.startswith("Status: Delivered"),
            })
        return sorted(result, key=lambda item: (item["sent"], item["send_date"]))

    def read_letter(self, letter_id: str) -> dict:
        path = self._path(letter_id)
        subject, body = parse_letter(path.read_text(encoding="utf-8"), path.name)
        return {"subject": subject, "body": body}

    @staticmethod
    def _clean(subject: str, body: str) -> tuple[str, str]:
        subject = " ".join(str(subject).split())
        body = str(body).strip()
        if not subject:
            raise ValueError("Give your letter a subject.")
        if not body:
            raise ValueError("The letter is empty.")
        return subject, body

    @staticmethod
    def _letter(subject: str, body: str) -> str:
        return f"Subject: {subject}\n\n{body}\n"

    @staticmethod
    def _when(send_date) -> date:
        try:
            when = date.fromisoformat(str(send_date))
        except ValueError:
            raise ValueError("Pick a delivery date.") from None
        if when <= date.today():
            raise ValueError("The delivery date must be after today.")
        return when

    def create_letter(self, subject: str, body: str, send_date: str, clear_draft: bool = False,
                      compose_id: str = "") -> str:
        subject, body = self._clean(subject, body)
        name = self._save(self._when(send_date), self._letter(subject, body))
        if clear_draft:  # only when the caller asks: the draft is kept otherwise
            self.clear_draft()
        # Sealing the letter Claude drafted: that draft and its question answers are used up.
        if compose_id and self.clear_compose(only=compose_id):
            self.clear_draft()
        return name

    def _save(self, when: date, text: str) -> str:
        """Write a new letter file under a free name and return the name."""
        folder = self.letters_dir()
        folder.mkdir(parents=True, exist_ok=True)
        with self.lock:  # a restart waits for this
            number = 1
            while True:
                suffix = f"-{number}" if number > 1 else ""
                path = folder / f"futureme-letter-{date.today()}{suffix}-SEND-{when}.md"
                try:
                    write_new(path, text)
                    return path.name
                except FileExistsError:
                    number += 1

    def cancel_letter(self, letter_id: str) -> None:
        with self.lock:
            path = self._path(letter_id)
            target = path.parent / "cancelled"
            target.mkdir(exist_ok=True)
            path.replace(target / f"{datetime.now():%Y%m%d-%H%M%S}-{path.name}")

    # draft: answers to the questions, kept until a letter is queued from them

    def questions(self) -> dict:
        """The personal prompts in data/questions.md when that file exists, else the generic ones."""
        personal = self.root / "data" / "questions.md"
        source = personal if personal.is_file() else DEFAULT_QUESTIONS
        return parse_questions(source.read_text(encoding="utf-8-sig"))

    def _answers(self) -> dict:
        try:
            stored = json.loads(self.draft_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return {}
        answers = stored.get("answers") if isinstance(stored, dict) else None
        return answers if isinstance(answers, dict) else {}

    def draft_form(self) -> dict:
        """Title, intro and each question with its answer. Answers whose heading is gone are kept under extra."""
        questions = self.questions()
        answers = self._answers()
        headings = {q["heading"] for q in questions["questions"]}
        return {
            "title": questions["title"],
            "intro": questions["intro"],
            "questions": [{**q, "answer": answers.get(q["heading"], "")} for q in questions["questions"]],
            "extra": [{"heading": h, "answer": a} for h, a in answers.items() if h not in headings and a],
        }

    def draft_answers(self) -> list[tuple[str, str]]:
        """Non-empty answers in question order, then the kept ones."""
        form = self.draft_form()
        pairs = [(q["heading"], q["answer"]) for q in form["questions"]]
        pairs += [(x["heading"], x["answer"]) for x in form["extra"]]
        return [(heading, answer) for heading, answer in pairs if answer.strip()]

    def save_draft(self, answers) -> None:
        """Merge the given answers (keyed by question heading) into the draft and write it at once."""
        if not isinstance(answers, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in answers.items()):
            raise ValueError("Draft answers must be text, keyed by question heading.")
        with self.draft_lock:
            _write_json(self.draft_path, {"answers": {**self._answers(), **answers}})

    def clear_draft(self) -> bool:
        """Move the draft aside as its one backup (data/draft.cleared.json). True when there was one."""
        with self.draft_lock:
            if not self.draft_path.exists():
                return False
            os.replace(self.draft_path, self.cleared_path)
            return True

    # compose: a letter Claude drafted, shown in the Write tab; nothing is queued until the user seals it

    def _compose_letter(self, subject: str, body: str, send_date: str) -> dict:
        subject, body = self._clean(subject, body)
        return {"subject": subject, "body": body, "send_date": self._when(send_date).isoformat(),
                "id": uuid.uuid4().hex}

    def save_compose(self, subject: str, body: str, send_date: str) -> dict:
        """Keep one drafted letter under a new id, replacing any earlier draft. Queues nothing."""
        letter = self._compose_letter(subject, body, send_date)
        with self.compose_lock:
            _write_json(self.compose_path, letter)
        return letter

    def save_compose_edit(self, base_id: str, subject: str, body: str, send_date: str) -> dict:
        """The user's edit to the drafted letter. Kept only while it is based on the current id, so it never
        overwrites a newer version Claude drafted; the saved letter gets a new id."""
        letter = self._compose_letter(subject, body, send_date)
        with self.compose_lock:
            if self.read_compose().get("id") != base_id:
                raise StaleDraft("Claude has drafted a newer letter. Your edits were not saved.")
            _write_json(self.compose_path, letter)
        return letter

    def read_compose(self) -> dict:
        """The drafted letter, or {} when there is none."""
        try:
            stored = json.loads(self.compose_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return {}
        return stored if isinstance(stored, dict) and stored.get("id") else {}

    def clear_compose(self, only: str = "") -> bool:
        """Remove the drafted letter. With only=ID, remove it only when it still has that id. True when removed."""
        with self.compose_lock:
            if not self.compose_path.exists() or (only and self.read_compose().get("id") != only):
                return False
            self.compose_path.unlink()
            return True

    # sending

    def send_due(self) -> None:
        if not self.settings()["ready"]:
            return
        with self.lock:
            config = self.config()
            folder = config["paths"]["letters_dir"]
            if not Path(folder).is_dir() or not get_pending_letters(folder):
                return
            self.check_login(max_age=60)
            if (self._stored().get("login") or {}).get("ok"):
                daemon.poll(config)

    def send_now(self, subject: str, body: str) -> str:
        """Email a letter straight away and keep it as delivered. Nothing is saved if sending fails."""
        subject, body = self._clean(subject, body)
        config = self._send(subject, body)
        stamp = f"{datetime.now():%Y-%m-%d %H:%M:%S}"
        # Written already marked delivered, so the running app can never send it a second time.
        name = self._save(date.today(), delivered(self._letter(subject, body), stamp))
        daemon.log_delivery(config["paths"]["logs_dir"], name, "delivered", stamp)
        return name

    def _send(self, subject: str, body: str) -> dict:
        """Send one message now and return the config it went with."""
        if not self.settings()["ready"]:
            raise ValueError("Fill in your email settings first.")
        config = self.config()
        try:
            send_message(subject, body, config)
        except Exception as error:
            raise ValueError(f"Sending failed: {error}") from None
        return config

    def send_test(self) -> None:
        self._send("CapsuleMail test", "It works. Your future letters will arrive like this.")
        now = time.time()
        self._remember(tested=now, login={"ok": True, "at": now, "error": ""})

    # health

    def _details(self) -> dict:
        """What a stored result was proven with: the sign-in, and where mail goes."""
        config = self.config()
        sign_in = [config["smtp"].get(key, "") for key in ("provider", "email", "app_password")]
        return {"account": hashlib.sha256(json.dumps(sign_in).encode()).hexdigest(),
                "recipient": config["recipients"].get("primary", "")}

    def _stored(self) -> dict:
        try:
            stored = json.loads(self.health_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        now = self._details()
        if stored.get("account", now["account"]) != now["account"]:
            return {}
        if stored.get("recipient", now["recipient"]) != now["recipient"]:
            stored.pop("tested", None)
        return stored

    def _remember(self, **values) -> None:
        self.health_path.parent.mkdir(parents=True, exist_ok=True)
        self.health_path.write_text(json.dumps({**self._stored(), **values, **self._details()}), encoding="utf-8")

    def check_login(self, max_age: float = 0) -> None:
        """Prove the server accepts the password, without sending anything."""
        if not self.settings()["ready"]:
            return
        last = self._stored().get("login")
        # A refused password is never retried on its own: repeated bad sign-ins can get an account locked.
        if max_age and last and (last.get("refused") or (last["ok"] and time.time() - last["at"] < max_age)):
            return
        error, refused = "", False
        try:
            check_login(self.config())
        except smtplib.SMTPAuthenticationError:
            error, refused = "The server refused the app password.", True
        except (OSError, smtplib.SMTPException) as problem:
            error = f"Could not reach the mail server: {problem}"
        self._remember(login={"ok": not error, "at": time.time(), "error": error, "refused": refused})

    def health(self) -> dict:
        stored = self._stored()
        return {"login": stored.get("login"), "tested": stored.get("tested"),
                "autostart": autostart.enabled(), "folder": self.letters_dir().is_dir()}

    def last_failure(self) -> str:
        """The newest delivery log line if it was a failure, else empty."""
        log = Path(self.config()["paths"]["logs_dir"]) / "deliveries.csv"
        if not log.exists():
            return ""
        lines = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()
        return lines[-1] if lines and ",failed" in lines[-1].replace('"', "") else ""
