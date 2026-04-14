"""
Scheduler Tools — M4 / M5

Stores scheduled jobs in a local JSON file and delivers them via Telegram.
Delivery is triggered by deliver_due_jobs(), called from server.py's background
thread every 60 seconds.
"""

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Jobs file lives at project root alongside this package tree.
_JOBS_FILE = Path(__file__).parent.parent / "scheduler_jobs.json"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _load_jobs() -> list[dict]:
    if _JOBS_FILE.exists():
        try:
            return json.loads(_JOBS_FILE.read_text())
        except (json.JSONDecodeError, OSError):
            logger.warning("Could not read %s — starting fresh", _JOBS_FILE)
    return []


def _save_jobs(jobs: list[dict]) -> None:
    _JOBS_FILE.write_text(json.dumps(jobs, indent=2))


def _append_job(job: dict) -> None:
    jobs = _load_jobs()
    jobs.append(job)
    _save_jobs(jobs)


def _resolve_fires_at(session_dt: str, *, delta: timedelta) -> str:
    """
    Compute fires_at = parsed(session_dt) + delta.

    Supports ISO 8601 strings (YYYY-MM-DDTHH:MM:SS, YYYY-MM-DDTHH:MM,
    YYYY-MM-DD) and relative strings from the intent classifier
    (e.g. "Thursday 10:00").  Returns an ISO string if parseable,
    or a human-readable fallback for relative expressions.
    """
    # Strip trailing Z / fractional seconds so fromisoformat works across Python versions
    clean = session_dt.split(".")[0].rstrip("Z")
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(clean, fmt).replace(tzinfo=timezone.utc)
            return (dt + delta).isoformat()
        except ValueError:
            continue

    # Relative expression — can't compute a precise offset yet
    sign = "+" if delta.total_seconds() >= 0 else ""
    minutes = int(delta.total_seconds() / 60)
    return f"PENDING_RESOLUTION:{session_dt} ({sign}{minutes}min)"


def _parse_fires_at(fires_at: str) -> datetime | None:
    """
    Parse fires_at back to a timezone-aware datetime.
    Returns None for PENDING_RESOLUTION strings or unparseable values.
    """
    if fires_at.startswith("PENDING_RESOLUTION:"):
        return None
    try:
        # Python 3.11+ fromisoformat handles +00:00 suffix
        return datetime.fromisoformat(fires_at)
    except ValueError:
        pass
    # Fallback: strip timezone suffix and assume UTC
    clean = fires_at.split(".")[0].rstrip("Z")
    if clean.endswith("+00:00"):
        clean = clean[:-6]
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M"):
        try:
            return datetime.strptime(clean, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------------------
# Public tools
# ---------------------------------------------------------------------------

def schedule_reminder(
    client_id: str,
    datetime_iso: str,
    offset_hours: int,
    client_name: str | None = None,
) -> dict:
    """
    Schedule a reminder N hours before the session.

    Args:
        client_id:    Airtable record ID.
        datetime_iso: Session datetime in ISO 8601 (or relative string).
        offset_hours: Hours before the session to fire the reminder.
        client_name:  Optional display name — included in the Telegram message.

    Returns:
        {"status": "scheduled", "job_id": str, "fires_at": str}
    """
    fires_at = _resolve_fires_at(datetime_iso, delta=timedelta(hours=-offset_hours))
    job: dict[str, Any] = {
        "job_id": str(uuid.uuid4()),
        "type": "reminder",
        "client_id": client_id,
        "client_name": client_name,
        "session_datetime": datetime_iso,
        "offset_hours": offset_hours,
        "fires_at": fires_at,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "status": "scheduled",
        "delivered": False,
    }
    _append_job(job)
    logger.info(
        "Reminder scheduled for client %s — fires_at=%s (-%dh)",
        client_id, fires_at, offset_hours,
    )
    return {"status": "scheduled", "job_id": job["job_id"], "fires_at": fires_at}


def schedule_noshow_check(
    client_id: str,
    datetime_iso: str,
    offset_minutes: int,
    client_name: str | None = None,
) -> dict:
    """
    Schedule a no-show check N minutes after the session start.

    If the session is not marked complete by then, the trainer will be alerted.

    Args:
        client_id:      Airtable record ID.
        datetime_iso:   Session datetime in ISO 8601 (or relative string).
        offset_minutes: Minutes after session start to fire the check.
        client_name:    Optional display name — included in the Telegram message.

    Returns:
        {"status": "scheduled", "job_id": str, "fires_at": str}
    """
    fires_at = _resolve_fires_at(datetime_iso, delta=timedelta(minutes=offset_minutes))
    job: dict[str, Any] = {
        "job_id": str(uuid.uuid4()),
        "type": "noshow_check",
        "client_id": client_id,
        "client_name": client_name,
        "session_datetime": datetime_iso,
        "offset_minutes": offset_minutes,
        "fires_at": fires_at,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "status": "scheduled",
        "delivered": False,
    }
    _append_job(job)
    logger.info(
        "No-show check scheduled for client %s — fires_at=%s (+%dmin)",
        client_id, fires_at, offset_minutes,
    )
    return {"status": "scheduled", "job_id": job["job_id"], "fires_at": fires_at}


def deliver_due_jobs(trainer_chat_id: int | str) -> int:
    """
    Find all due, undelivered jobs and send Telegram messages to the trainer.

    Args:
        trainer_chat_id: The trainer's Telegram chat ID.

    Returns:
        Number of jobs successfully delivered.
    """
    from tools.telegram import send_message  # local import avoids circular deps

    now = datetime.now(timezone.utc)
    jobs = _load_jobs()
    changed = False
    delivered_count = 0

    for job in jobs:
        if job.get("delivered"):
            continue

        fire_dt = _parse_fires_at(job.get("fires_at", ""))
        if fire_dt is None or fire_dt > now:
            continue

        # Build human-readable message
        client_label = job.get("client_name") or job["client_id"]
        session_dt = job.get("session_datetime", "unknown time")

        if job["type"] == "reminder":
            hours = job.get("offset_hours", "?")
            text = (
                f"Reminder: {client_label} has a session in {hours}h "
                f"(scheduled: {session_dt})"
            )
        elif job["type"] == "noshow_check":
            minutes = job.get("offset_minutes", "?")
            text = (
                f"No-show check: {client_label}'s session was {minutes}min ago "
                f"({session_dt}). Has it been marked complete?"
            )
        else:
            text = f"Scheduled alert for {client_label}: {job}"

        if send_message(trainer_chat_id, text):
            job["delivered"] = True
            job["delivered_at"] = now.isoformat()
            delivered_count += 1
            changed = True

    if changed:
        _save_jobs(jobs)

    return delivered_count


def list_pending_jobs(client_id: str | None = None) -> list[dict]:
    """
    Return all undelivered jobs, optionally filtered by client.

    Args:
        client_id: If provided, filter to this client only.

    Returns:
        List of job dicts with delivered == False.
    """
    jobs = _load_jobs()
    pending = [j for j in jobs if not j.get("delivered", False)]
    if client_id:
        pending = [j for j in pending if j.get("client_id") == client_id]
    return pending
