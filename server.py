"""
PT Tool — Telegram Bot Webhook Server

Receives Telegram updates, passes them through the dispatch workflow,
and sends replies back. Also runs a background thread that delivers
scheduled reminders and no-show alerts via Telegram.

Setup:
    1. Set TELEGRAM_BOT_TOKEN and TRAINER_CHAT_ID in .env
    2. python server.py
    3. In a separate terminal: ngrok http 5000
    4. Register the webhook:
       curl -X POST "https://api.telegram.org/bot<TOKEN>/setWebhook" \
            -d "url=https://<ngrok-subdomain>.ngrok-free.app/webhook"
"""

import logging
import os
import re
import threading
import time

from dotenv import load_dotenv
from flask import Flask, jsonify, request

load_dotenv()

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format="%(levelname)s  %(name)s  %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Imports (after dotenv)
# ---------------------------------------------------------------------------
from tools.scheduler import deliver_due_jobs      # noqa: E402
from tools.telegram import send_message           # noqa: E402
from workflows.dispatcher import dispatch         # noqa: E402

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
_SESSION_RE = re.compile(r"\[session:([a-f0-9-]{36})\]")

# In-memory map: chat_id (int) → pending disambiguation session_id (str).
# When W7 returns a [session:UUID] tag, we store it here and consume it on
# the next message from the same chat.
_pending: dict[int, str] = {}

app = Flask(__name__)


# ---------------------------------------------------------------------------
# Webhook handler
# ---------------------------------------------------------------------------

@app.route("/webhook", methods=["POST"])
def webhook():
    update = request.get_json(silent=True)
    if not update:
        return jsonify({"ok": True})

    # Accept both fresh messages and edited messages
    message = update.get("message") or update.get("edited_message")
    if not message:
        return jsonify({"ok": True})  # callback queries, channel posts, etc.

    chat_id: int = message["chat"]["id"]
    text: str = (message.get("text") or "").strip()

    if not text:
        return jsonify({"ok": True})  # sticker, photo, voice — ignore

    logger.info("Telegram [chat=%s]: %r", chat_id, text[:80])

    # Check whether this chat is waiting for a disambiguation reply
    pending_session_id = _pending.pop(chat_id, None)

    reply = dispatch(text, pending_session_id=pending_session_id)

    # If W7 embedded a session tag, store it for the next turn
    match = _SESSION_RE.search(reply)
    if match:
        _pending[chat_id] = match.group(1)
        display = _SESSION_RE.sub("", reply).strip()
    else:
        display = reply

    send_message(chat_id, display)
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Background delivery thread
# ---------------------------------------------------------------------------

def _delivery_loop() -> None:
    """Poll scheduler_jobs.json every 60 s and deliver any due jobs."""
    trainer_chat_id_str = os.environ.get("TRAINER_CHAT_ID", "")
    if not trainer_chat_id_str:
        logger.warning("TRAINER_CHAT_ID not set — scheduled delivery disabled")
        return

    try:
        trainer_chat_id = int(trainer_chat_id_str)
    except ValueError:
        logger.error("TRAINER_CHAT_ID is not a valid integer: %r", trainer_chat_id_str)
        return

    logger.info("Delivery loop started (trainer_chat_id=%d)", trainer_chat_id)
    while True:
        time.sleep(60)
        try:
            count = deliver_due_jobs(trainer_chat_id)
            if count:
                logger.info("Delivered %d scheduled job(s)", count)
        except Exception as exc:
            logger.error("Delivery loop error: %s", exc)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    # Start the background delivery thread before Flask begins serving
    _thread = threading.Thread(target=_delivery_loop, daemon=True, name="delivery-loop")
    _thread.start()

    port = int(os.environ.get("PORT", 8080))
    logger.info("PT Tool webhook server starting on port %d", port)
    app.run(host="0.0.0.0", port=port, debug=False)
