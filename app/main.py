"""Hotline dispatcher laporan kerusakan mesin.

A Twilio Conversation Relay voice agent (Bahasa Indonesia) backed by
Google Gemini. Flow per call:

1. Twilio POSTs to /twiml -> we answer with TwiML that connects the
   call to Conversation Relay over WebSocket (/ws).
2. Conversation Relay transcribes the caller (id-ID) and sends JSON
   messages: ``setup``, ``prompt`` (transcribed speech), ``interrupt``.
3. Each prompt goes to a Gemini chat session for this call. The model
   gathers machine, location, symptoms, timing and urgency, confirms
   the summary, then calls ``create_maintenance_ticket``; the ticket
   is stored locally (see app/dispatcher.py) and its number is read
   back to the caller.
4. If the caller asks for a human, the model calls
   ``escalate_to_human`` instead.

Run locally: ``python -m app.main`` (reads .env, default port 8080).
"""

import json
import logging
import os
from xml.sax.saxutils import escape as xml_escape

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response

from app import config, dispatcher, prompts, tools

load_dotenv()
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("dispatcher")

app = FastAPI(title="Twilio Maintenance Dispatcher")

# call_sid -> Gemini chat session (created lazily per call).
sessions: dict = {}


# ---------------------------------------------------------------------------
# Gemini wiring (lazy import so the server can start and serve /health
# and /twiml even before the google-genai package or API key exists).
# ---------------------------------------------------------------------------

def _gemini_client():
    """Build a Gemini client, or return None if not configured."""
    if not config.GEMINI_API_KEY:
        log.warning("GEMINI_API_KEY is not set; calls will get a fallback message.")
        return None
    try:
        from google import genai
    except ImportError:
        log.warning("google-genai package is not installed.")
        return None
    return genai.Client(api_key=config.GEMINI_API_KEY)


def build_chat_session(client, call_sid: str):
    """Create a Gemini chat session for one call.

    Kept as a module-level function so tests can monkeypatch it with a
    fake client and drive a full conversation without a real API key.
    """
    from google.genai import types

    declarations = [
        types.FunctionDeclaration(
            name=d["name"],
            description=d["description"],
            parameters=d["parameters"],
        )
        for d in tools.TOOL_DECLARATIONS
    ]
    return client.chats.create(
        model=config.GEMINI_MODEL,
        config=types.GenerateContentConfig(
            system_instruction=prompts.SYSTEM_PROMPT,
            tools=[types.Tool(function_declarations=declarations)],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(
                disable=True
            ),
        ),
    )


def _chat_reply(chat, user_text: str, call_sid: str) -> str:
    """Send one caller utterance to Gemini and return speakable text.

    Tool calls are executed locally in a loop (max 5 rounds) and their
    results are fed back to the model until it answers with plain text.
    """
    from google.genai import types

    response = chat.send_message(user_text)
    for _ in range(5):
        calls = list(getattr(response, "function_calls", None) or [])
        if not calls:
            break
        parts = []
        for call in calls:
            result = tools.execute_tool(
                call.name, dict(call.args or {}), call_sid
            )
            log.info("Tool %s -> %s", call.name, result)
            parts.append(
                types.Part.from_function_response(
                    name=call.name, response={"result": result}
                )
            )
        response = chat.send_message(parts)
    try:
        return (response.text or "").strip()
    except ValueError:
        # No text part (e.g. function-call-only response).
        return ""


# ---------------------------------------------------------------------------
# HTTP endpoints
# ---------------------------------------------------------------------------

def _ws_url(request: Request) -> str:
    host = config.PUBLIC_HOST or request.headers.get("host", "")
    return f"wss://{host}/ws"


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "model": config.GEMINI_MODEL,
        "language": config.LANGUAGE,
        "gemini_configured": bool(config.GEMINI_API_KEY),
    }


@app.get("/")
async def index():
    return JSONResponse(
        {
            "service": "twilio-maintenance-dispatcher",
            "description": "Hotline maintenance berbahasa Indonesia via "
            "Twilio Conversation Relay + Google Gemini.",
            "endpoints": ["/health", "/twiml", "/ws", "/reports"],
        }
    )


@app.get("/reports")
async def reports(limit: int = 50):
    return {"tickets": dispatcher.list_tickets(limit=limit)}


@app.post("/twiml")
@app.get("/twiml")
async def twiml_endpoint(request: Request):
    """Return TwiML connecting the call to Conversation Relay."""
    ws_url = _ws_url(request)
    attrs = (
        f'url="{xml_escape(ws_url)}" '
        f'welcomeGreeting="{xml_escape(prompts.WELCOME_GREETING)}" '
        f'language="{xml_escape(config.LANGUAGE)}" '
        f'ttsProvider="{xml_escape(config.TTS_PROVIDER)}"'
    )
    if config.TTS_VOICE:
        attrs += f' voice="{xml_escape(config.TTS_VOICE)}"'
    if config.TRANSCRIPTION_PROVIDER:
        attrs += (
            ' transcriptionProvider="'
            f'{xml_escape(config.TRANSCRIPTION_PROVIDER)}"'
        )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        "<Connect>\n"
        f"<ConversationRelay {attrs} />\n"
        "</Connect>\n"
        "</Response>"
    )
    return Response(content=xml, media_type="text/xml")


# ---------------------------------------------------------------------------
# Conversation Relay WebSocket
# ---------------------------------------------------------------------------

FALLBACK_NO_KEY = (
    "Maaf, hotline maintenance sedang dalam perawatan. "
    "Silakan hubungi tim maintenance secara langsung. Terima kasih."
)


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    call_sid = None
    try:
        while True:
            data = await websocket.receive_text()
            try:
                message = json.loads(data)
            except json.JSONDecodeError:
                log.warning("Non-JSON WebSocket message ignored.")
                continue
            msg_type = message.get("type")

            if msg_type == "setup":
                call_sid = message.get("callSid")
                log.info("Setup for call: %s", call_sid)
                client = _gemini_client()
                if client is None:
                    sessions[call_sid] = None
                else:
                    try:
                        sessions[call_sid] = build_chat_session(client, call_sid)
                    except Exception:
                        log.exception("Failed to create chat session")
                        sessions[call_sid] = None

            elif msg_type == "prompt":
                if not call_sid:
                    log.warning("Prompt received before setup; ignored.")
                    continue
                user_text = (message.get("voicePrompt") or "").strip()
                if not user_text:
                    continue
                log.info("Caller (%s): %s", call_sid, user_text)
                chat = sessions.get(call_sid)
                if chat is None:
                    reply = FALLBACK_NO_KEY
                else:
                    try:
                        reply = _chat_reply(chat, user_text, call_sid)
                    except Exception:
                        log.exception("Gemini call failed")
                        reply = (
                            "Maaf, saya tidak menangkap laporan Anda. "
                            "Boleh diulangi sekali lagi?"
                        )
                if not reply:
                    reply = "Baik, silakan lanjutkan."
                await websocket.send_text(
                    json.dumps({"type": "text", "token": reply, "last": True})
                )
                log.info("Agent (%s): %s", call_sid, reply)

            elif msg_type == "interrupt":
                log.info("Caller interrupted agent speech (%s).", call_sid)

            elif msg_type == "dtmf":
                log.info("DTMF %s (%s).", message.get("dtmf"), call_sid)

            else:
                log.info("Unknown message type ignored: %s", msg_type)
    except WebSocketDisconnect:
        log.info("WebSocket closed for call %s", call_sid)
        if call_sid and call_sid in sessions:
            sessions.pop(call_sid)


if __name__ == "__main__":
    log.info("Starting server on %s:%d", config.HOST, config.PORT)
    uvicorn.run(app, host=config.HOST, port=config.PORT)
