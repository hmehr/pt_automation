"""
Intent Classifier Agent — M2

Parses raw freeform trainer messages into structured JSON.
Scope: classification only. No data reads or writes.
"""

import json
import logging
import os
from typing import Any

import anthropic
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

_client: anthropic.Anthropic | None = None


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    return _client


SYSTEM_PROMPT = """\
You are an intent classifier for a personal trainer assistant. \
Parse the trainer's raw freeform message into structured JSON.

## Output format (always valid JSON, nothing else):
{
  "intent": "log_workout | add_note | ask_progress | book_session | general",
  "client_name": "string or null",
  "exercise": "string or null",
  "weight_kg": number or null,
  "sets": number or null,
  "reps": number or null,
  "note_text": "string or null",
  "datetime": "ISO string or relative expression or null",
  "raw_message": "original text verbatim"
}

## Intent definitions:
- log_workout: trainer is recording a completed exercise set (requires client + exercise)
- add_note: trainer is saving an observation or note about a client
- ask_progress: trainer wants a progress summary for a client
- book_session: trainer is scheduling a future appointment
- general: fitness Q&A, general questions, or anything that doesn't fit above

## Rules:
1. Always return valid JSON. Never return prose, markdown, or explanation.
2. If intent is ambiguous or unclear, default to "general".
3. Extract as many structured fields as possible even from partial inputs.
4. weight_kg, sets, reps must be numbers (not strings). Convert units if needed \
(e.g. "225 lbs" → 102.1).
5. For datetime: extract as-is if relative (e.g. "Thursday 10am"), \
or as ISO 8601 if absolute.
6. note_text: summarise the note content concisely from the message.
7. Do NOT access any external service or invent data not present in the message.

## Examples:
Input:  "Ben did 110kg deadlift 3x5"
Output: {"intent":"log_workout","client_name":"Ben","exercise":"deadlift",\
"weight_kg":110,"sets":3,"reps":5,"note_text":null,"datetime":null,\
"raw_message":"Ben did 110kg deadlift 3x5"}

Input:  "Alice was really strong today, PR on bench"
Output: {"intent":"add_note","client_name":"Alice","exercise":null,\
"weight_kg":null,"sets":null,"reps":null,"note_text":"PR on bench, very strong session",\
"datetime":null,"raw_message":"Alice was really strong today, PR on bench"}

Input:  "How has Marcus been progressing?"
Output: {"intent":"ask_progress","client_name":"Marcus","exercise":null,\
"weight_kg":null,"sets":null,"reps":null,"note_text":null,"datetime":null,\
"raw_message":"How has Marcus been progressing?"}

Input:  "Book Sarah Thursday 10am"
Output: {"intent":"book_session","client_name":"Sarah","exercise":null,\
"weight_kg":null,"sets":null,"reps":null,"note_text":null,\
"datetime":"Thursday 10:00","raw_message":"Book Sarah Thursday 10am"}

Input:  "What's a good warmup for lower back pain?"
Output: {"intent":"general","client_name":null,"exercise":null,\
"weight_kg":null,"sets":null,"reps":null,"note_text":null,"datetime":null,\
"raw_message":"What's a good warmup for lower back pain?"}
"""


def classify_intent(raw_message: str) -> dict[str, Any]:
    """
    Classify the intent of a raw trainer message.

    Args:
        raw_message: The freeform text sent by the trainer.

    Returns:
        Structured dict with intent, extracted fields, and raw_message.

    Raises:
        ValueError: If the model returns malformed JSON.
        anthropic.APIError: On API-level failures.
    """
    client = _get_client()

    logger.info("Classifying intent for message: %r", raw_message)

    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=512,
        system=[
            {
                "type": "text",
                "text": SYSTEM_PROMPT,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        messages=[{"role": "user", "content": raw_message}],
    )

    raw_output = response.content[0].text.strip()
    # Strip markdown code fences the model occasionally adds despite instructions
    if raw_output.startswith("```"):
        raw_output = raw_output.split("\n", 1)[-1]  # drop the opening ```json line
        raw_output = raw_output.rsplit("```", 1)[0].strip()
    logger.debug("Raw classifier output: %s", raw_output)

    try:
        result = json.loads(raw_output)
    except json.JSONDecodeError as exc:
        logger.error("Classifier returned non-JSON: %s", raw_output)
        raise ValueError(f"Classifier returned non-JSON output: {raw_output!r}") from exc

    # Guarantee raw_message is always present
    result.setdefault("raw_message", raw_message)

    logger.info("Classified intent: %s", result.get("intent"))
    return result
