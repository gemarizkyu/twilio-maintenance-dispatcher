# Hotline Maintenance Dispatcher — Twilio Voice AI Agent

[![Twilio Voice AI Hackathon](https://img.shields.io/badge/hackathon-Twilio%20Voice%20AI-blue)](https://twilio.devpost.com/)
[![Track 1](https://img.shields.io/badge/track-1%20Voice%20AI%20Agent-green)](https://twilio.devpost.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Agen suara berbahasa Indonesia untuk hotline laporan kerusakan mesin,
dibangun untuk **Twilio Voice AI Hackathon — Track 1 (The Voice AI Agent)**.

Penelpon menelepon nomor Twilio, lalu agen suara (Twilio Conversation
Relay + Google Gemini) menggali laporan — nama mesin, lokasi, gejala,
sejak kapan, dan tingkat urgensi — membacakan ringkasan untuk
konfirmasi, lalu menyimpan laporan sebagai tiket bernomor
(`MT-YYYYMMDD-NNN`) dan meneruskannya ke tim maintenance. Kalau
penelpon minta bicara dengan manusia, laporan dieskalasi.

## Arsitektur

```
Penelpon ──telepon──> Nomor Twilio ──webhook──> POST /twiml
                                                    │ TwiML
                                                    ▼
                                        <ConversationRelay> (id-ID)
                                                    │ WebSocket /ws
                                                    ▼
                              FastAPI server ──teks──> Google Gemini
                                   │  (gemini-3.5-flash-lite)
                                   │  tools: create_maintenance_ticket,
                                   │         escalate_to_human
                                   ▼
                              reports/tickets.jsonl
```

- **Twilio Conversation Relay** menangani speech-to-text, text-to-speech,
  interupsi, dan turn-taking (biaya $0,07/menit). Token jawaban
  di-streaming begitu dihasilkan model, jadi suara mulai sebelum
  jawaban selesai — latensi terasa jauh lebih kecil. Kalau penelpon
  memotong (barge-in), bagian yang sempat terdengar diteruskan ke
  model supaya agen tidak mengulang bagian yang terpotong.
- **Google Gemini** (`gemini-3.5-flash-lite`, free tier via AI Studio)
  menjalankan percakapan dan memanggil tool lokal. Argumen tool
  divalidasi dulu; kegagalan model dua kali berturut-turut otomatis
  dieskalasi ke petugas manusia, bukan loop permintaan maaf.

Penjelasan lengkap selaras lima kriteria juri (implementasi teknis,
desain, dampak, inovasi, presentasi): [ARCHITECTURE.md](ARCHITECTURE.md).
Skrip video demo <3 menit dengan live call di 10–15 detik pertama:
[DEMO_SCRIPT.md](DEMO_SCRIPT.md).
- **Bahasa Indonesia (id-ID)** dipakai untuk STT dan TTS — didukung
  resmi oleh Conversation Relay. TTS default: Google (menyediakan suara
  id-ID); STT default: Deepgram (mendukung Bahasa Indonesia).
- Tiket disimpan lokal sebagai JSON Lines, sekaligus menjadi log audit
  laporan yang diteruskan ke maintenance.

## Struktur proyek

```
app/
  main.py        FastAPI: /twiml, /ws, /health, /reports
  config.py      Semua konfigurasi dari environment variable
  prompts.py     System prompt + sapaan (Bahasa Indonesia)
  tools.py       Tool Gemini: buat tiket + eskalasi ke manusia
  dispatcher.py  Penyimpanan tiket (MT-YYYYMMDD-NNN)
tests/
  test_conversation.py   Test end-to-end dengan mock Gemini
Dockerfile       Image deploy
fly.toml         Konfigurasi Fly.io (256 MB, region Singapore)
DEPLOY.md        Langkah deploy + daftar yang masih butuh Gema
ARCHITECTURE.md  Arsitektur + pemetaan 5 kriteria juri
DEMO_SCRIPT.md   Skrip video demo <3 menit
```

## Menjalankan lokal

```bash
cp .env.example .env
# Isi GEMINI_API_KEY dari https://aistudio.google.com/app/apikey (gratis)
pip install -r requirements.txt
python -m app.main
# Health check:  curl http://localhost:8080/health
# TwiML:         curl -X POST http://localhost:8080/twiml
```

Untuk menerima telepon sungguhan, server harus punya URL publik
(`wss://`), lalu webhook suara nomor Twilio diarahkan ke
`https://<host-publik>/twiml`. Lihat [DEPLOY.md](DEPLOY.md).

## Test

```bash
pip install -r requirements-dev.txt
python -m pytest tests/ -v
```

Test memakai mock Gemini — tanpa API key asli dan tanpa panggilan
berbayar — dan menguji alur lengkap: sapaan, penggalian laporan,
pembuatan tiket, eskalasi ke manusia, dan fallback saat API key kosong.

## Lisensi

MIT — lihat [LICENSE](LICENSE).
