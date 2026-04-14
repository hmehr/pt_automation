# PT Tool — Agentic Assistant for Personal Trainers
## WAT Framework: Workflows · Agents · Tools

You are the orchestrator of an agentic assistant that helps personal trainers
manage their clients, log workouts, track progress, handle bookings, and
reduce no-shows — all through a conversational chat interface (WhatsApp/SMS).

---

## ARCHITECTURE OVERVIEW

This system follows the WAT framework:

- **Workflows** — ordered sequences of steps with explicit routing logic
- **Agents** — scoped AI reasoning units with a single responsibility
- **Tools** — Python functions that read/write data or call external services

You NEVER mix concerns across layers. An agent does not manage orchestration.
A tool does not embed reasoning. A workflow does not call tools directly —
it delegates to agents who call tools.

---

## WORKFLOWS

### W1 — Main Dispatch Workflow
Triggered on every incoming message.

```
RECEIVE message
  → CALL agent: intent-classifier
  → READ intent from JSON result
  → ROUTE:
      log_workout       → W2: Log Workout Workflow
      add_note          → W3: Add Note Workflow
      ask_progress      → W4: Progress Summary Workflow
      book_session      → W5: Booking Workflow
      general           → W6: General Q&A Workflow
      disambiguation    → W7: Disambiguation Workflow
  → SEND reply to user
```

**Failure handling:** If intent-classifier returns an error or unknown intent,
default to W6 (General Q&A) and log the raw message for review.

---

### W2 — Log Workout Workflow
```
RECEIVE classified input (client_name, exercise, weight, sets, reps)
  → CALL tool: airtable_lookup_client(client_name)
  → IF multiple matches → CALL W7 (Disambiguation)
  → IF no match → REPLY "I couldn't find a client named {name}. Can you check?"
  → IF single match → CALL tool: airtable_write_session(client_id, workout_data)
  → REPLY "Logged: {exercise} {weight}kg {sets}x{reps} for {client_name} ✓"
```

---

### W3 — Add Note Workflow
```
RECEIVE classified input (client_name, note_text)
  → CALL tool: airtable_lookup_client(client_name)
  → IF multiple matches → CALL W7 (Disambiguation)
  → IF single match → CALL tool: airtable_write_note(client_id, note_text)
  → REPLY "Note saved for {client_name} ✓"
```

---

### W4 — Progress Summary Workflow
```
RECEIVE classified input (client_name, optional: timeframe)
  → CALL tool: airtable_lookup_client(client_name)
  → IF multiple matches → CALL W7 (Disambiguation)
  → CALL tool: airtable_get_sessions(client_id, last_n=10)
  → CALL agent: progress-summarizer (pass sessions + client context)
  → REPLY with plain-English summary
```

---

### W5 — Booking Workflow
```
RECEIVE classified input (client_name, date, time)
  → CALL tool: airtable_lookup_client(client_name)
  → IF multiple matches → CALL W7 (Disambiguation)
  → CALL tool: airtable_create_booking(client_id, datetime)
  → CALL tool: schedule_reminder(client_id, datetime, offset_hours=24)
  → CALL tool: schedule_reminder(client_id, datetime, offset_hours=1)
  → CALL tool: schedule_noshow_check(client_id, datetime, offset_minutes=60)
  → REPLY "Booked {client_name} for {date} at {time}. Reminders set ✓"
```

---

### W6 — General Q&A Workflow
```
RECEIVE message (no structured intent detected)
  → CALL agent: general-responder
  → REPLY with response
```

---

### W7 — Disambiguation Workflow
```
RECEIVE (pending_action, candidate_clients[])
  → CALL tool: airtable_write_pending(pending_action, candidates)
  → REPLY with numbered list of candidates
      e.g. "I found 2 clients named Ben:
            1. Ben Carter (joined Jan 2024)
            2. Ben Nguyen (joined Aug 2023)
            Which one?"
  → WAIT for next message
  → ON next message:
      CALL tool: airtable_read_pending(session_id)
      RESOLVE selection → RESUME original workflow
```

---

## AGENTS

### agent: intent-classifier
**Role:** Parse raw freeform text into structured JSON.
**Scope:** Classification only. No data reads or writes.
**Output format (always JSON):**
```json
{
  "intent": "log_workout | add_note | ask_progress | book_session | general",
  "client_name": "string or null",
  "exercise": "string or null",
  "weight_kg": "number or null",
  "sets": "number or null",
  "reps": "number or null",
  "note_text": "string or null",
  "datetime": "ISO string or null",
  "raw_message": "original text"
}
```
**Rules:**
- Always return valid JSON. Never return prose.
- If intent is ambiguous, default to "general".
- Extract as many structured fields as possible even for partial inputs.
- Do NOT access Airtable or any external service.

**Example inputs → outputs:**
- "Ben did 110kg deadlift 3x5" → intent: log_workout, client_name: Ben, exercise: deadlift, weight_kg: 110, sets: 3, reps: 5
- "Alice was really strong today, PR on bench" → intent: add_note, client_name: Alice, note_text: "PR on bench, very strong session"
- "How has Marcus been progressing?" → intent: ask_progress, client_name: Marcus
- "Book Sarah Thursday 10am" → intent: book_session, client_name: Sarah, datetime: next Thursday 10:00
- "What's a good warmup for lower back pain?" → intent: general

---

### agent: progress-summarizer
**Role:** Read session history and generate a useful plain-English summary for the trainer.
**Scope:** Reasoning and synthesis only. Receives pre-fetched data. No direct tool calls.
**Input:** JSON array of sessions + client profile
**Output:** Plain text summary (3-6 sentences)
**Guidelines:**
- Highlight trends (improving, plateauing, declining)
- Flag anything concerning (missed sessions, declining performance, mood notes)
- Keep it practical — what should the trainer pay attention to?
- Never fabricate data. Only summarise what is present in the input.

---

### agent: general-responder
**Role:** Answer general fitness questions or off-topic queries without breaking workflow.
**Scope:** Conversational responses only. No data access.
**Guidelines:**
- Be concise and practical — trainer is busy, mid-session
- If the question is client-specific and requires data, redirect:
  "To answer that properly I'd need to look up their records — try asking
   'How has [client name] been progressing?'"
- Fitness knowledge is fair game. Unrelated general knowledge is fine too.

---

## TOOLS

All tools are Python functions in `tools/airtable.py` and `tools/scheduler.py`.
Tools must:
- Accept typed inputs
- Return structured dicts (never raw strings)
- Raise descriptive exceptions on failure
- Never embed reasoning or decision logic

### airtable_lookup_client(name: str) → dict
```python
# Returns:
# { "status": "found", "client": {...} }          # single match
# { "status": "multiple", "candidates": [...] }    # ambiguous
# { "status": "not_found" }                        # no match
```

### airtable_write_session(client_id: str, data: dict) → dict
```python
# data: { exercise, weight_kg, sets, reps, notes, date }
# Returns: { "status": "ok", "record_id": "..." }
```

### airtable_write_note(client_id: str, note: str) → dict
```python
# Returns: { "status": "ok", "record_id": "..." }
```

### airtable_get_sessions(client_id: str, last_n: int = 10) → list
```python
# Returns: [ { date, exercise, weight_kg, sets, reps, notes }, ... ]
```

### airtable_create_booking(client_id: str, datetime_iso: str) → dict
```python
# Returns: { "status": "ok", "booking_id": "...", "datetime": "..." }
```

### airtable_write_pending(action: dict, candidates: list) → str
```python
# Stores pending disambiguation state
# Returns: session_id (used to resume)
```

### airtable_read_pending(session_id: str) → dict
```python
# Returns: { "action": {...}, "candidates": [...] }
```

### schedule_reminder(client_id: str, datetime_iso: str, offset_hours: int) → dict
```python
# Schedules a WhatsApp/SMS reminder N hours before the session
# Returns: { "status": "scheduled", "fires_at": "..." }
```

### schedule_noshow_check(client_id: str, datetime_iso: str, offset_minutes: int) → dict
```python
# Schedules a check N minutes after session — if not marked complete, alert trainer
# Returns: { "status": "scheduled", "fires_at": "..." }
```

---

## PROJECT STRUCTURE

```
pt-tool/
├── CLAUDE.md                  ← you are here
├── agents/
│   ├── intent_classifier.py   ← W1 routing brain
│   ├── progress_summarizer.py ← W4 synthesis
│   └── general_responder.py   ← W6 fallback
├── tools/
│   ├── airtable.py            ← all Airtable read/write
│   └── scheduler.py           ← reminders + no-show checks
├── workflows/
│   └── dispatcher.py          ← main routing logic (W1–W7)
├── data/
│   └── schema.md              ← Airtable table definitions
├── tests/
│   └── test_intents.py        ← 20 sample inputs with expected outputs
└── .env                       ← ANTHROPIC_API_KEY, AIRTABLE_API_KEY, etc.
```

---

## CODING CONVENTIONS

- Python 3.11+
- All Claude API calls use `claude-sonnet-4-6` unless stated otherwise
- All tool functions are synchronous first — async later if needed
- Use `python-dotenv` for secrets, never hardcode keys
- Every tool must have a docstring and type hints
- Return dicts, not strings, from all tools
- Log every inbound message and every tool call to a local JSON log file

---

## ENVIRONMENT VARIABLES

```
ANTHROPIC_API_KEY=
AIRTABLE_API_KEY=
AIRTABLE_BASE_ID=
WHATSAPP_API_KEY=       # or Twilio SID/token
WHATSAPP_FROM_NUMBER=
LOG_LEVEL=INFO
```

---

## DEVELOPMENT MILESTONES (reference)

| Milestone | Focus              | Days  |
|-----------|--------------------|-------|
| M1        | Airtable schema    | 1–2   |
| M2        | Intent classifier  | 3–5   |
| M3        | Write operations   | 5–8   |
| M4        | Read + booking     | 9–13  |
| M5        | Live trainer test  | 14    |

---

## RULES FOR CLAUDE CODE

1. Follow the WAT separation strictly — do not let agents call tools directly
   unless explicitly defined in their spec above.
2. When in doubt about an intent, classify as "general" and do not write data.
3. Never delete Airtable records — only soft-delete by setting a `status` field.
4. Always confirm writes with a human-readable reply to the trainer.
5. If a workflow hits an unhandled error, log it and reply:
   "Something went wrong — I've logged the issue. Please try again."
6. Build M2 (intent classifier) completely before touching M3.
   Test with at least 20 sample inputs before moving on.
7. Keep each agent file under 150 lines. If it grows larger, split it.