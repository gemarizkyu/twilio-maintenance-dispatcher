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

import asyncio
import json
import logging
import os
import time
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

# call_sid -> per-call state: {"chat", "interrupt_note", "failures"}.
# Created lazily per call, dropped when the WebSocket closes.
sessions: dict = {}

# Give up on the model after this many consecutive failures and
# escalate to a human instead of looping apologies at the caller.
MAX_CONSECUTIVE_FAILURES = 2
# A caller on a phone line will not wait longer than this for the
# first spoken token; past it we apologise and offer a human.
FIRST_TOKEN_TIMEOUT_SECONDS = 15.0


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
            # Spoken replies are capped at two short sentences by the
            # system prompt; a small output budget and low temperature
            # keep first-token latency and wording predictable.
            max_output_tokens=160,
            temperature=0.4,
            tools=[types.Tool(function_declarations=declarations)],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(
                disable=True
            ),
        ),
    )


def _chunk_text(chunk) -> str:
    try:
        return chunk.text or ""
    except (ValueError, AttributeError):
        # No text part (e.g. a function-call-only chunk).
        return ""


def _produce_reply(chat, user_text: str, call_sid: str, emit) -> str:
    """Stream one Gemini reply, calling ``emit(token)`` per text chunk.

    Runs in a worker thread: the google-genai chat API is synchronous,
    and blocking the event loop would stall every other call on this
    server. Tool calls are executed locally in a loop (max 5 rounds)
    and their results fed back until the model answers with plain
    text. Returns the full reply text (for logging).
    """
    from google.genai import types

    message = user_text
    spoken = []
    for _ in range(5):
        calls = []
        if hasattr(chat, "send_message_stream"):
            stream = chat.send_message_stream(message)
        else:  # pragma: no cover - very old SDKs / simple fakes
            stream = [chat.send_message(message)]
        for chunk in stream:
            calls.extend(getattr(chunk, "function_calls", None) or [])
            token = _chunk_text(chunk)
            if token:
                spoken.append(token)
                emit(token)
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
        message = parts
    return "".join(spoken).strip()


async def _stream_reply(chat, user_text: str, call_sid: str, send_token):
    """Stream a reply to Conversation Relay token by token.

    ``send_token(text)`` is awaited for every chunk so TTS can start
    on the first words instead of waiting for the full answer — the
    single biggest latency win on a phone call. Raises on model
    failure or first-token timeout; the caller handles the apology.
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    def emit(token: str) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, token)

    started = time.monotonic()

    def run_producer() -> str:
        try:
            return _produce_reply(chat, user_text, call_sid, emit)
        finally:
            # Sentinel: wakes the consumer even on empty replies and
            # producer errors, so it can never wait forever.
            loop.call_soon_threadsafe(queue.put_nowait, None)

    producer = asyncio.ensure_future(asyncio.to_thread(run_producer))
    first = True
    try:
        while True:
            timeout = FIRST_TOKEN_TIMEOUT_SECONDS if first else None
            try:
                token = await asyncio.wait_for(queue.get(), timeout)
            except asyncio.TimeoutError:
                producer.cancel()
                raise TimeoutError("Gemini first token timed out")
            if token is None:
                break
            if first:
                log.info(
                    "First token for %s after %.0f ms",
                    call_sid,
                    (time.monotonic() - started) * 1000,
                )
                first = False
            await send_token(token)
        return producer.result()  # re-raises producer errors
    finally:
        if not producer.done():
            producer.cancel()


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
                chat = None
                client = _gemini_client()
                if client is not None:
                    try:
                        chat = build_chat_session(client, call_sid)
                    except Exception:
                        log.exception("Failed to create chat session")
                sessions[call_sid] = {
                    "chat": chat,
                    "interrupt_note": "",
                    "failures": 0,
                }

            elif msg_type == "prompt":
                if not call_sid:
                    log.warning("Prompt received before setup; ignored.")
                    continue
                user_text = (message.get("voicePrompt") or "").strip()
                if not user_text:
                    continue
                log.info("Caller (%s): %s", call_sid, user_text)
                state = sessions.setdefault(
                    call_sid,
                    {"chat": None, "interrupt_note": "", "failures": 0},
                )

                async def send_token(token: str) -> None:
                    await websocket.send_text(
                        json.dumps(
                            {
                                "type": "text",
                                "token": token,
                                "last": False,
                                "interruptible": True,
                            }
                        )
                    )

                async def finish(reply: str) -> None:
                    await websocket.send_text(
                        json.dumps(
                            {"type": "text", "token": reply, "last": True}
                        )
                    )
                    log.info("Agent (%s): %s", call_sid, reply)

                chat = state["chat"]
                if chat is None:
                    await finish(FALLBACK_NO_KEY)
                    continue
                # If the caller barged in on our last reply, tell the
                # model what was actually heard so it does not repeat
                # the part that was cut off.
                prompt_text = user_text
                if state["interrupt_note"]:
                    prompt_text = (
                        "[Catatan sistem: penelpon memotong jawaban "
                        "sebelumnya. Yang sempat terdengar hanya: "
                        f'"{state["interrupt_note"]}". Jangan ulangi '
                        "bagian itu, lanjutkan dari maksud penelpon.]\n"
                        + user_text
                    )
                    state["interrupt_note"] = ""
                try:
                    reply = await _stream_reply(
                        chat, prompt_text, call_sid, send_token
                    )
                    state["failures"] = 0
                except Exception:
                    log.exception("Gemini call failed")
                    state["failures"] += 1
                    if state["failures"] >= MAX_CONSECUTIVE_FAILURES:
                        # Stop apologising in a loop: record an
                        # escalation ticket and hand over to a human.
                        reply = tools.escalate_to_human(
                            "sistem AI gagal menjawab dua kali berturut-turut",
                            call_sid=call_sid,
                        )
                    else:
                        reply = (
                            "Maaf, saya tidak menangkap laporan Anda. "
                            "Boleh diulangi sekali lagi?"
                        )
                    await finish(reply)
                    continue
                if not reply:
                    reply = "Baik, silakan lanjutkan."
                    await finish(reply)
                else:
                    # Tokens already streamed; close the talk cycle.
                    await websocket.send_text(
                        json.dumps(
                            {"type": "text", "token": "", "last": True}
                        )
                    )
                    log.info("Agent (%s): %s", call_sid, reply)

            elif msg_type == "interrupt":
                # Barge-in: Conversation Relay already stopped TTS.
                # Remember how much of our reply was heard so the
                # next prompt can carry that context to the model.
                heard = (message.get("utteranceUntilInterrupt") or "").strip()
                log.info(
                    "Caller interrupted agent speech (%s): %r",
                    call_sid,
                    heard,
                )
                state = sessions.get(call_sid)
                if state is not None and heard:
                    state["interrupt_note"] = heard

            elif msg_type == "error":
                # Conversation Relay rejected something we sent or hit
                # a provider problem; log it, keep the call alive.
                log.warning(
                    "Conversation Relay error (%s): %s",
                    call_sid,
                    message.get("description") or message,
                )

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
