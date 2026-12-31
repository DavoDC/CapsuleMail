"""Filename parser, date logic, and letter state tracking."""

import os
import re
from datetime import date
from pathlib import Path

_SEND_PATTERN = re.compile(r"SEND-(\d{4}-\d{2}-\d{2})\.md$")
_DELIVERED_PREFIX = "Status: Delivered"


def parse_send_date(filename: str) -> date | None:
    """Return the send date from a filename, or None if not a scheduled letter."""
    m = _SEND_PATTERN.search(filename)
    if not m:
        return None
    try:
        return date.fromisoformat(m.group(1))
    except ValueError:
        return None


def is_due(send_date: date) -> bool:
    """Return True if send_date is today or in the past."""
    return send_date <= date.today()


def _is_delivered(filepath: str) -> bool:
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            first_line = f.readline()
        return first_line.startswith(_DELIVERED_PREFIX)
    except OSError:
        return False


def get_pending_letters(letters_dir: str) -> list[str]:
    """Return paths of .md letters that are due and not yet delivered."""
    try:
        paths = list(Path(letters_dir).glob("*.md"))
    except OSError:
        return []

    pending = []
    for p in paths:
        send_date = parse_send_date(p.name)
        if send_date is None:
            continue
        if not is_due(send_date):
            continue
        if _is_delivered(str(p)):
            continue
        pending.append(str(p))
    return pending


def get_upcoming_letters(letters_dir: str) -> list[tuple[date, str]]:
    """Return (send_date, filepath) for all undelivered letters, sorted by date."""
    try:
        paths = list(Path(letters_dir).glob("*.md"))
    except OSError:
        return []

    result = []
    for p in paths:
        send_date = parse_send_date(p.name)
        if send_date is None:
            continue
        if _is_delivered(str(p)):
            continue
        result.append((send_date, str(p)))
    result.sort()
    return result


def write_atomic(filepath: str | Path, text: str) -> None:
    """Write a whole file or nothing: a kill mid-write leaves the old letter as it was."""
    os.replace(_write_temp(filepath, text), filepath)


def write_new(filepath: str | Path, text: str) -> None:
    """Write a whole new file, or raise FileExistsError: safe across processes."""
    temp = _write_temp(filepath, text)
    try:
        os.link(temp, filepath)  # unlike a rename, never replaces an existing file
    finally:
        temp.unlink()


def _write_temp(filepath: str | Path, text: str) -> Path:
    """Flush text to disk beside filepath, under a name no other process uses."""
    temp = Path(f"{filepath}.{os.getpid()}.tmp")
    with open(temp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    return temp


def delivered(text: str, timestamp: str) -> str:
    """The letter text with its delivered header."""
    return f"{_DELIVERED_PREFIX} {timestamp}\n{text}"


def mark_delivered(filepath: str, timestamp: str) -> None:
    """Prepend 'Status: Delivered <timestamp>' to the letter file. Idempotent."""
    with open(filepath, "r", encoding="utf-8") as f:
        content = f.read()
    if content.startswith(_DELIVERED_PREFIX):
        return
    write_atomic(filepath, delivered(content, timestamp))
