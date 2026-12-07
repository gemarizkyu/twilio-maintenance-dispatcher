"""Tools Gemini can call during a maintenance call.

The functions here are plain Python; their declarations (name,
description, parameters) are what gets sent to Gemini so the model
can decide when to call them. Each function returns a short,
voice-friendly sentence — the model reads the result back to the
caller, so the text must be speakable as-is.
"""

from app import dispatcher

# --- Gemini function declarations (JSON schema style) ---

CREATE_TICKET_DECLARATION = {
    "name": "create_maintenance_ticket",
    "description": (
        "Simpan laporan kerusakan mesin sebagai tiket dan kembalikan "
        "nomor tiketnya. Panggil hanya setelah penelpon mengonfirmasi "
        "ringkasan laporan."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "machine": {
                "type": "string",
                "description": "Nama mesin atau peralatan yang bermasalah.",
            },
            "location": {
                "type": "string",
                "description": "Lokasi mesin, misalnya line atau area.",
            },
            "symptoms": {
                "type": "string",
                "description": "Gejala kerusakan yang dilaporkan.",
            },
            "since_when": {
                "type": "string",
                "description": "Sejak kapan masalah terjadi.",
            },
            "urgency": {
                "type": "string",
                "description": "Tingkat urgensi: darurat, bisa tunggu, atau terjadwal.",
            },
            "reporter_name": {
                "type": "string",
                "description": "Nama pelapor, kalau diketahui.",
            },
        },
        "required": ["machine", "location", "symptoms", "since_when", "urgency"],
    },
}

ESCALATE_DECLARATION = {
    "name": "escalate_to_human",
    "description": (
        "Teruskan panggilan ke petugas manusia. Panggil kalau penelpon "
        "meminta bicara dengan manusia, atau kalau jawabannya tidak bisa "
        "dipahami setelah ditanya ulang dua kali."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "reason": {
                "type": "string",
                "description": "Alasan eskalasi secara singkat.",
            },
        },
        "required": ["reason"],
    },
}

TOOL_DECLARATIONS = [CREATE_TICKET_DECLARATION, ESCALATE_DECLARATION]


# --- Local implementations ---

def create_maintenance_ticket(
    machine: str,
    location: str,
    symptoms: str,
    since_when: str,
    urgency: str,
    reporter_name: str = "",
    call_sid: str = "",
) -> str:
    """Save the report and return a speakable confirmation."""
    record = dispatcher.create_ticket(
        machine=machine,
        location=location,
        symptoms=symptoms,
        since_when=since_when,
        urgency=urgency,
        reporter_name=reporter_name,
        call_sid=call_sid,
    )
    # Spell the ticket number digit by digit so TTS reads it clearly.
    spoken = " ".join(record["ticket_number"].replace("MT-", "M T "))
    return (
        f"Laporan tersimpan dengan nomor tiket {spoken}. "
        "Laporan sudah diteruskan ke tim maintenance."
    )


def escalate_to_human(reason: str, call_sid: str = "") -> str:
    """Record the escalation request and return a speakable reply."""
    dispatcher.create_ticket(
        machine="(eskalasi ke petugas manusia)",
        location="",
        symptoms=reason,
        since_when="",
        urgency="darurat",
        reporter_name="",
        call_sid=call_sid,
    )
    return (
        "Baik, saya teruskan ke petugas manusia. "
        "Mohon tunggu sebentar, laporan Anda sudah saya catat."
    )


def execute_tool(name: str, args: dict, call_sid: str = "") -> str:
    """Dispatch a Gemini function call to its local implementation."""
    args = dict(args or {})
    if name == "create_maintenance_ticket":
        return create_maintenance_ticket(call_sid=call_sid, **args)
    if name == "escalate_to_human":
        return escalate_to_human(call_sid=call_sid, **args)
    return f"Tool {name} tidak dikenal."
