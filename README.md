# PT Tool

Agentic assistant for personal trainers. Receives messages via Telegram, classifies intent, and routes to the right workflow: log workouts, add notes, check progress, book sessions.

## Quick start (CLI)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in your keys

# Single message
python run.py "Ben did 110kg deadlift 3x5"

# Interactive REPL
python run.py
```

## Telegram bot setup

### 1. Create a bot

1. Open Telegram and message [@BotFather](https://t.me/BotFather)
2. Send `/newbot` and follow the prompts
3. Copy the token BotFather gives you

### 2. Get your chat ID

1. Start a conversation with your new bot (send `/start`)
2. Visit `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates` in a browser
3. Find `"chat": {"id": <number>}` in the response — that's your `TRAINER_CHAT_ID`

### 3. Configure .env

```
TELEGRAM_BOT_TOKEN=<token from BotFather>
TRAINER_CHAT_ID=<your chat ID>
```

### 4. Install dependencies

```bash
pip install -r requirements.txt
```

### 5. Run the server

```bash
python server.py
```

The server starts on port 8080 by default. Set `PORT=<n>` in `.env` to change it.

## Local testing with ngrok

Telegram needs a public HTTPS URL to deliver webhooks. ngrok creates a secure
tunnel from the internet to your local server.

### Install ngrok

```bash
# macOS
brew install ngrok

# or download from https://ngrok.com/download
```

Sign up for a free account at ngrok.com and authenticate:

```bash
ngrok config add-authtoken <your-authtoken>
```

### Start the tunnel

In a **separate terminal** (keep the server running in another):

```bash
ngrok http 8080
```

ngrok will print a forwarding URL like:

```
Forwarding  https://a1b2c3d4.ngrok-free.app -> http://localhost:5000
```

### Register the webhook

Run this once (replace the placeholders):

```bash
curl -X POST "https://api.telegram.org/bot<TOKEN>/setWebhook" \
     -d "url=https://<ngrok-subdomain>.ngrok-free.app/webhook"
```

You should see `{"ok":true,"result":true,"description":"Webhook was set"}`.

### Verify

```bash
curl "https://api.telegram.org/bot<TOKEN>/getWebhookInfo"
```

### Tear down

To remove the webhook when you're done:

```bash
curl "https://api.telegram.org/bot<TOKEN>/deleteWebhook"
```

## Deploy to Railway

Railway hosts the webhook server with a persistent public URL — no ngrok needed in production.

### 1. Push your code to GitHub

Make sure the repo contains `Procfile`, `runtime.txt`, and `requirements.txt` (no `.env` — secrets go in the Railway dashboard).

### 2. Create a Railway project

1. Go to [railway.app](https://railway.app) and click **New Project → Deploy from GitHub repo**
2. Select this repository
3. Railway auto-detects `Procfile` and starts the build

### 3. Set environment variables

In the Railway project dashboard → **Variables**, add every variable from the table below. Railway injects `PORT` automatically — do not set it manually.

### 4. Get your public URL

Railway → **Settings → Networking → Generate Domain**. Your webhook URL will be:

```
https://<your-app>.railway.app/webhook
```

### 5. Register the Telegram webhook

Run this once after deployment (replace placeholders):

```bash
curl -X POST "https://api.telegram.org/bot<TOKEN>/setWebhook" \
     -d "url=https://<your-app>.railway.app/webhook"
```

Verify:

```bash
curl "https://api.telegram.org/bot<TOKEN>/getWebhookInfo"
```

### Redeploys

Railway redeploys automatically on every push to the linked branch. The `_pending` disambiguation dict is in-memory — any redeploy resets it, so disambiguation prompts that were mid-flight will need to be re-sent. This is acceptable for a single-trainer tool.

---

## Environment variables

| Variable             | Set in Railway? | Description                                            |
|----------------------|-----------------|--------------------------------------------------------|
| `ANTHROPIC_API_KEY`  | Yes — required  | Anthropic API key                                      |
| `AIRTABLE_API_KEY`   | Yes — required  | Airtable personal access token                         |
| `AIRTABLE_BASE_ID`   | Yes — required  | Airtable base ID (from the base URL)                   |
| `TELEGRAM_BOT_TOKEN` | Yes — required  | Bot token from BotFather                               |
| `TRAINER_CHAT_ID`    | Yes — required  | Your Telegram chat ID (for reminders & no-show alerts) |
| `PORT`               | **Do not set**  | Injected automatically by Railway                      |
| `LOG_LEVEL`          | Optional        | Python log level (default: `INFO`)                     |

## Running tests

```bash
.venv/bin/pytest tests/ -v
```

Tests hit the real Airtable and Anthropic APIs — make sure `.env` is populated.

## Project structure

```
pt-tool/
├── server.py                  ← Telegram webhook server (Flask)
├── run.py                     ← CLI entry point (single-message + REPL)
├── agents/
│   ├── intent_classifier.py
│   ├── progress_summarizer.py
│   └── general_responder.py
├── tools/
│   ├── airtable.py
│   ├── scheduler.py           ← job store + Telegram delivery
│   └── telegram.py            ← Telegram Bot API helper
├── workflows/
│   └── dispatcher.py          ← W1–W7 routing
├── data/
│   └── schema.md
└── tests/
```
