#!/usr/bin/env python3
"""
One-time Airtable schema setup for PT Tool.

Creates:
  - Clients table (Name, Phone, Email, Join Date, Notes, Status)
  - Sessions table (Session ID auto, Client link, Date, Exercise,
                    Weight KG, Sets, Reps, Notes, Session Type, Completed)
  - Pending table  (Session ID text, Pending Action, Candidates,
                    Created At, Resolved)

Seeds Clients with 10 fake records (2× Ben, 2× Sarah for disambiguation).
Deletes the default "Table 1".
"""

import json
import os
import sys

import httpx
from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
API_KEY = os.environ["AIRTABLE_API_KEY"]

# .env may contain the full Airtable URL path; grab just the base ID segment
_raw = os.environ["AIRTABLE_BASE_ID"]
BASE_ID = _raw.split("/")[0]

BASE_URL = "https://api.airtable.com"
HEADERS = {
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json",
}


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------
def _req(method: str, url: str, **kwargs) -> dict:
    r = httpx.request(method, url, headers=HEADERS, timeout=30, **kwargs)
    if not r.is_success:
        print(f"  ✗ {r.status_code} — {r.text[:400]}", file=sys.stderr)
        r.raise_for_status()
    return r.json()


def get(path: str) -> dict:
    return _req("GET", f"{BASE_URL}{path}")


def post(path: str, body: dict) -> dict:
    return _req("POST", f"{BASE_URL}{path}", json=body)


def delete(path: str) -> dict:
    return _req("DELETE", f"{BASE_URL}{path}")


# ---------------------------------------------------------------------------
# Schema helpers
# ---------------------------------------------------------------------------
def list_tables() -> list[dict]:
    return get(f"/v0/meta/bases/{BASE_ID}/tables")["tables"]


def create_table(name: str, fields: list[dict], existing_by_name: dict) -> str:
    """Create a table; return its table ID. Skip if already exists."""
    if name in existing_by_name:
        tid = existing_by_name[name]
        print(f"  Table '{name}' already exists — reusing {tid}")
        return tid
    print(f"  Creating table '{name}' …", end=" ", flush=True)
    result = post(f"/v0/meta/bases/{BASE_ID}/tables", {"name": name, "fields": fields})
    tid = result["id"]
    print(f"✓  {tid}")
    return tid


def delete_table(table_id: str, name: str) -> None:
    print(f"  Deleting '{name}' ({table_id}) …", end=" ", flush=True)
    delete(f"/v0/meta/bases/{BASE_ID}/tables/{table_id}")
    print("✓")


# ---------------------------------------------------------------------------
# Records helper
# ---------------------------------------------------------------------------
def insert_records(table_id: str, rows: list[dict]) -> None:
    """Insert rows in batches of 10 (Airtable limit)."""
    url = f"/v0/{BASE_ID}/{table_id}"
    for i in range(0, len(rows), 10):
        batch = rows[i : i + 10]
        result = post(url, {"records": [{"fields": r} for r in batch]})
        print(f"    inserted {len(result['records'])} record(s)")


# ---------------------------------------------------------------------------
# Field definitions
# ---------------------------------------------------------------------------
CLIENTS_FIELDS = [
    # Primary field must come first
    {"name": "Name", "type": "singleLineText"},
    {"name": "Phone", "type": "phoneNumber"},
    {"name": "Email", "type": "email"},
    {
        "name": "Join Date",
        "type": "date",
        "options": {"dateFormat": {"name": "iso"}},
    },
    {"name": "Notes", "type": "multilineText"},
    {
        "name": "Status",
        "type": "singleSelect",
        "options": {
            "choices": [
                {"name": "Active",   "color": "greenBright"},
                {"name": "Inactive", "color": "grayBright"},
            ]
        },
    },
]


def sessions_fields(clients_table_id: str) -> list[dict]:
    return [
        # singleLineText primary — autoNumber can't be created via the API
        {"name": "Session ID", "type": "singleLineText"},
        {
            "name": "Client",
            "type": "multipleRecordLinks",
            "options": {"linkedTableId": clients_table_id},
        },
        {
            "name": "Date",
            "type": "date",
            "options": {"dateFormat": {"name": "iso"}},
        },
        {"name": "Exercise", "type": "singleLineText"},
        {
            "name": "Weight KG",
            "type": "number",
            "options": {"precision": 1},
        },
        {
            "name": "Sets",
            "type": "number",
            "options": {"precision": 0},
        },
        {
            "name": "Reps",
            "type": "number",
            "options": {"precision": 0},
        },
        {"name": "Notes", "type": "multilineText"},
        {
            "name": "Session Type",
            "type": "singleSelect",
            "options": {
                "choices": [
                    {"name": "Workout",  "color": "blueBright"},
                    {"name": "Booking",  "color": "purpleBright"},
                    {"name": "No-show",  "color": "redBright"},
                ]
            },
        },
        {
            "name": "Completed",
            "type": "checkbox",
            "options": {"icon": "check", "color": "greenBright"},
        },
    ]


PENDING_FIELDS = [
    # Text primary — session UUID stored here
    {"name": "Session ID", "type": "singleLineText"},
    {"name": "Pending Action", "type": "multilineText"},
    {"name": "Candidates",     "type": "multilineText"},
    {
        "name": "Created At",
        "type": "dateTime",
        "options": {
            "dateFormat": {"name": "iso"},
            "timeFormat": {"name": "24hour"},
            "timeZone":   "utc",
        },
    },
    {
        "name": "Resolved",
        "type": "checkbox",
        "options": {"icon": "check", "color": "greenBright"},
    },
]


# ---------------------------------------------------------------------------
# Seed data  (2× Ben, 2× Sarah for disambiguation testing)
# ---------------------------------------------------------------------------
CLIENTS_SEED = [
    {
        "Name": "Ben Carter",
        "Phone": "+44 7700 900001",
        "Email": "ben.carter@example.com",
        "Join Date": "2024-01-10",
        "Status": "Active",
        "Notes": "Powerlifting focus. Competes in the -83 kg class.",
    },
    {
        "Name": "Ben Nguyen",
        "Phone": "+44 7700 900002",
        "Email": "ben.nguyen@example.com",
        "Join Date": "2023-08-22",
        "Status": "Active",
        "Notes": "General fitness. Trains 3× per week.",
    },
    {
        "Name": "Sarah Mitchell",
        "Phone": "+44 7700 900003",
        "Email": "sarah.mitchell@example.com",
        "Join Date": "2024-03-05",
        "Status": "Active",
        "Notes": "Weight loss goal. Prefers morning sessions.",
    },
    {
        "Name": "Sarah Thompson",
        "Phone": "+44 7700 900004",
        "Email": "sarah.thompson@example.com",
        "Join Date": "2023-11-14",
        "Status": "Active",
        "Notes": "Marathon training. Strength + conditioning.",
    },
    {
        "Name": "James Rodriguez",
        "Phone": "+44 7700 900005",
        "Email": "james.rodriguez@example.com",
        "Join Date": "2023-06-01",
        "Status": "Active",
        "Notes": "Hypertrophy programme. Intermediate level.",
    },
    {
        "Name": "Emma Wilson",
        "Phone": "+44 7700 900006",
        "Email": "emma.wilson@example.com",
        "Join Date": "2024-02-18",
        "Status": "Active",
        "Notes": "Post-natal fitness. Low impact preferred.",
    },
    {
        "Name": "Marcus Johnson",
        "Phone": "+44 7700 900007",
        "Email": "marcus.johnson@example.com",
        "Join Date": "2023-09-30",
        "Status": "Active",
        "Notes": "Athletic performance. Ex-rugby player.",
    },
    {
        "Name": "Alice Chen",
        "Phone": "+44 7700 900008",
        "Email": "alice.chen@example.com",
        "Join Date": "2024-04-01",
        "Status": "Active",
        "Notes": "Flexibility and strength balance.",
    },
    {
        "Name": "Ryan O'Brien",
        "Phone": "+44 7700 900009",
        "Email": "ryan.obrien@example.com",
        "Join Date": "2023-12-05",
        "Status": "Inactive",
        "Notes": "Paused due to injury. Returning in Q2.",
    },
    {
        "Name": "Lucy Park",
        "Phone": "+44 7700 900010",
        "Email": "lucy.park@example.com",
        "Join Date": "2024-01-28",
        "Status": "Active",
        "Notes": "Beginner. Building base fitness.",
    },
]


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:
    print(f"\nAirtable setup — base: {BASE_ID}\n")

    # 1. Snapshot existing tables
    print("1. Reading existing tables …")
    existing = list_tables()
    existing_by_name = {t["name"]: t["id"] for t in existing}
    print(f"   Found: {[t['name'] for t in existing]}")

    # 2. Create Clients
    print("\n2. Clients table")
    clients_id = create_table("Clients", CLIENTS_FIELDS, existing_by_name)

    # 3. Create Sessions (needs Clients ID for the link field)
    print("\n3. Sessions table")
    sessions_id = create_table("Sessions", sessions_fields(clients_id), existing_by_name)

    # 4. Create Pending
    print("\n4. Pending table")
    pending_id = create_table("Pending", PENDING_FIELDS, existing_by_name)

    # 5. Seed Clients (skip if table already had records)
    print("\n5. Seeding Clients …")
    existing_records = get(f"/v0/{BASE_ID}/{clients_id}")
    if existing_records.get("records"):
        print(f"   Already has {len(existing_records['records'])} record(s) — skipping seed.")
    else:
        insert_records(clients_id, CLIENTS_SEED)
        print("   Done — 10 clients inserted.")

    # 6. Delete default Table 1
    # NOTE: The Airtable REST API has no DELETE /tables endpoint.
    # Table deletion must be done manually in the Airtable UI.
    if "Table 1" in existing_by_name:
        print("\n6. ⚠  Cannot delete 'Table 1' via the API — no such endpoint exists.")
        print("   Delete it manually: open the base → right-click 'Table 1' → Delete table.")
    else:
        print("\n6. 'Table 1' already gone — nothing to do.")

    print("\n✓ Setup complete.\n")
    print(f"  CLIENTS_TABLE_ID  = {clients_id}")
    print(f"  SESSIONS_TABLE_ID = {sessions_id}")
    print(f"  PENDING_TABLE_ID  = {pending_id}")
    print("\nAdd these to your .env if you want to reference tables by ID.\n")


if __name__ == "__main__":
    main()
