"""Ticket storage for maintenance reports.

Tickets are appended as JSON Lines to ``REPORTS_DIR/tickets.jsonl``
(one JSON object per line) and numbered ``MT-YYYYMMDD-NNN`` where NNN
is a per-day sequence. This is intentionally boring and local: no
database server is needed, and the file doubles as the audit log that
the dispatcher "forwards" to the maintenance team.
"""

import json
import os
import threading
from datetime import datetime, timezone

from app import config

_LOCK = threading.Lock()


def _tickets_path() -> str:
    os.makedirs(config.REPORTS_DIR, exist_ok=True)
    return os.path.join(config.REPORTS_DIR, "tickets.jsonl")


def _today_prefix() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d")


def _next_sequence(prefix: str) -> int:
    """Count today's tickets already stored, then add one."""
    path = _tickets_path()
    count = 0
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    ticket = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if str(ticket.get("ticket_number", "")).startswith(
                    f"MT-{prefix}-"
                ):
                    count += 1
    return count + 1


def create_ticket(
    machine: str,
    location: str,
    symptoms: str,
    since_when: str,
    urgency: str,
    reporter_name: str = "",
    call_sid: str = "",
) -> dict:
    """Create and persist a maintenance ticket, returning the record."""
    with _LOCK:
        prefix = _today_prefix()
        number = _next_sequence(prefix)
        ticket_number = f"MT-{prefix}-{number:03d}"
        record = {
            "ticket_number": ticket_number,
            "machine": machine.strip(),
            "location": location.strip(),
            "symptoms": symptoms.strip(),
            "since_when": since_when.strip(),
            "urgency": urgency.strip().lower(),
            "reporter_name": reporter_name.strip(),
            "call_sid": call_sid,
            "status": "open",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        with open(_tickets_path(), "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        return record


def list_tickets(limit: int = 50) -> list:
    """Return the most recent tickets, newest first."""
    path = _tickets_path()
    records = []
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return list(reversed(records))[:limit]
