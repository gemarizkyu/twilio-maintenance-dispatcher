# Architecture — Hotline Maintenance Dispatcher

A real-time voice agent that answers a factory maintenance hotline in
Bahasa Indonesia. A technician calls a Twilio number, describes the
broken machine out loud, and hangs up with a ticket number. Built for
the Twilio Voice AI Hackathon, Track 1 (The Voice AI Agent).

## Call flow

```
Technician ──phone call──> Twilio number
                              │  voice webhook
                              ▼
                        POST /twiml ──> <Connect><ConversationRelay>
                              │  WebSocket /ws (JSON messages)
                              ▼
   setup ──> create per-call Gemini chat session
   prompt ──> stream reply tokens back as they are generated
   interrupt ──> remember what was heard, carry it into next prompt
   dtmf / error ──> log, keep the call alive
                              │
                              ▼
              Google Gemini (gemini-3.5-flash-lite, free tier)
              tools: create_maintenance_ticket, escalate_to_human
                              │
                              ▼
              reports/tickets.jsonl  (MT-YYYYMMDD-NNN)
```

## How it maps to the judging criteria

### 1. Technological Implementation
- **Required Twilio product:** Conversation Relay handles STT, TTS,
  turn-taking and barge-in; the app speaks its WebSocket protocol
  directly (`setup` / `prompt` / `interrupt` / `dtmf` / `error` in,
  streamed `text` tokens out).
- **Real-time speech:** Indonesian (`id-ID`) for both STT and TTS,
  Google TTS voices, Deepgram STT by default.
- **Interruptions:** every streamed token is sent with
  `interruptible: true`. When the caller barges in, Conversation
  Relay reports `utteranceUntilInterrupt`; the server stores what was
  actually heard and prepends it to the next model prompt, so the
  agent never repeats the cut-off part.
- **Latency:** Gemini replies are streamed token-by-token
  (`send_message_stream`) and forwarded immediately, so TTS starts on
  the first words. The synchronous SDK runs in a worker thread, so
  one slow call never blocks the event loop or other calls.
  First-token latency is logged per call, with a 15-second timeout.
  A small model (`gemini-3.5-flash-lite`), `max_output_tokens=160`
  and low temperature keep answers short and fast.
- **AI model integration:** Gemini runs the conversation and calls
  local tools; tool arguments are validated before execution.

### 2. Design
- Short spoken Indonesian: max two sentences per reply, one question
  at a time, no markdown or symbols, ticket numbers spelled out
  digit by digit for TTS.
- The agent confirms a spoken summary before creating a ticket.
- **Graceful error handling:** no API key → a polite spoken fallback;
  a model failure → one apology and a repeat request; two failures in
  a row → an escalation ticket is recorded and the caller is handed
  to a human instead of an apology loop. Malformed tool calls return
  a speakable correction, never an exception. Relay `error` messages
  are logged without dropping the call.

### 3. Potential Impact
Factory maintenance reports usually arrive as scattered chat messages
with missing details. A phone hotline works with gloves on, in noise,
without typing: every report leaves the call with machine, location,
symptoms, since-when and urgency captured, numbered, and auditable in
`reports/tickets.jsonl` (also readable via `GET /reports`).

### 4. Innovation
A voice-first, Indonesian-language maintenance dispatcher — not a
generic support bot. The agent is a structured intake interviewer:
it knows the five fields a maintenance team needs, confirms them out
loud, issues a real ticket number from a tool call, and escalates to
a human on request or repeated misunderstanding.

### 5. Presentation
See [DEMO_SCRIPT.md](DEMO_SCRIPT.md): a live end-to-end call starts
in the first 10–15 seconds, followed by the ticket appearing in
`/reports`, then a 30-second architecture walkthrough. Total under
3 minutes.

## Components

| File | Role |
| --- | --- |
| `app/main.py` | FastAPI: `/twiml`, WebSocket `/ws`, `/health`, `/reports`; token streaming, interrupt context, failure escalation |
| `app/prompts.py` | Indonesian system prompt + welcome greeting |
| `app/tools.py` | Gemini tool declarations, argument validation, local implementations |
| `app/dispatcher.py` | Ticket storage, `MT-YYYYMMDD-NNN` numbering |
| `app/config.py` | All configuration from environment variables |
| `tests/test_conversation.py` | End-to-end tests with a fake Gemini (no key, no network) |

## Testing without spending money

```bash
pip install -r requirements-dev.txt
python -m pytest tests/ -v
```

Tests drive the real FastAPI app over a real WebSocket, exactly like
Conversation Relay: full report flow with streamed tokens, ticket
persistence, human escalation, no-key fallback, barge-in context,
repeated-failure escalation, and tool-argument validation.

Local development can also expose the server through a tunnel
(e.g. ngrok) and test with the Twilio Voice JavaScript SDK in the
browser, which costs less than phone minutes.

## Configuration

All settings are environment variables — see `.env.example`.
No secret is hard-coded or committed.
