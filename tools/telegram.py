"""
Telegram Bot API helper.

Shared by server.py (sending replies) and scheduler.py (delivering reminders).
Uses lazy token initialisation so import does not crash when TELEGRAM_BOT_TOKEN
is absent (e.g. in unit-test environments that only exercise Airtable paths).
"""

import logging
import os

import httpx
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

_TELEGRAM_BASE = "https://api.telegram.org"


def _api_url(method: str) -> str:
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    return f"{_TELEGRAM_BASE}/bot{token}/{method}"


def send_message(chat_id: int | str, text: str) -> bool:
    """
    Send a plain-text Telegram message to chat_id.

    Args:
        chat_id: Telegram chat ID (int or string).
        text:    Message body.

    Returns:
        True on success, False on failure (error is logged).
    """
    try:
        r = httpx.post(
            _api_url("sendMessage"),
            json={"chat_id": chat_id, "text": text},
            timeout=10,
        )
        if r.is_success:
            logger.info("Telegram → chat %s: %r", chat_id, text[:60])
            return True
        logger.error(
            "Telegram sendMessage failed %s: %s", r.status_code, r.text[:200]
        )
        return False
    except Exception as exc:
        logger.error("Telegram sendMessage error: %s", exc)
        return False
