# Demo video script (< 3 minutes, YouTube)

Rule from the hackathon: a **live end-to-end call in the first
10–15 seconds**. No slides first, no logo intro. Record the phone
call audio plus the screen (server logs / `/reports`).

## Shot list

### 0:00–0:15 — Live call starts immediately
- Screen: phone dialing the Twilio number on speaker.
- Agent answers in Indonesian: *"Selamat datang di hotline
  maintenance. Silakan laporkan mesin atau peralatan yang
  bermasalah."*
- Caller: *"Mesin filler di line dua keluar asap, berhenti mendadak."*

### 0:15–1:15 — The intake interview (still the same live call)
- Agent asks one thing at a time: since when, urgency, reporter name.
- **Barge-in moment (deliberate):** interrupt the agent mid-sentence
  with *"Iya, darurat, line produksi berhenti."* — show it stops
  talking and continues without repeating itself.
- Agent reads back the summary; caller confirms: *"Betul."*
- Agent: *"Laporan tersimpan dengan nomor tiket M T …"* (spelled out).

### 1:15–1:40 — Proof it is real
- Cut to browser: `GET /reports` shows the new ticket with machine,
  location, symptoms, urgency, timestamp.
- Quick flash of server log: first-token latency line, tool call.

### 1:40–2:30 — Architecture in 50 seconds
- Diagram from ARCHITECTURE.md: Twilio Conversation Relay (id-ID
  STT/TTS, turn-taking, barge-in) → FastAPI WebSocket → Gemini
  Flash-Lite with tool calling → ticket store.
- Say the three latency/design choices: token streaming so speech
  starts on the first words, interrupt context so the agent never
  repeats cut-off text, graceful escalation to a human after
  repeated failure.
- Say who it is for: factory technicians reporting breakdowns by
  phone, hands busy, no typing.

### 2:30–2:50 — Close
- *"Call the number and try it"* + number on screen.
- Repo URL on screen. End.

## Recording checklist
- [ ] Server deployed, webhook pointed at `https://<host>/twiml`
- [ ] One rehearsal call first (check id-ID voice + volume)
- [ ] Quiet room, phone on speaker close to the microphone
- [ ] `/reports` tab open and refreshed before recording
- [ ] Total runtime under 3:00, live call audible before 0:15
- [ ] Upload public to YouTube, paste link into Devpost
