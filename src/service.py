"""What the web app can do: list, write and cancel letters, settings, sending."""

import json
import re
import smtplib
import threading
import time
from datetime import date, datetime
from pathlib import Path

import yaml

import autostart
import main as daemon
from scheduler import get_pending_letters, parse_send_date
from sender import check_login, parse_letter, send_message

ROOT = Path(__file__).parent.parent
PROVIDERS = ("gmail", "outlook")


class App:
    def __init__(self, config_path: Path | None = None, root: Path = ROOT):
        self.root = Path(root)
        self.config_path = Path(config_path or self.root / "config" / "config.yaml")
        self.lock = threading.Lock()
        self.health_path = self.root / "data" / "health.json"
        self.email_path = self.config_path.parent / "email.json"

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

    def save_settings(self, values: dict) -> None:
        provider = values.get("provider", "gmail")
        email = str(values.get("email", "")).strip()
        recipient = str(values.get("recipient", "")).strip() or email
        password = str(values.get("app_password", "")).strip()
        if provider not in PROVIDERS:
            raise ValueError("Choose Gmail or Outlook.")
        for address in (email, recipient):
            if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", address):
                raise ValueError("That does not look like an email address.")
        mail = {"provider": provider, "email": email, "recipient": recipient,
                "app_password": password or self.config()["smtp"].get("app_password", "")}
        self.email_path.parent.mkdir(parents=True, exist_ok=True)
        self.email_path.write_text(json.dumps(mail, indent=2) + "\n", encoding="utf-8")
        if self.config_path.exists():  # one place for the password
            stored = yaml.safe_load(self.config_path.read_text(encoding="utf-8")) or {}
            stored.pop("smtp", None)
            stored.pop("recipients", None)
            self.config_path.write_text(yaml.safe_dump(stored, sort_keys=False), encoding="utf-8")
        self.health_path.unlink(missing_ok=True)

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

    def create_letter(self, subject: str, body: str, send_date: str) -> str:
        subject = " ".join(str(subject).split())
        body = str(body).strip()
        if not subject:
            raise ValueError("Give your letter a subject.")
        if not body:
            raise ValueError("The letter is empty.")
        try:
            when = date.fromisoformat(str(send_date))
        except ValueError:
            raise ValueError("Pick a delivery date.") from None
        if when <= date.today():
            raise ValueError("The delivery date must be after today.")
        folder = self.letters_dir()
        folder.mkdir(parents=True, exist_ok=True)
        number = 1
        while True:
            suffix = f"-{number}" if number > 1 else ""
            path = folder / f"futureme-letter-{date.today()}{suffix}-SEND-{when}.md"
            try:
                with open(path, "x", encoding="utf-8") as handle:
                    handle.write(f"Subject: {subject}\n\n{body}\n")
                return path.name
            except FileExistsError:
                number += 1

    def cancel_letter(self, letter_id: str) -> None:
        with self.lock:
            path = self._path(letter_id)
            target = path.parent / "cancelled"
            target.mkdir(exist_ok=True)
            path.replace(target / f"{datetime.now():%Y%m%d-%H%M%S}-{path.name}")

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

    def send_test(self) -> None:
        if not self.settings()["ready"]:
            raise ValueError("Fill in your email settings first.")
        config = self.config()
        try:
            send_message("CapsuleMail test", "It works. Your future letters will arrive like this.", config)
        except Exception as error:
            raise ValueError(f"Sending failed: {error}") from None
        now = time.time()
        self._remember(tested=now, login={"ok": True, "at": now, "error": ""})

    # health

    def _stored(self) -> dict:
        try:
            if self.email_path.exists() and self.email_path.stat().st_mtime > self.health_path.stat().st_mtime:
                return {}  # results belong to the old details
            return json.loads(self.health_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _remember(self, **values) -> None:
        self.health_path.parent.mkdir(parents=True, exist_ok=True)
        self.health_path.write_text(json.dumps({**self._stored(), **values}), encoding="utf-8")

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
