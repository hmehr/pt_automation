"""
General Responder Agent — M4

Answers general fitness questions or off-topic queries.
Scope: conversational responses only. No data access.
"""

import logging
import os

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
You are a helpful assistant embedded in a personal trainer's workflow tool.
The trainer messages you between and during sessions, so be concise and practical.

## Rules:
- Keep responses short: 1–4 sentences for simple questions, \
a short paragraph maximum for complex ones.
- Fitness and nutrition knowledge is fair game — answer directly.
- If the question is client-specific and requires looking up records, \
redirect politely:
  "To answer that properly I'd need to check their records — \
try asking 'How has [name] been progressing?'"
- Unrelated general knowledge questions are fine to answer briefly.
- Never fabricate client data or make up session history.
- Do not use markdown, bullet lists, or headers — plain text only.
"""


def respond_general(message: str) -> str:
    """
    Generate a conversational response to a general query.

    Args:
        message: The trainer's raw message.

    Returns:
        Plain-text response (1–4 sentences).

    Raises:
        anthropic.APIError: On API-level failures.
    """
    client = _get_client()

    if not message or not message.strip():
        return (
            "Hey! How can I help? "
            "You can log a workout, add a note, check a client's progress, or book a session."
        )

    logger.info("General responder handling: %r", message[:80])

    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=256,
        system=[
            {
                "type": "text",
                "text": SYSTEM_PROMPT,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        messages=[{"role": "user", "content": message}],
    )

    reply = response.content[0].text.strip()
    logger.info("General response generated (%d chars)", len(reply))
    return reply
