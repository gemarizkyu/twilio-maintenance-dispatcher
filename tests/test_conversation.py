"""End-to-end conversation tests with a fake Gemini client.

No real API key and no network calls are used: ``build_chat_session``
is monkeypatched to return a scripted fake chat, and the test drives
the real FastAPI app over a real WebSocket connection, exactly like
Twilio Conversation Relay would.
"""

import json
import os

import pytest
from fastapi.testclient import TestClient

from app import config, main


# ---------------------------------------------------------------------------
# Fake Gemini objects
# ---------------------------------------------------------------------------

class FakeFunctionCall:
    def __init__(self, name, args):
        self.name = name
        self.args = args


class FakeResponse:
    def __init__(self, text="", function_calls=None):
        self.text = text
        self.function_calls = function_calls or []


class FakeChat:
    """Scripted chat: string prompts pop scripted replies; a list of
    tool-result parts returns the closing confirmation."""

    def __init__(self, script, final_text=None):
        self._script = list(script)
        self._final_text = final_text or (
            "Baik, laporan sudah saya simpan. Nomor tiketnya "
            "M T 20261207 001. Laporan sudah diteruskan ke tim "
            "maintenance."
        )

    def send_message(self, message):
        if isinstance(message, list):
            # Tool results fed back -> final spoken confirmation.
            return FakeResponse(text=self._final_text)
        return self._script.pop(0)


class FakeClient:
    def __init__(self, script):
        self._script = script

    class _Chats:
        def __init__(self, script):
            self._script = script

        def create(self, model, config):
            return FakeChat(self._script)

    @property
    def chats(self):
        return FakeClient._Chats(self._script)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def client(monkeypatch, tmp_path):
    """TestClient with tickets stored in a temp dir and a fake key."""
    monkeypatch.setattr(config, "REPORTS_DIR", str(tmp_path / "reports"))
    monkeypatch.setattr(config, "GEMINI_API_KEY", "fake-key-for-tests")
    monkeypatch.setattr(config, "PUBLIC_HOST", "test.example.com")
    return TestClient(main.app)


def _talk(ws, text):
    ws.send_text(json.dumps({"type": "prompt", "voicePrompt": text}))
    return json.loads(ws.receive_text())


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_health_and_twiml(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    assert resp.json()["language"] == "id-ID"
    assert resp.json()["gemini_configured"] is True

    resp = client.post("/twiml")
    assert resp.status_code == 200
    assert "text/xml" in resp.headers["content-type"]
    body = resp.text
    assert "<ConversationRelay" in body
    assert 'language="id-ID"' in body
    assert 'ttsProvider="Google"' in body
    assert "wss://test.example.com/ws" in body
    assert "Selamat datang di hotline maintenance" in body


def test_full_report_flow_creates_ticket(client, monkeypatch):
    script = [
        FakeResponse(
            text="Baik, mesin filler di line 2. Gejalanya apa, dan sejak kapan?"
        ),
        FakeResponse(
            function_calls=[
                FakeFunctionCall(
                    "create_maintenance_ticket",
                    {
                        "machine": "filler",
                        "location": "line 2",
                        "symptoms": "keluar asap dan berhenti mendadak",
                        "since_when": "tadi pagi",
                        "urgency": "darurat",
                        "reporter_name": "Gema",
                    },
                )
            ]
        ),
    ]
    monkeypatch.setattr(
        main, "build_chat_session", lambda client_, sid: FakeChat(script)
    )

    with client.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({"type": "setup", "callSid": "CA123"}))

        reply = _talk(ws, "Mesin filler di line 2 rusak")
        assert reply["type"] == "text"
        assert "Gejala" in reply["token"]

        reply = _talk(
            ws,
            "Keluar asap dan berhenti mendadak, sejak tadi pagi, "
            "darurat. Sudah saya konfirmasi laporannya.",
        )
        assert reply["type"] == "text"
        assert "tiket" in reply["token"].lower()

    # Ticket persisted to disk with the right fields.
    tickets_path = os.path.join(config.REPORTS_DIR, "tickets.jsonl")
    assert os.path.exists(tickets_path)
    with open(tickets_path, encoding="utf-8") as f:
        records = [json.loads(line) for line in f if line.strip()]
    assert len(records) == 1
    ticket = records[0]
    assert ticket["ticket_number"].startswith("MT-")
    assert ticket["machine"] == "filler"
    assert ticket["location"] == "line 2"
    assert ticket["urgency"] == "darurat"
    assert ticket["status"] == "open"

    # And visible through the /reports endpoint.
    resp = client.get("/reports")
    assert resp.json()["tickets"][0]["ticket_number"] == ticket["ticket_number"]


def test_escalation_to_human(client, monkeypatch):
    script = [
        FakeResponse(
            function_calls=[
                FakeFunctionCall(
                    "escalate_to_human",
                    {"reason": "penelpon minta bicara dengan manusia"},
                )
            ]
        ),
    ]
    monkeypatch.setattr(
        main,
        "build_chat_session",
        lambda client_, sid: FakeChat(
            script,
            final_text="Baik, saya teruskan ke petugas manusia. "
            "Mohon tunggu sebentar, laporan Anda sudah saya catat.",
        ),
    )

    with client.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({"type": "setup", "callSid": "CA456"}))
        reply = _talk(ws, "Saya mau bicara dengan manusia")
        assert "petugas manusia" in reply["token"]

    tickets_path = os.path.join(config.REPORTS_DIR, "tickets.jsonl")
    with open(tickets_path, encoding="utf-8") as f:
        records = [json.loads(line) for line in f if line.strip()]
    assert len(records) == 1
    assert "eskalasi" in records[0]["machine"]


def test_no_api_key_gets_spoken_fallback(client, monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    with client.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({"type": "setup", "callSid": "CA789"}))
        reply = _talk(ws, "Halo, mesin rusak")
        assert "perawatan" in reply["token"]
