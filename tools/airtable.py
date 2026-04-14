"""
Airtable Tools — M3

All Airtable read/write operations.
Tools accept typed inputs, return structured dicts, raise descriptive exceptions on failure.
"""

import json
import logging
import os
import uuid
from datetime import datetime, timezone

import httpx
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

_BASE_URL = "https://api.airtable.com"
_BASE_ID = os.environ["AIRTABLE_BASE_ID"].split("/")[0]
_API_KEY = os.environ["AIRTABLE_API_KEY"]
_HEADERS = {
    "Authorization": f"Bearer {_API_KEY}",
    "Content-Type": "application/json",
}

# Table IDs — populated by the setup script; kept here as well for fast lookup.
_CLIENTS_TABLE = "tblTKco3MMakHpYFN"
_SESSIONS_TABLE = "tblU2BPP2FFZ0enPi"
_PENDING_TABLE = "tbl7k8Nrok3hxx4bt"


# ---------------------------------------------------------------------------
# Internal HTTP helpers
# ---------------------------------------------------------------------------

def _get(path: str, params: dict | None = None) -> dict:
    url = f"{_BASE_URL}{path}"
    r = httpx.get(url, headers=_HEADERS, params=params or {}, timeout=15)
    if not r.is_success:
        raise RuntimeError(f"Airtable GET {path} → {r.status_code}: {r.text[:300]}")
    return r.json()


def _post(path: str, body: dict) -> dict:
    url = f"{_BASE_URL}{path}"
    r = httpx.post(url, headers=_HEADERS, json=body, timeout=15)
    if not r.is_success:
        raise RuntimeError(f"Airtable POST {path} → {r.status_code}: {r.text[:300]}")
    return r.json()


def _patch(path: str, body: dict) -> dict:
    url = f"{_BASE_URL}{path}"
    r = httpx.patch(url, headers=_HEADERS, json=body, timeout=15)
    if not r.is_success:
        raise RuntimeError(f"Airtable PATCH {path} → {r.status_code}: {r.text[:300]}")
    return r.json()


# ---------------------------------------------------------------------------
# Client tools
# ---------------------------------------------------------------------------

def airtable_lookup_client(name: str) -> dict:
    """
    Look up a client by name (case-insensitive, partial match supported).

    Args:
        name: Client name to search for (first name or full name).

    Returns:
        {"status": "found", "client": {"id": str, "name": str, ...}}  — single match
        {"status": "multiple", "candidates": [{"id": str, "name": str, ...}, ...]}  — ambiguous
        {"status": "not_found"}  — no match
    """
    logger.info("Looking up client: %r", name)

    # Escape single quotes in the name so they don't break the formula string
    escaped = name.replace("'", "\\'")
    # Airtable formula: case-insensitive search — match if Name contains the query
    formula = f"SEARCH(LOWER('{escaped}'), LOWER({{Name}}))"
    result = _get(
        f"/v0/{_BASE_ID}/{_CLIENTS_TABLE}",
        params={"filterByFormula": formula, "fields[]": ["Name", "Phone", "Email", "Join Date", "Status", "Notes"]},
    )
    records = result.get("records", [])

    if not records:
        logger.info("No client found for %r", name)
        return {"status": "not_found"}

    clients = [
        {
            "id": r["id"],
            "name": r["fields"].get("Name", ""),
            "phone": r["fields"].get("Phone", ""),
            "email": r["fields"].get("Email", ""),
            "join_date": r["fields"].get("Join Date", ""),
            "status": r["fields"].get("Status", ""),
            "notes": r["fields"].get("Notes", ""),
        }
        for r in records
    ]

    if len(clients) == 1:
        logger.info("Single client match: %s (%s)", clients[0]["name"], clients[0]["id"])
        return {"status": "found", "client": clients[0]}

    logger.info("Multiple client matches (%d) for %r", len(clients), name)
    return {"status": "multiple", "candidates": clients}


# ---------------------------------------------------------------------------
# Session / note write tools
# ---------------------------------------------------------------------------

def airtable_write_session(client_id: str, data: dict) -> dict:
    """
    Write a workout session record.

    Args:
        client_id: Airtable record ID (e.g. "recXXXXXXXXXXXXXX").
        data: {
            exercise: str,
            weight_kg: float | None,
            sets: int | None,
            reps: int | None,
            notes: str | None,
            date: str  — ISO date e.g. "2024-05-01" (defaults to today)
        }

    Returns:
        {"status": "ok", "record_id": "..."}
    """
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    fields: dict = {
        "Client": [client_id],
        "Session ID": str(uuid.uuid4())[:8].upper(),
        "Date": data.get("date") or today,
        "Exercise": data["exercise"],
        "Session Type": "Workout",
        "Completed": True,
    }
    if data.get("weight_kg") is not None:
        fields["Weight KG"] = float(data["weight_kg"])
    if data.get("sets") is not None:
        fields["Sets"] = int(data["sets"])
    if data.get("reps") is not None:
        fields["Reps"] = int(data["reps"])
    if data.get("notes"):
        fields["Notes"] = data["notes"]

    logger.info("Writing session for client %s: %s", client_id, data.get("exercise"))
    result = _post(f"/v0/{_BASE_ID}/{_SESSIONS_TABLE}", {"records": [{"fields": fields}]})
    record_id = result["records"][0]["id"]
    logger.info("Session written: %s", record_id)
    return {"status": "ok", "record_id": record_id}


def airtable_write_note(client_id: str, note: str) -> dict:
    """
    Append a note to a client's existing Notes field.

    Args:
        client_id: Airtable record ID.
        note: Note text to append.

    Returns:
        {"status": "ok", "record_id": "..."}
    """
    # Fetch current notes so we can append rather than overwrite.
    current = _get(f"/v0/{_BASE_ID}/{_CLIENTS_TABLE}/{client_id}")
    existing_notes = current.get("fields", {}).get("Notes", "") or ""
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    updated_notes = f"{existing_notes}\n[{timestamp}] {note}".strip()

    logger.info("Writing note for client %s", client_id)
    result = _patch(
        f"/v0/{_BASE_ID}/{_CLIENTS_TABLE}/{client_id}",
        {"fields": {"Notes": updated_notes}},
    )
    return {"status": "ok", "record_id": result["id"]}


def airtable_get_sessions(client_id: str, last_n: int = 10) -> list:
    """
    Fetch recent sessions for a client.

    Args:
        client_id: Airtable record ID.
        last_n: Number of most-recent sessions to return.

    Returns:
        [{"date": str, "exercise": str, "weight_kg": float|None,
          "sets": int|None, "reps": int|None, "notes": str|None}, ...]
        Sorted most-recent first.
    """
    # Airtable filterByFormula evaluates linked-record fields as their primary
    # field text values, not record IDs — so we can't filter by client_id in the
    # formula.  Instead, fetch a reasonable batch sorted by date and filter
    # client-side by checking the Client array returned in each record's fields.
    result = _get(
        f"/v0/{_BASE_ID}/{_SESSIONS_TABLE}",
        params={
            "sort[0][field]": "Date",
            "sort[0][direction]": "desc",
            "maxRecords": max(last_n * 10, 100),
            "fields[]": ["Date", "Exercise", "Weight KG", "Sets", "Reps", "Notes",
                         "Session Type", "Client"],
        },
    )
    sessions = []
    for r in result.get("records", []):
        f = r["fields"]
        linked = f.get("Client") or []
        if client_id not in linked:
            continue
        sessions.append({
            "date": f.get("Date"),
            "exercise": f.get("Exercise"),
            "weight_kg": f.get("Weight KG"),
            "sets": f.get("Sets"),
            "reps": f.get("Reps"),
            "notes": f.get("Notes"),
            "session_type": f.get("Session Type"),
        })
        if len(sessions) >= last_n:
            break
    return sessions


def airtable_create_booking(client_id: str, datetime_iso: str) -> dict:
    """
    Create a booking record in the Sessions table.

    Args:
        client_id: Airtable record ID.
        datetime_iso: Session datetime — ISO 8601 string or relative expression
                      from the intent classifier (e.g. "Thursday 10:00").

    Returns:
        {"status": "ok", "booking_id": str, "datetime": str}
    """
    # Extract YYYY-MM-DD for the Date field (Airtable accepts dates only)
    date_part: str | None = None
    clean = datetime_iso.split("T")[0].split(" ")[0]
    try:
        datetime.strptime(clean, "%Y-%m-%d")
        date_part = clean
    except ValueError:
        date_part = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    fields: dict = {
        "Client": [client_id],
        "Session ID": str(uuid.uuid4())[:8].upper(),
        "Date": date_part,
        "Session Type": "Booking",
        "Completed": False,
        "Notes": f"Booked for: {datetime_iso}",
    }

    logger.info("Creating booking for client %s at %s", client_id, datetime_iso)
    result = _post(f"/v0/{_BASE_ID}/{_SESSIONS_TABLE}", {"records": [{"fields": fields}]})
    booking_id = result["records"][0]["id"]
    logger.info("Booking created: %s", booking_id)
    return {"status": "ok", "booking_id": booking_id, "datetime": datetime_iso}


# ---------------------------------------------------------------------------
# Pending / disambiguation tools
# ---------------------------------------------------------------------------

def airtable_write_pending(action: dict, candidates: list) -> str:
    """
    Store pending disambiguation state in the Pending table.

    Args:
        action: The classified intent dict to resume after disambiguation.
        candidates: List of candidate client dicts from airtable_lookup_client.

    Returns:
        session_id string (used to resume).
    """
    session_id = str(uuid.uuid4())
    fields = {
        "Session ID": session_id,
        "Pending Action": json.dumps(action),
        "Candidates": json.dumps(candidates),
        "Created At": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "Resolved": False,
    }
    logger.info("Writing pending disambiguation: session_id=%s", session_id)
    _post(f"/v0/{_BASE_ID}/{_PENDING_TABLE}", {"records": [{"fields": fields}]})
    return session_id


def airtable_read_pending(session_id: str) -> dict:
    """
    Read pending disambiguation state from the Pending table.

    Args:
        session_id: The session ID returned by airtable_write_pending.

    Returns:
        {"action": {...}, "candidates": [...], "record_id": str}

    Raises:
        KeyError: If no pending record with that session_id exists.
    """
    formula = f"{{Session ID}} = '{session_id}'"
    result = _get(
        f"/v0/{_BASE_ID}/{_PENDING_TABLE}",
        params={"filterByFormula": formula},
    )
    records = result.get("records", [])
    if not records:
        raise KeyError(f"No pending record found for session_id={session_id!r}")

    r = records[0]
    fields = r["fields"]
    return {
        "action": json.loads(fields["Pending Action"]),
        "candidates": json.loads(fields["Candidates"]),
        "record_id": r["id"],
    }


def airtable_resolve_pending(record_id: str) -> None:
    """
    Mark a pending disambiguation record as resolved.

    Args:
        record_id: Airtable record ID of the Pending row.
    """
    _patch(
        f"/v0/{_BASE_ID}/{_PENDING_TABLE}/{record_id}",
        {"fields": {"Resolved": True}},
    )
    logger.info("Resolved pending record: %s", record_id)
