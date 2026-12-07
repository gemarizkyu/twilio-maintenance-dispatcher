"""Configuration for the maintenance dispatcher voice agent.

All settings come from environment variables so the same code runs
locally, on Fly.io, or anywhere else without code changes.
No secrets are ever hard-coded here.
"""

import os


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


# --- LLM (Google Gemini) ---
GEMINI_API_KEY = _env("GEMINI_API_KEY")
GEMINI_MODEL = _env("GEMINI_MODEL", "gemini-3.5-flash-lite")

# --- Server ---
PORT = int(_env("PORT", "8080"))
HOST = _env("HOST", "0.0.0.0")
# Public hostname of this server (e.g. twilio-maintenance-dispatcher.fly.dev).
# If empty, it is derived from the Host header of the incoming /twiml request.
PUBLIC_HOST = _env("PUBLIC_HOST")

# --- Twilio Conversation Relay (voice) ---
# Indonesian is supported by Conversation Relay (id-ID) for both
# speech-to-text and text-to-speech. Defaults below use Google TTS
# (which ships id-ID voices) and Twilio's default STT provider
# (Deepgram, which supports Indonesian).
LANGUAGE = _env("LANGUAGE", "id-ID")
TTS_PROVIDER = _env("TTS_PROVIDER", "Google")
# Leave empty to let Twilio pick its default voice for the language.
TTS_VOICE = _env("TTS_VOICE")
# Leave empty to use Twilio's default transcription provider.
TRANSCRIPTION_PROVIDER = _env("TRANSCRIPTION_PROVIDER")

# --- Ticket storage ---
# Tickets are appended as JSON Lines to REPORTS_DIR/tickets.jsonl.
REPORTS_DIR = _env("REPORTS_DIR", "reports")

# --- Twilio credentials (optional, reserved for webhook signature
# validation in a future hardening step; not required to run) ---
TWILIO_ACCOUNT_SID = _env("TWILIO_ACCOUNT_SID")
TWILIO_AUTH_TOKEN = _env("TWILIO_AUTH_TOKEN")
