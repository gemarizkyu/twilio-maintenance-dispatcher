# Deploy — Hotline Maintenance Dispatcher

Panduan deploy server ke Fly.io dan menghubungkannya ke nomor Twilio.
Tidak ada langkah di sini yang mengeluarkan uang sebelum langkah 5.

## 1. Prasyarat (butuh Gema)

| Yang dibutuhkan | Cara dapat | Status |
|---|---|---|
| API key Gemini (gratis, tanpa kartu) | Buat di [Google AI Studio](https://aistudio.google.com/app/apikey) | ⏳ BUTUH GEMA |
| Kode promo Twilio $25 | Formulir sudah dikirim 7 Des 2026; kode datang via email `credits@devpost.com` (~3 hari kerja) | ⏳ MENUNGGU EMAIL |
| Akun Twilio upgrade + nomor US | Setelah kode promo diterima: redeem di Console (Billing → Add more funds → Redeem promo code), lalu upgrade dan beli nomor US ($1,15/bulan) | ⏳ BUTUH GEMA |
| Akun Fly.io | Daftar di [fly.io](https://fly.io) (gratis daftar; kartu diperlukan untuk mesin berbayar) | ⏳ BUTUH GEMA |

> Akun Twilio saat ini masih **trial**: Conversation Relay belum
> tersedia dan nomor belum bisa dibeli. Jangan lakukan langkah
> 4–5 sebelum akun di-upgrade.

## 2. Deploy ke Fly.io

```bash
# Instal CLI Fly.io (sekali saja)
curl -L https://fly.io/install.sh | sh

# Login
fly auth login

# Masuk ke folder repo, lalu buat aplikasinya
# (jawab "No" saat ditanya deploy sekarang; nama app harus unik —
# kalau "twilio-maintenance-dispatcher" sudah dipakai, ganti di fly.toml)
fly launch --no-deploy

# Isi secret (JANGAN tulis secret di file atau di chat)
fly secrets set GEMINI_API_KEY=<key-dari-AI-Studio>
fly secrets set PUBLIC_HOST=<nama-app>.fly.dev

# Deploy
fly deploy

# Cek kesehatan
curl https://<nama-app>.fly.dev/health
# Harus menjawab: {"status":"ok","model":"gemini-3.5-flash-lite",
#                   "language":"id-ID","gemini_configured":true}
```

Biaya: mesin terkecil 256 MB sekitar **$2,19/bulan**. Server harus
selalu hidup (`min_machines_running = 1`) karena juri menelepon selama
penjurian 4–16 Februari 2027 — jangan pakai paket gratis yang tidur
saat tidak ada traffic.

## 3. Arahkan nomor Twilio ke server

1. Buka [Twilio Console](https://console.twilio.com) → Phone Numbers →
   pilih nomor US yang sudah dibeli.
2. Di bagian **Voice Configuration**, "A CALL COMES IN" → **Webhook**,
   isi `https://<nama-app>.fly.dev/twiml`, method **HTTP POST**.
3. Simpan, lalu telepon nomor itu dan laporkan kerusakan mesin.
4. Cek tiket yang tercatat: `https://<nama-app>.fly.dev/reports`
   atau file `reports/tickets.jsonl` di server.

## 4. Uji sebelum submit

- Telepon nomornya, laporkan mesin rusak, pastikan agen bertanya
  balik, membacakan ringkasan, dan memberikan nomor tiket.
- Telepon lagi dan minta bicara dengan manusia — pastikan eskalasi
  tercatat.
- Diamkan server 1 jam, lalu telepon lagi (memastikan server tidak
  tidur).

## 5. Yang masih butuh Gema (checklist)

- [ ] API key Gemini dari AI Studio (gratis, tanpa kartu)
- [ ] Kode promo $25 dari email Devpost Credits → redeem di Console
- [ ] Upgrade akun Twilio (top-up minimal $20, sebagian tertutup
      kode promo) — **perlu kartu yang bisa transaksi internasional**
- [ ] Beli nomor telepon US di Console ($1,15/bulan)
- [ ] Akun Fly.io + deploy (langkah 2) + arahkan webhook (langkah 3)
- [ ] Rekam video demo YouTube < 3 menit (live call dalam 10–15 detik
      pertama) dan submit ke Devpost sebelum **26 Jan 2027 08:00 WIB**

## 6. Biaya berjalan (perkiraan)

| Item | Biaya |
|---|---|
| Nomor Twilio US | $1,15/bulan |
| Panggilan masuk + Conversation Relay | ~$0,0785/menit |
| Gemini (free tier AI Studio) | $0 |
| Fly.io 256 MB | ~$2,19/bulan |

Total uang keluar riil sekitar **$22–25**, sebagian besar masih berupa
saldo Twilio yang bisa dipakai untuk menit demo dan penjurian.
