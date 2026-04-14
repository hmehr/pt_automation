"""
M2 Intent Classifier — 20 test cases.

Each test sends a raw message to the classifier and asserts:
  - intent is correct
  - key extracted fields are present / correct where specified

Run with:
    pytest tests/test_intents.py -v

Requires ANTHROPIC_API_KEY in the environment (or .env file).
"""

import pytest
from agents.intent_classifier import classify_intent


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def assert_intent(msg: str, expected_intent: str, **field_checks) -> dict:
    """Call classifier, assert intent and any extra field checks."""
    result = classify_intent(msg)
    assert result["intent"] == expected_intent, (
        f"Expected intent={expected_intent!r}, got {result['intent']!r}\n"
        f"  message: {msg!r}\n"
        f"  full result: {result}"
    )
    for field, expected in field_checks.items():
        actual = result.get(field)
        assert actual == expected, (
            f"Field {field!r}: expected {expected!r}, got {actual!r}\n"
            f"  message: {msg!r}"
        )
    return result


# ---------------------------------------------------------------------------
# log_workout — 7 cases
# ---------------------------------------------------------------------------

def test_log_basic_deadlift():
    """Standard: name + exercise + weight + sets x reps."""
    assert_intent(
        "Ben did 110kg deadlift 3x5",
        "log_workout",
        client_name="Ben",
        exercise="deadlift",
        weight_kg=110,
        sets=3,
        reps=5,
    )


def test_log_squat_no_weight():
    """Workout log without a weight — weight_kg should be null."""
    result = assert_intent(
        "Tom smashed squats today — 5 sets of 8",
        "log_workout",
        client_name="Tom",
    )
    assert result["sets"] == 5
    assert result["reps"] == 8


def test_log_bench_pounds_conversion():
    """Weight given in lbs — should convert to kg (≈ 102 kg)."""
    result = assert_intent(
        "Jordan benched 225 lbs for 4x6",
        "log_workout",
        client_name="Jordan",
        exercise="bench press",
        sets=4,
        reps=6,
    )
    # 225 lbs ≈ 102.1 kg — allow ±2 kg tolerance
    assert result["weight_kg"] is not None
    assert 100 <= result["weight_kg"] <= 104, f"weight_kg={result['weight_kg']}"


def test_log_overhead_press():
    """OHP with kg specified."""
    assert_intent(
        "Maria overhead pressed 45kg 3x8 today",
        "log_workout",
        client_name="Maria",
        sets=3,
        reps=8,
        weight_kg=45,
    )


def test_log_informal_phrasing():
    """Informal phrasing — 'hit' instead of 'did'."""
    result = assert_intent(
        "Jake hit a 180kg back squat for 2 reps",
        "log_workout",
        client_name="Jake",
        weight_kg=180,
        reps=2,
    )
    assert "squat" in (result.get("exercise") or "").lower()


def test_log_with_notes():
    """Workout log that also contains a quality note."""
    result = assert_intent(
        "Emma did 60kg RDL 3x10 — felt easy, good form",
        "log_workout",
        client_name="Emma",
        weight_kg=60,
        sets=3,
        reps=10,
    )
    # note_text should capture the quality observation
    assert result.get("note_text") is not None


def test_log_first_name_only():
    """Client referred to by first name only."""
    assert_intent(
        "Chris – barbell row 80kg 4x8",
        "log_workout",
        client_name="Chris",
        weight_kg=80,
        sets=4,
        reps=8,
    )


# ---------------------------------------------------------------------------
# add_note — 4 cases
# ---------------------------------------------------------------------------

def test_note_pr():
    """PR observation — no exercise detail, just the note."""
    result = assert_intent(
        "Alice was really strong today, PR on bench",
        "add_note",
        client_name="Alice",
    )
    assert result["note_text"] is not None
    assert result["note_text"].strip() != ""


def test_note_injury():
    """Injury flag — important note to capture."""
    result = assert_intent(
        "Liam mentioned his left knee has been sore all week",
        "add_note",
        client_name="Liam",
    )
    assert result["note_text"] is not None
    assert "knee" in result["note_text"].lower()


def test_note_missed_session():
    """Absence note."""
    result = assert_intent(
        "Sophia missed her session — said she was travelling",
        "add_note",
        client_name="Sophia",
    )
    assert result["note_text"] is not None


def test_note_motivation():
    """Positive motivational note."""
    result = assert_intent(
        "Noah is really motivated lately, been showing up 10 mins early",
        "add_note",
        client_name="Noah",
    )
    assert result["note_text"] is not None


# ---------------------------------------------------------------------------
# ask_progress — 3 cases
# ---------------------------------------------------------------------------

def test_progress_basic():
    """Direct progress question."""
    assert_intent(
        "How has Marcus been progressing?",
        "ask_progress",
        client_name="Marcus",
    )


def test_progress_informal():
    """Informal phrasing — 'how's X doing'."""
    result = assert_intent(
        "How's Lucy getting on with her strength training?",
        "ask_progress",
        client_name="Lucy",
    )
    assert result["client_name"] is not None


def test_progress_last_month():
    """Progress question with a timeframe mentioned."""
    result = assert_intent(
        "Show me how Ryan has done over the last month",
        "ask_progress",
        client_name="Ryan",
    )
    assert result["intent"] == "ask_progress"


# ---------------------------------------------------------------------------
# book_session — 3 cases
# ---------------------------------------------------------------------------

def test_book_day_time():
    """Basic booking with day + time."""
    result = assert_intent(
        "Book Sarah Thursday 10am",
        "book_session",
        client_name="Sarah",
    )
    assert result["datetime"] is not None
    assert "thursday" in (result["datetime"] or "").lower() or "10" in (result["datetime"] or "")


def test_book_full_date():
    """Booking with a specific calendar date."""
    result = assert_intent(
        "Schedule a session with Daniel on Monday at 7:30am",
        "book_session",
        client_name="Daniel",
    )
    assert result["datetime"] is not None


def test_book_next_week():
    """Booking with relative 'next week' phrasing."""
    result = assert_intent(
        "Can you book Priya in for next Tuesday afternoon?",
        "book_session",
        client_name="Priya",
    )
    assert result["datetime"] is not None


# ---------------------------------------------------------------------------
# general — 3 cases
# ---------------------------------------------------------------------------

def test_general_fitness_question():
    """Classic general fitness Q&A."""
    assert_intent(
        "What's a good warmup for lower back pain?",
        "general",
    )


def test_general_nutrition():
    """Nutrition question with no client context."""
    assert_intent(
        "How much protein should someone eat per day to build muscle?",
        "general",
    )


def test_general_off_topic():
    """Off-topic query — should default to general."""
    assert_intent(
        "What time does the gym close on Sundays?",
        "general",
    )
