"""
Progress Summarizer Agent — M4

Receives pre-fetched session history + client profile and generates
a plain-English progress summary for the trainer.
Scope: reasoning and synthesis only. No direct tool calls.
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
You are a concise progress analyst for a personal trainer assistant.
You receive a client profile and their recent session history in JSON, \
and you return a plain-English summary (3–6 sentences) for the trainer.

## Guidelines:
- Highlight clear trends: improving, plateauing, or declining performance.
- Flag anything worth attention: missed sessions, declining weights, \
injury mentions in notes, or long gaps between sessions.
- Be practical — the trainer is mid-session and needs actionable insight, \
not a data dump.
- If there are no sessions, say so clearly and suggest the trainer log the \
first one.
- Never fabricate numbers or trends not present in the data.
- Respond with plain text only — no JSON, no markdown headers, no bullet lists. \
Just flowing sentences the trainer can read at a glance.
"""


def summarize_progress(sessions: list[dict[str, Any]], client_profile: dict[str, Any]) -> str:
    """
    Generate a plain-English progress summary for the trainer.

    Args:
        sessions: List of session dicts from airtable_get_sessions,
                  sorted most-recent first.
        client_profile: Client record dict from Airtable
                        (id, name, status, notes, join_date, ...).

    Returns:
        Plain-text summary (3–6 sentences).

    Raises:
        anthropic.APIError: On API-level failures.
    """
    client = _get_client()

    payload = {
        "client": client_profile,
        "sessions": sessions,
        "session_count": len(sessions),
    }
    user_content = json.dumps(payload, indent=2, default=str)

    logger.info(
        "Summarising progress for %s (%d sessions)",
        client_profile.get("name", "unknown"),
        len(sessions),
    )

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
        messages=[{"role": "user", "content": user_content}],
    )

    summary = response.content[0].text.strip()
    logger.info("Progress summary generated (%d chars)", len(summary))
    return summary
