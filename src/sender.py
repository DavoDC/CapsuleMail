"""Sends a markdown letter as an HTML email via SMTP."""

import re
import smtplib
import ssl
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
import markdown


_SMTP_SETTINGS = {
    "outlook": {"host": "smtp-mail.outlook.com", "port": 587},
    "gmail":   {"host": "smtp.gmail.com",         "port": 587},
}


def _md_to_html(text: str) -> str:
    return markdown.markdown(text, extensions=["extra"])


def _subject_from_file(filepath: str) -> str:
    name = Path(filepath).stem
    # Strip SEND-DATE suffix for a cleaner subject line
    name = re.sub(r"-SEND-\d{4}-\d{2}-\d{2}$", "", name)
    return name.replace("-", " ").title()


def parse_letter(text: str, filepath: str) -> tuple[str, str]:
    """Return (subject, body). A 'Subject:' line wins over the file name."""
    lines = text.splitlines()
    if lines and lines[0].startswith("Status:"):
        lines = lines[1:]
    for index, line in enumerate(lines[:20]):
        match = re.fullmatch(r"(?:\*\*)?Subject:\s*(.+?)(?:\*\*)?", line.strip())
        if match:
            if index == 0:
                lines = lines[1:]
            return match.group(1).strip(), "\n".join(lines).strip()
    return _subject_from_file(filepath), "\n".join(lines).strip()


def send_letter(filepath: str, config: dict) -> None:
    """Send the markdown file at filepath as an HTML email.

    Raises on any SMTP or IO error - caller handles retry logic.
    """
    with open(filepath, "r", encoding="utf-8") as f:
        subject, body_md = parse_letter(f.read(), filepath)
    send_message(subject, body_md, config)


def check_login(config: dict) -> None:
    """Connect and sign in exactly as sending does, then leave. No message is sent."""
    smtp_cfg = config["smtp"]
    host = _SMTP_SETTINGS.get(smtp_cfg.get("provider", "outlook"), _SMTP_SETTINGS["outlook"])
    with smtplib.SMTP(host["host"], host["port"], timeout=30) as server:
        server.ehlo()
        server.starttls(context=ssl.create_default_context())
        server.login(smtp_cfg["email"], smtp_cfg["app_password"])


def send_message(subject: str, body_md: str, config: dict) -> None:
    html_body = _md_to_html(body_md)

    smtp_cfg = config["smtp"]
    provider = smtp_cfg.get("provider", "outlook")
    host_cfg = _SMTP_SETTINGS.get(provider, _SMTP_SETTINGS["outlook"])

    sender_email = smtp_cfg["email"]
    app_password = smtp_cfg["app_password"]

    recipients = [config["recipients"]["primary"]] + config["recipients"].get("alt", [])

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = sender_email
    msg["To"] = ", ".join(recipients)
    msg.attach(MIMEText(body_md, "plain"))
    msg.attach(MIMEText(html_body, "html"))

    context = ssl.create_default_context()
    with smtplib.SMTP(host_cfg["host"], host_cfg["port"], timeout=30) as server:
        server.ehlo()
        server.starttls(context=context)
        server.login(sender_email, app_password)
        server.sendmail(sender_email, recipients, msg.as_string())
