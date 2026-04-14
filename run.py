#!/usr/bin/env python3
"""
PT Tool — M5 CLI entry point.

Single-message mode:
    python run.py "Ben did 110kg deadlift 3x5"
    python run.py "How has Sarah been progressing?"
    python run.py "Book Marcus Thursday 10am"

Interactive REPL (no args):
    python run.py

In interactive mode, disambiguation is resolved inline: when the tool
asks you to pick between two clients, just type a number — no separate
process, no session-ID bookkeeping.
"""

import logging
import os
import re
import sys

from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Logging — INFO to stderr so stdout stays clean for the trainer reply
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format="%(levelname)s  %(name)s  %(message)s",
    stream=sys.stderr,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

# ---------------------------------------------------------------------------
# Imports (after dotenv so env vars are present for singleton clients)
# ---------------------------------------------------------------------------
from agents.intent_classifier import classify_intent  # noqa: E402
from workflows.dispatcher import dispatch              # noqa: E402

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
INTENT_TO_WORKFLOW = {
    "log_workout":  "W2 — Log Workout",
    "add_note":     "W3 — Add Note",
    "ask_progress": "W4 — Progress Summary",
    "book_session": "W5 — Booking",
    "general":      "W6 — General Q&A",
}

# Matches the [session:UUID] tag in async/webhook disambiguation replies
_SESSION_RE = re.compile(r"\[session:([a-f0-9-]{36})\]")

DIM   = "\033[2m"
RESET = "\033[0m"


# ---------------------------------------------------------------------------
# Debug line
# ---------------------------------------------------------------------------

def _format_debug(classified: dict) -> str:
    intent = classified.get("intent", "unknown")
    workflow = INTENT_TO_WORKFLOW.get(intent, "?")
    line = f"intent={intent}  →  {workflow}"

    extras = []
    if classified.get("client_name"):
        extras.append(f"client={classified['client_name']!r}")
    if classified.get("exercise"):
        extras.append(f"exercise={classified['exercise']!r}")
    if classified.get("weight_kg") is not None:
        extras.append(f"weight={classified['weight_kg']}kg")
    if classified.get("sets") and classified.get("reps"):
        extras.append(f"{int(classified['sets'])}×{int(classified['reps'])}")
    elif classified.get("sets"):
        extras.append(f"sets={classified['sets']}")
    if classified.get("datetime"):
        extras.append(f"datetime={classified['datetime']!r}")
    if classified.get("note_text"):
        note = classified["note_text"]
        extras.append(f"note={note[:40]!r}{'…' if len(note) > 40 else ''}")

    if extras:
        line += "\n         " + "  ".join(extras)
    return line


def _print_debug(classified: dict) -> None:
    print(f"\n{DIM}  [debug] {_format_debug(classified)}{RESET}", flush=True)


# ---------------------------------------------------------------------------
# Single-message mode
# ---------------------------------------------------------------------------

def run_once(message: str) -> None:
    """
    Classify, print debug, dispatch, print reply.

    Disambiguation in single-message mode returns the candidate list with
    a [session:UUID] hint — useful for scripting or one-shot testing.
    """
    try:
        classified = classify_intent(message)
        _print_debug(classified)
    except Exception as exc:
        print(f"\n{DIM}  [debug] classifier error: {exc}{RESET}", flush=True)

    # No input_fn — disambiguation returns the prompt + [session:UUID] tag
    reply = dispatch(message)

    match = _SESSION_RE.search(reply)
    display = _SESSION_RE.sub("", reply).strip()

    print(f"\n{display}\n")
    if match:
        print(
            f"{DIM}  [To resolve: python run.py for interactive mode]{RESET}\n"
        )


# ---------------------------------------------------------------------------
# Interactive REPL
# ---------------------------------------------------------------------------

def run_repl() -> None:
    """
    Interactive loop.

    Passes `input_fn=input` to dispatch so that W7 (disambiguation)
    resolves inline — the REPL itself never needs to track session IDs.
    """
    print("PT Tool — interactive mode  (type 'quit' or Ctrl-C to exit)\n")

    while True:
        try:
            raw = input("You: ")
        except (EOFError, KeyboardInterrupt):
            print("\nBye.")
            break

        message = raw.strip()
        if not message:
            continue
        if message.lower() in ("quit", "exit", "q"):
            print("Bye.")
            break

        try:
            classified = classify_intent(message)
            _print_debug(classified)
        except Exception as exc:
            print(f"\n{DIM}  [debug] classifier error: {exc}{RESET}", flush=True)

        # input_fn=input lets W7 ask for disambiguation inline
        reply = dispatch(message, input_fn=input)
        print(f"\nPT Tool: {reply}\n")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    if len(sys.argv) > 1:
        run_once(" ".join(sys.argv[1:]))
    else:
        run_repl()
