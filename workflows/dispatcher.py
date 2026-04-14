"""
W1 — Main Dispatch Workflow

Routes every incoming message through the intent classifier to the
appropriate workflow (W2–W7).

The optional `input_fn` parameter enables inline disambiguation: when
provided (e.g. the built-in `input` in interactive CLI mode), W7 prompts
the user and resolves the selection without returning to the caller.
When omitted (e.g. a WhatsApp webhook), W7 returns its prompt as a string
with an embedded [session:UUID] tag for external state management.
"""

import logging
from typing import Callable

from agents.general_responder import respond_general
from agents.intent_classifier import classify_intent
from agents.progress_summarizer import summarize_progress
from tools.airtable import (
    airtable_create_booking,
    airtable_get_sessions,
    airtable_lookup_client,
    airtable_read_pending,
    airtable_resolve_pending,
    airtable_write_note,
    airtable_write_pending,
    airtable_write_session,
)
from tools.scheduler import schedule_noshow_check, schedule_reminder

logger = logging.getLogger(__name__)

VALID_INTENTS = {"log_workout", "add_note", "ask_progress", "book_session", "general"}

# Type alias for the optional interactive input function
InputFn = Callable[[str], str] | None


def dispatch(
    raw_message: str,
    pending_session_id: str | None = None,
    input_fn: InputFn = None,
) -> str:
    """
    Entry point for every incoming trainer message.

    Args:
        raw_message: Raw text from WhatsApp/SMS.
        pending_session_id: If set, this message is a disambiguation reply —
                            resolve the pending action instead of re-classifying.
                            Used in async/webhook flows.
        input_fn: Optional callable used to read the disambiguation selection
                  interactively (e.g. the built-in `input`). When provided,
                  W7 resolves inline and never embeds a [session:UUID] tag.

    Returns:
        Reply string to send back to the trainer.
    """
    # -------------------------------------------------------------------
    # W7 resume path (async/webhook): incoming message is a selection reply
    # -------------------------------------------------------------------
    if pending_session_id:
        return _w7_resolve(raw_message, pending_session_id)

    # -------------------------------------------------------------------
    # W1: classify intent
    # -------------------------------------------------------------------
    try:
        classified = classify_intent(raw_message)
    except Exception as exc:
        logger.error("Intent classification failed: %s", exc)
        return "Something went wrong — I've logged the issue. Please try again."

    intent = classified.get("intent", "general")
    if intent not in VALID_INTENTS:
        logger.warning("Unknown intent %r, defaulting to general", intent)
        intent = "general"
        classified["intent"] = intent

    logger.info("Dispatching intent=%s", intent)

    try:
        if intent == "log_workout":
            return _w2_log_workout(classified, input_fn)
        elif intent == "add_note":
            return _w3_add_note(classified, input_fn)
        elif intent == "ask_progress":
            return _w4_progress(classified, input_fn)
        elif intent == "book_session":
            return _w5_booking(classified, input_fn)
        else:
            return _w6_general(classified)
    except Exception as exc:
        logger.error("Workflow error for intent=%s: %s", intent, exc, exc_info=True)
        return "Something went wrong — I've logged the issue. Please try again."


# ---------------------------------------------------------------------------
# W2 — Log Workout
# ---------------------------------------------------------------------------

def _w2_log_workout(classified: dict, input_fn: InputFn = None) -> str:
    client_name = classified.get("client_name")
    if not client_name:
        return "I couldn't identify a client name in that message. Who was the session for?"

    exercise = classified.get("exercise")
    if not exercise:
        return f"Got it — but which exercise did {client_name} do?"

    lookup = airtable_lookup_client(client_name)

    if lookup["status"] == "not_found":
        return f"I couldn't find a client named {client_name}. Can you check the spelling?"

    if lookup["status"] == "multiple":
        return _w7_start(classified, lookup["candidates"], input_fn)

    client = lookup["client"]
    data = {
        "exercise": exercise,
        "weight_kg": classified.get("weight_kg"),
        "sets": classified.get("sets"),
        "reps": classified.get("reps"),
        "notes": classified.get("note_text"),
        "date": None,
    }
    airtable_write_session(client["id"], data)

    parts = [exercise]
    if data["weight_kg"] is not None:
        parts.append(f"{data['weight_kg']}kg")
    if data["sets"] and data["reps"]:
        parts.append(f"{data['sets']}x{data['reps']}")
    elif data["sets"]:
        parts.append(f"{data['sets']} sets")
    return f"Logged: {' '.join(parts)} for {client['name']} ✓"


# ---------------------------------------------------------------------------
# W3 — Add Note
# ---------------------------------------------------------------------------

def _w3_add_note(classified: dict, input_fn: InputFn = None) -> str:
    client_name = classified.get("client_name")
    if not client_name:
        return "I couldn't identify a client name in that message. Who is the note for?"

    note_text = classified.get("note_text") or classified.get("raw_message")
    if not note_text:
        return f"What would you like to note about {client_name}?"

    lookup = airtable_lookup_client(client_name)

    if lookup["status"] == "not_found":
        return f"I couldn't find a client named {client_name}. Can you check the spelling?"

    if lookup["status"] == "multiple":
        return _w7_start(classified, lookup["candidates"], input_fn)

    client = lookup["client"]
    airtable_write_note(client["id"], note_text)
    return f"Note saved for {client['name']} ✓"


# ---------------------------------------------------------------------------
# W4 — Progress Summary
# ---------------------------------------------------------------------------

def _w4_progress(classified: dict, input_fn: InputFn = None) -> str:
    client_name = classified.get("client_name")
    if not client_name:
        return "Which client would you like a progress summary for?"

    lookup = airtable_lookup_client(client_name)

    if lookup["status"] == "not_found":
        return f"I couldn't find a client named {client_name}. Can you check the spelling?"

    if lookup["status"] == "multiple":
        return _w7_start(classified, lookup["candidates"], input_fn)

    client = lookup["client"]
    sessions = airtable_get_sessions(client["id"], last_n=10)

    if not sessions:
        return (
            f"No sessions recorded for {client['name']} yet. "
            "Log their first workout to start tracking progress."
        )

    return summarize_progress(sessions, client)


# ---------------------------------------------------------------------------
# W5 — Booking
# ---------------------------------------------------------------------------

def _w5_booking(classified: dict, input_fn: InputFn = None) -> str:
    client_name = classified.get("client_name")
    if not client_name:
        return "Who would you like to book a session for?"

    datetime_str = classified.get("datetime")
    if not datetime_str:
        return f"When should I book {client_name}? (date and time)"

    lookup = airtable_lookup_client(client_name)

    if lookup["status"] == "not_found":
        return f"I couldn't find a client named {client_name}. Can you check the spelling?"

    if lookup["status"] == "multiple":
        return _w7_start(classified, lookup["candidates"], input_fn)

    client = lookup["client"]
    airtable_create_booking(client["id"], datetime_str)
    schedule_reminder(client["id"], datetime_str, offset_hours=24, client_name=client["name"])
    schedule_reminder(client["id"], datetime_str, offset_hours=1, client_name=client["name"])
    schedule_noshow_check(client["id"], datetime_str, offset_minutes=60, client_name=client["name"])

    return f"Booked {client['name']} for {datetime_str}. Reminders set ✓"


# ---------------------------------------------------------------------------
# W6 — General Q&A
# ---------------------------------------------------------------------------

def _w6_general(classified: dict) -> str:
    raw = classified.get("raw_message", "")
    return respond_general(raw)


# ---------------------------------------------------------------------------
# W7 — Disambiguation
# ---------------------------------------------------------------------------

def _w7_start(action: dict, candidates: list, input_fn: InputFn = None) -> str:
    """
    Store pending state and present the disambiguation question.

    Interactive mode (input_fn provided):
        Prints the candidate list, reads a selection via input_fn, resolves
        inline, and returns the final workflow reply — caller never sees a
        [session:UUID] tag and needs no external state.

    Async/webhook mode (input_fn is None):
        Returns the candidate list as a string with [session:UUID] embedded.
        The caller is responsible for storing the session ID and passing it
        back via dispatch(pending_session_id=...) on the next turn.
    """
    session_id = airtable_write_pending(action, candidates)

    lines = [f"I found {len(candidates)} clients with that name:"]
    for i, c in enumerate(candidates, 1):
        join = f"joined {c['join_date']}" if c.get("join_date") else ""
        lines.append(f"  {i}. {c['name']}{' — ' + join if join else ''}")
    lines.append("Which one?")
    prompt_text = "\n".join(lines)

    if input_fn is not None:
        # --- Interactive mode: resolve in one go ---
        print(f"\nPT Tool: {prompt_text}\n", flush=True)
        try:
            selection = input_fn("  Pick a client (number or name): ").strip()
        except (EOFError, KeyboardInterrupt):
            return "Disambiguation cancelled."
        return _w7_resolve(selection, session_id)

    # --- Async/webhook mode: return prompt + embedded session tag ---
    lines.append(f"[session:{session_id}]")
    return "\n".join(lines)


def _w7_resolve(selection: str, session_id: str) -> str:
    """Resume original workflow after the trainer picks a client."""
    try:
        pending = airtable_read_pending(session_id)
    except KeyError:
        return "I couldn't find the pending action. Please try your message again."

    candidates = pending["candidates"]
    action = pending["action"]

    chosen = None
    stripped = selection.strip()
    if stripped.isdigit():
        idx = int(stripped) - 1
        if 0 <= idx < len(candidates):
            chosen = candidates[idx]
    else:
        lower = stripped.lower()
        for c in candidates:
            if lower in c["name"].lower():
                chosen = c
                break

    if chosen is None:
        names = ", ".join(c["name"] for c in candidates)
        return (
            f"I didn't understand that. "
            f"Please reply with a number (1–{len(candidates)}) "
            f"or a name from: {names}"
        )

    airtable_resolve_pending(pending["record_id"])
    action["client_name"] = chosen["name"]
    intent = action.get("intent")

    if intent == "log_workout":
        data = {
            "exercise": action.get("exercise"),
            "weight_kg": action.get("weight_kg"),
            "sets": action.get("sets"),
            "reps": action.get("reps"),
            "notes": action.get("note_text"),
            "date": None,
        }
        airtable_write_session(chosen["id"], data)
        parts = [data["exercise"] or "session"]
        if data["weight_kg"] is not None:
            parts.append(f"{data['weight_kg']}kg")
        if data["sets"] and data["reps"]:
            parts.append(f"{data['sets']}x{data['reps']}")
        return f"Logged: {' '.join(parts)} for {chosen['name']} ✓"

    elif intent == "add_note":
        note_text = action.get("note_text") or action.get("raw_message", "")
        airtable_write_note(chosen["id"], note_text)
        return f"Note saved for {chosen['name']} ✓"

    elif intent == "ask_progress":
        sessions = airtable_get_sessions(chosen["id"], last_n=10)
        if not sessions:
            return (
                f"No sessions recorded for {chosen['name']} yet. "
                "Log their first workout to start tracking progress."
            )
        return summarize_progress(sessions, chosen)

    elif intent == "book_session":
        datetime_str = action.get("datetime")
        if not datetime_str:
            return f"Selected {chosen['name']}. When should I book the session?"
        airtable_create_booking(chosen["id"], datetime_str)
        schedule_reminder(chosen["id"], datetime_str, offset_hours=24, client_name=chosen["name"])
        schedule_reminder(chosen["id"], datetime_str, offset_hours=1, client_name=chosen["name"])
        schedule_noshow_check(chosen["id"], datetime_str, offset_minutes=60, client_name=chosen["name"])
        return f"Booked {chosen['name']} for {datetime_str}. Reminders set ✓"

    return f"Selected {chosen['name']}. Please re-send your original message to continue."
