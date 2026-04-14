"""
M4 integration tests — progress summary, booking, general Q&A, scheduler.

Tests hit real APIs (Airtable + Anthropic Claude).
Seeded clients from scripts/setup_airtable.py must be present.
M3 test runs will have written sessions for Marcus Johnson, Lucy Park,
Emma Wilson — so W4 happy-path uses those clients.

Run with:
    .venv/bin/pytest tests/test_m4_workflows.py -v
"""

import json
import os
from pathlib import Path

import pytest

from agents.general_responder import respond_general
from agents.progress_summarizer import summarize_progress
from tools.airtable import airtable_get_sessions, airtable_lookup_client, airtable_create_booking
from tools.scheduler import (
    _JOBS_FILE,
    list_pending_jobs,
    schedule_noshow_check,
    schedule_reminder,
)
from workflows.dispatcher import _w4_progress, _w5_booking, _w6_general


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _client_id(name: str) -> str:
    result = airtable_lookup_client(name)
    assert result["status"] == "found", f"Client {name!r} not found"
    return result["client"]["id"]


def _client(name: str) -> dict:
    result = airtable_lookup_client(name)
    assert result["status"] == "found"
    return result["client"]


# ---------------------------------------------------------------------------
# agents/progress_summarizer.py
# ---------------------------------------------------------------------------

class TestProgressSummarizer:
    def test_returns_string(self):
        client = _client("Marcus Johnson")
        sessions = airtable_get_sessions(client["id"], last_n=10)
        # Marcus had sessions written in M3 tests
        assert sessions, "Expected at least one session for Marcus Johnson"
        result = summarize_progress(sessions, client)
        assert isinstance(result, str)
        assert len(result) > 20

    def test_mentions_client_or_exercise(self):
        """Summary should reference something concrete from the data."""
        client = _client("Marcus Johnson")
        sessions = airtable_get_sessions(client["id"], last_n=10)
        result = summarize_progress(sessions, client)
        # Either the client name or an exercise from the session should appear
        exercises = {s["exercise"] for s in sessions if s.get("exercise")}
        mentioned = (
            "Marcus" in result
            or any(ex.lower() in result.lower() for ex in exercises)
        )
        assert mentioned, f"Summary doesn't reference any known data:\n{result}"

    def test_no_sessions_message(self):
        """Passing an empty session list should return an informative string."""
        client = _client("Alice Chen")
        result = summarize_progress([], client)
        assert isinstance(result, str)
        assert len(result) > 10
        # Should mention lack of sessions
        lower = result.lower()
        assert any(word in lower for word in ("no session", "no data", "no workout", "haven't", "not yet", "no recorded"))

    def test_does_not_hallucinate_numbers(self):
        """Model must not return numbers > 1000 kg in a summary for 80 kg sessions."""
        client = _client("Lucy Park")
        sessions = [{"date": "2026-04-14", "exercise": "Squat", "weight_kg": 80,
                     "sets": 3, "reps": 10, "notes": None, "session_type": "Workout"}]
        result = summarize_progress(sessions, client)
        # Crude check — no absurd weight numbers should appear
        assert "2000" not in result
        assert "5000" not in result


# ---------------------------------------------------------------------------
# agents/general_responder.py
# ---------------------------------------------------------------------------

class TestGeneralResponder:
    def test_fitness_question_returns_answer(self):
        reply = respond_general("What's a good warmup for lower back pain?")
        assert isinstance(reply, str)
        assert len(reply) > 20
        # Should give practical fitness advice
        lower = reply.lower()
        assert any(w in lower for w in ("warm", "stretch", "mobility", "hip", "glute", "back", "exercise"))

    def test_nutrition_question(self):
        reply = respond_general("How much protein should my client eat per kg of bodyweight?")
        assert isinstance(reply, str)
        assert len(reply) > 20

    def test_client_specific_question_redirected(self):
        """Client-data questions should prompt the trainer to use ask_progress."""
        reply = respond_general("How many kg has James been lifting lately?")
        assert isinstance(reply, str)
        lower = reply.lower()
        # Should redirect rather than fabricate
        assert any(w in lower for w in ("record", "progress", "look up", "check", "try asking"))

    def test_off_topic_handled_gracefully(self):
        reply = respond_general("What time does the gym open today?")
        assert isinstance(reply, str)
        assert len(reply) > 5


# ---------------------------------------------------------------------------
# tools/scheduler.py
# ---------------------------------------------------------------------------

class TestScheduler:
    def test_schedule_reminder_returns_scheduled(self):
        result = schedule_reminder("recTEST001", "2026-06-01T10:00:00", offset_hours=24)
        assert result["status"] == "scheduled"
        assert "job_id" in result
        assert result["fires_at"] == "2026-05-31T10:00:00+00:00"

    def test_schedule_reminder_1h(self):
        result = schedule_reminder("recTEST001", "2026-06-01T10:00:00", offset_hours=1)
        assert result["fires_at"] == "2026-06-01T09:00:00+00:00"

    def test_schedule_noshow_check(self):
        result = schedule_noshow_check("recTEST002", "2026-06-01T10:00:00", offset_minutes=60)
        assert result["status"] == "scheduled"
        assert result["fires_at"] == "2026-06-01T11:00:00+00:00"

    def test_relative_datetime_fallback(self):
        """Relative datetime strings should not crash — store a PENDING_ fires_at."""
        result = schedule_reminder("recTEST003", "Thursday 10:00", offset_hours=24)
        assert result["status"] == "scheduled"
        assert "PENDING_RESOLUTION" in result["fires_at"]

    def test_jobs_persisted_to_file(self):
        """Every scheduled job must be written to the JSON file."""
        before = len(_JOBS_FILE.read_text().strip()) if _JOBS_FILE.exists() else 0
        schedule_reminder("recTEST004", "2026-07-01T09:00:00", offset_hours=1)
        assert _JOBS_FILE.exists()
        jobs = json.loads(_JOBS_FILE.read_text())
        assert any(j["client_id"] == "recTEST004" for j in jobs)

    def test_list_pending_jobs_filters_by_client(self):
        schedule_reminder("recFILTER_A", "2026-08-01T10:00:00", offset_hours=24)
        schedule_reminder("recFILTER_B", "2026-08-01T10:00:00", offset_hours=24)
        jobs_a = list_pending_jobs(client_id="recFILTER_A")
        assert all(j["client_id"] == "recFILTER_A" for j in jobs_a)
        assert any(j["client_id"] == "recFILTER_A" for j in jobs_a)

    def test_full_booking_schedules_three_jobs(self):
        """W5 creates 2 reminders + 1 noshow check = 3 jobs per booking."""
        client_id = "recBOOKING_TEST"
        dt = "2026-09-15T11:00:00"
        before = [j for j in list_pending_jobs(client_id=client_id)]
        schedule_reminder(client_id, dt, offset_hours=24)
        schedule_reminder(client_id, dt, offset_hours=1)
        schedule_noshow_check(client_id, dt, offset_minutes=60)
        after = [j for j in list_pending_jobs(client_id=client_id)]
        assert len(after) - len(before) == 3
        types = {j["type"] for j in after}
        assert "reminder" in types
        assert "noshow_check" in types


# ---------------------------------------------------------------------------
# tools/airtable.py — airtable_create_booking
# ---------------------------------------------------------------------------

class TestCreateBooking:
    def test_booking_creates_record(self):
        client_id = _client_id("James Rodriguez")
        result = airtable_create_booking(client_id, "2026-06-01T10:00:00")
        assert result["status"] == "ok"
        assert result["booking_id"].startswith("rec")
        assert result["datetime"] == "2026-06-01T10:00:00"

    def test_booking_with_relative_datetime(self):
        """Relative datetime strings should not crash the booking tool."""
        client_id = _client_id("Lucy Park")
        result = airtable_create_booking(client_id, "Thursday 10:00")
        assert result["status"] == "ok"
        assert result["datetime"] == "Thursday 10:00"


# ---------------------------------------------------------------------------
# W4 — Progress Summary workflow
# ---------------------------------------------------------------------------

class TestW4Progress:
    def test_happy_path_with_sessions(self):
        classified = {"intent": "ask_progress", "client_name": "Marcus Johnson"}
        reply = _w4_progress(classified)
        assert isinstance(reply, str)
        assert len(reply) > 20
        # Should not be an error message
        assert "went wrong" not in reply.lower()

    def test_no_client_name(self):
        classified = {"intent": "ask_progress", "client_name": None}
        reply = _w4_progress(classified)
        assert "which client" in reply.lower() or "client" in reply.lower()

    def test_unknown_client(self):
        classified = {"intent": "ask_progress", "client_name": "Zxqy Nobody"}
        reply = _w4_progress(classified)
        assert "couldn't find" in reply.lower()

    def test_ambiguous_client_triggers_disambiguation(self):
        classified = {"intent": "ask_progress", "client_name": "Sarah"}
        reply = _w4_progress(classified)
        assert "Sarah Mitchell" in reply
        assert "Sarah Thompson" in reply
        assert "session:" in reply


# ---------------------------------------------------------------------------
# W5 — Booking workflow
# ---------------------------------------------------------------------------

class TestW5Booking:
    def test_happy_path_iso_datetime(self):
        classified = {
            "intent": "book_session",
            "client_name": "Emma Wilson",
            "datetime": "2026-06-15T09:00:00",
        }
        reply = _w5_booking(classified)
        assert "Booked" in reply
        assert "Emma Wilson" in reply
        assert "Reminders set" in reply

    def test_happy_path_relative_datetime(self):
        classified = {
            "intent": "book_session",
            "client_name": "Alice Chen",
            "datetime": "Thursday 10:00",
        }
        reply = _w5_booking(classified)
        assert "Booked" in reply
        assert "Alice Chen" in reply

    def test_missing_client_name(self):
        classified = {"intent": "book_session", "client_name": None, "datetime": "2026-06-01T10:00:00"}
        reply = _w5_booking(classified)
        assert "book" in reply.lower() or "who" in reply.lower()

    def test_missing_datetime(self):
        classified = {"intent": "book_session", "client_name": "Lucy Park", "datetime": None}
        reply = _w5_booking(classified)
        assert "when" in reply.lower() or "date" in reply.lower() or "time" in reply.lower()

    def test_unknown_client(self):
        classified = {
            "intent": "book_session",
            "client_name": "Zxqy Nobody",
            "datetime": "2026-06-01T10:00:00",
        }
        reply = _w5_booking(classified)
        assert "couldn't find" in reply.lower()

    def test_ambiguous_client_triggers_disambiguation(self):
        classified = {
            "intent": "book_session",
            "client_name": "Ben",
            "datetime": "2026-06-01T10:00:00",
        }
        reply = _w5_booking(classified)
        assert "Ben Carter" in reply
        assert "Ben Nguyen" in reply

    def test_booking_schedules_three_jobs(self):
        """Each booking must create 2 reminders + 1 no-show check."""
        client = _client("Ryan O'Brien")
        dt = "2026-10-01T08:00:00"
        before = list_pending_jobs(client_id=client["id"])
        _w5_booking({"intent": "book_session", "client_name": "Ryan O'Brien", "datetime": dt})
        after = list_pending_jobs(client_id=client["id"])
        new_jobs = after[len(before):]
        assert len(new_jobs) == 3
        assert sum(1 for j in new_jobs if j["type"] == "reminder") == 2
        assert sum(1 for j in new_jobs if j["type"] == "noshow_check") == 1


# ---------------------------------------------------------------------------
# W6 — General Q&A workflow
# ---------------------------------------------------------------------------

class TestW6General:
    def test_fitness_question(self):
        classified = {
            "intent": "general",
            "raw_message": "What's the best rep range for hypertrophy?",
        }
        reply = _w6_general(classified)
        assert isinstance(reply, str)
        assert len(reply) > 20
        lower = reply.lower()
        assert any(w in lower for w in ("rep", "hypertrophy", "muscle", "range", "8", "12"))

    def test_general_question_no_hallucinated_client_data(self):
        classified = {
            "intent": "general",
            "raw_message": "How has my 10am client been doing?",
        }
        reply = _w6_general(classified)
        # Should redirect rather than make up data
        lower = reply.lower()
        assert any(w in lower for w in ("record", "progress", "look up", "check", "try asking", "need to"))

    def test_empty_message_handled(self):
        classified = {"intent": "general", "raw_message": ""}
        reply = _w6_general(classified)
        assert isinstance(reply, str)
