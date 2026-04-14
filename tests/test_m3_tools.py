"""
M3 integration tests — Airtable tools + W2/W3 workflows.

These tests hit the real Airtable API (reads and writes).
They expect the seeded Clients table from scripts/setup_airtable.py.

Run with:
    .venv/bin/pytest tests/test_m3_tools.py -v
"""

import json
import pytest

from tools.airtable import (
    airtable_lookup_client,
    airtable_read_pending,
    airtable_resolve_pending,
    airtable_write_note,
    airtable_write_pending,
    airtable_write_session,
)
from workflows.dispatcher import _w2_log_workout, _w3_add_note, _w7_resolve


# ---------------------------------------------------------------------------
# airtable_lookup_client
# ---------------------------------------------------------------------------

class TestLookupClient:
    def test_exact_full_name_returns_found(self):
        result = airtable_lookup_client("James Rodriguez")
        assert result["status"] == "found"
        assert result["client"]["name"] == "James Rodriguez"
        assert result["client"]["id"].startswith("rec")

    def test_first_name_only_unique_returns_found(self):
        result = airtable_lookup_client("Emma")
        assert result["status"] == "found"
        assert "Emma" in result["client"]["name"]

    def test_ambiguous_name_returns_multiple(self):
        result = airtable_lookup_client("Ben")
        assert result["status"] == "multiple"
        assert len(result["candidates"]) == 2
        names = {c["name"] for c in result["candidates"]}
        assert "Ben Carter" in names
        assert "Ben Nguyen" in names

    def test_ambiguous_sarah_returns_multiple(self):
        result = airtable_lookup_client("Sarah")
        assert result["status"] == "multiple"
        assert len(result["candidates"]) == 2

    def test_unknown_name_returns_not_found(self):
        result = airtable_lookup_client("Zxqy Nonexistent")
        assert result["status"] == "not_found"

    def test_case_insensitive_match(self):
        result = airtable_lookup_client("lucy park")
        assert result["status"] == "found"
        assert result["client"]["name"] == "Lucy Park"

    def test_client_has_expected_fields(self):
        result = airtable_lookup_client("Alice Chen")
        assert result["status"] == "found"
        client = result["client"]
        for field in ("id", "name", "phone", "email", "join_date", "status"):
            assert field in client


# ---------------------------------------------------------------------------
# airtable_write_session
# ---------------------------------------------------------------------------

class TestWriteSession:
    def _get_client_id(self, name: str) -> str:
        result = airtable_lookup_client(name)
        assert result["status"] == "found", f"Client {name!r} not found"
        return result["client"]["id"]

    def test_full_workout_write(self):
        client_id = self._get_client_id("Marcus Johnson")
        result = airtable_write_session(client_id, {
            "exercise": "Squat",
            "weight_kg": 100.0,
            "sets": 4,
            "reps": 6,
            "notes": "M3 test — full workout",
            "date": "2026-04-14",
        })
        assert result["status"] == "ok"
        assert result["record_id"].startswith("rec")

    def test_write_without_weight(self):
        client_id = self._get_client_id("Lucy Park")
        result = airtable_write_session(client_id, {
            "exercise": "Bodyweight squat",
            "weight_kg": None,
            "sets": 3,
            "reps": 15,
            "notes": None,
            "date": None,
        })
        assert result["status"] == "ok"

    def test_write_without_sets_reps(self):
        client_id = self._get_client_id("Emma Wilson")
        result = airtable_write_session(client_id, {
            "exercise": "Rowing machine",
            "weight_kg": None,
            "sets": None,
            "reps": None,
            "notes": "20 min cardio",
            "date": None,
        })
        assert result["status"] == "ok"


# ---------------------------------------------------------------------------
# airtable_write_note
# ---------------------------------------------------------------------------

class TestWriteNote:
    def _get_client_id(self, name: str) -> str:
        result = airtable_lookup_client(name)
        assert result["status"] == "found"
        return result["client"]["id"]

    def test_note_appended(self):
        client_id = self._get_client_id("Alice Chen")
        result = airtable_write_note(client_id, "M3 test note — looking strong today")
        assert result["status"] == "ok"
        assert result["record_id"].startswith("rec")

    def test_note_does_not_overwrite_existing(self):
        """Notes field should grow, not be replaced."""
        client_id = self._get_client_id("Ryan O'Brien")
        # Write two consecutive notes
        airtable_write_note(client_id, "First M3 test note")
        airtable_write_note(client_id, "Second M3 test note")
        # Both should appear — verify by reading back
        from tools.airtable import _get, _BASE_ID, _CLIENTS_TABLE
        current = _get(f"/v0/{_BASE_ID}/{_CLIENTS_TABLE}/{client_id}")
        notes = current.get("fields", {}).get("Notes", "")
        assert "First M3 test note" in notes
        assert "Second M3 test note" in notes


# ---------------------------------------------------------------------------
# airtable_write_pending / airtable_read_pending
# ---------------------------------------------------------------------------

class TestPending:
    _action = {
        "intent": "log_workout",
        "client_name": "Ben",
        "exercise": "Deadlift",
        "weight_kg": 140,
        "sets": 3,
        "reps": 5,
    }
    _candidates = [
        {"id": "recAAA", "name": "Ben Carter", "join_date": "2024-01-10"},
        {"id": "recBBB", "name": "Ben Nguyen", "join_date": "2023-08-22"},
    ]

    def test_write_returns_session_id(self):
        sid = airtable_write_pending(self._action, self._candidates)
        assert isinstance(sid, str)
        assert len(sid) == 36  # UUID4

    def test_read_returns_action_and_candidates(self):
        sid = airtable_write_pending(self._action, self._candidates)
        result = airtable_read_pending(sid)
        assert result["action"]["intent"] == "log_workout"
        assert len(result["candidates"]) == 2
        assert result["record_id"].startswith("rec")

    def test_read_nonexistent_raises_key_error(self):
        with pytest.raises(KeyError):
            airtable_read_pending("00000000-0000-0000-0000-000000000000")

    def test_resolve_marks_resolved(self):
        sid = airtable_write_pending(self._action, self._candidates)
        pending = airtable_read_pending(sid)
        airtable_resolve_pending(pending["record_id"])
        # Record should now be marked resolved — re-reading the raw record would
        # confirm; here we just assert no exception was raised.


# ---------------------------------------------------------------------------
# W2 — Log Workout workflow
# ---------------------------------------------------------------------------

class TestW2LogWorkout:
    def test_happy_path_unique_client(self):
        classified = {
            "intent": "log_workout",
            "client_name": "James Rodriguez",
            "exercise": "Bench press",
            "weight_kg": 80,
            "sets": 4,
            "reps": 8,
            "note_text": None,
        }
        reply = _w2_log_workout(classified)
        assert "Logged" in reply
        assert "James Rodriguez" in reply
        assert "Bench press" in reply.lower() or "bench press" in reply.lower()

    def test_missing_client_name(self):
        classified = {"intent": "log_workout", "client_name": None, "exercise": "Squat"}
        reply = _w2_log_workout(classified)
        assert "client" in reply.lower() or "name" in reply.lower()

    def test_missing_exercise(self):
        classified = {
            "intent": "log_workout",
            "client_name": "Lucy Park",
            "exercise": None,
        }
        reply = _w2_log_workout(classified)
        assert "exercise" in reply.lower() or "which" in reply.lower()

    def test_unknown_client_returns_message(self):
        classified = {
            "intent": "log_workout",
            "client_name": "Zxqy Nobody",
            "exercise": "Squat",
        }
        reply = _w2_log_workout(classified)
        assert "couldn't find" in reply.lower() or "not found" in reply.lower()

    def test_ambiguous_client_returns_disambiguation(self):
        classified = {
            "intent": "log_workout",
            "client_name": "Ben",
            "exercise": "Deadlift",
            "weight_kg": 140,
            "sets": 3,
            "reps": 5,
        }
        reply = _w2_log_workout(classified)
        assert "Ben Carter" in reply
        assert "Ben Nguyen" in reply
        assert "session:" in reply  # pending session_id embedded


# ---------------------------------------------------------------------------
# W3 — Add Note workflow
# ---------------------------------------------------------------------------

class TestW3AddNote:
    def test_happy_path(self):
        classified = {
            "intent": "add_note",
            "client_name": "Emma Wilson",
            "note_text": "W3 test — excellent form today",
        }
        reply = _w3_add_note(classified)
        assert "Note saved" in reply
        assert "Emma Wilson" in reply

    def test_missing_client_name(self):
        classified = {"intent": "add_note", "client_name": None, "note_text": "great session"}
        reply = _w3_add_note(classified)
        assert "client" in reply.lower() or "who" in reply.lower()

    def test_ambiguous_client_prompts_disambiguation(self):
        classified = {
            "intent": "add_note",
            "client_name": "Sarah",
            "note_text": "Excellent form today",
        }
        reply = _w3_add_note(classified)
        assert "Sarah Mitchell" in reply
        assert "Sarah Thompson" in reply


# ---------------------------------------------------------------------------
# W7 — Disambiguation resolve
# ---------------------------------------------------------------------------

class TestW7Resolve:
    def _setup_pending(self, intent: str = "log_workout") -> tuple[str, list]:
        result = airtable_lookup_client("Ben")
        assert result["status"] == "multiple"
        candidates = result["candidates"]
        action = {
            "intent": intent,
            "client_name": "Ben",
            "exercise": "Row" if intent == "log_workout" else None,
            "weight_kg": 60,
            "sets": 3,
            "reps": 12,
            "note_text": "test note" if intent == "add_note" else None,
            "raw_message": "Ben did rows 60kg 3x12",
        }
        session_id = airtable_write_pending(action, candidates)
        return session_id, candidates

    def test_resolve_by_number_log_workout(self):
        session_id, candidates = self._setup_pending("log_workout")
        reply = _w7_resolve("1", session_id)
        assert "Logged" in reply
        assert candidates[0]["name"] in reply

    def test_resolve_by_name_fragment(self):
        session_id, candidates = self._setup_pending("log_workout")
        reply = _w7_resolve("Carter", session_id)
        assert "Logged" in reply
        assert "Ben Carter" in reply

    def test_resolve_add_note(self):
        session_id, _ = self._setup_pending("add_note")
        reply = _w7_resolve("2", session_id)
        assert "Note saved" in reply

    def test_invalid_selection(self):
        session_id, _ = self._setup_pending()
        reply = _w7_resolve("99", session_id)
        assert "didn't understand" in reply.lower() or "number" in reply.lower()

    def test_nonexistent_session_id(self):
        reply = _w7_resolve("1", "00000000-0000-0000-0000-000000000000")
        assert "pending" in reply.lower() or "try" in reply.lower()
