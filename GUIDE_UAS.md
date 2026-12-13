# Panduan Menjalankan dan Demo Exim RAG untuk UAS

Exim RAG membantu pengguna mencari informasi ekspor-impor dari dokumen sumber. Untuk UAS, aplikasi ini dikembangkan pada dua bagian: keamanan web, lewat header HTTP dan pembatasan permintaan, serta cara AI menyampaikan jawaban agar pengguna awam lebih mudah memahami istilah dan menemukan langkah berikutnya.

Pakai mode ringan di bagian 1–3 untuk membuka antarmuka dan mendemonstrasikan keamanan. Demo tanya jawab langsung memerlukan indeks dokumen, komponen pencarian, dan backend AI yang siap. Gambar perbandingan dapat digunakan untuk menunjukkan hasil pengembangan respons yang sudah didokumentasikan.

---

## 1. Prasyarat
* **Python 3.10+** (disarankan Python 3.12)
* **Git**
* **PowerShell** (Windows)

---

## 2. Setup Awal (Untuk Teman / Laptop Baru)

> **Penting:** Jangan jalankan `.\setup.ps1` jika ingin laptop tetap ringan, karena `setup.ps1` akan mengunduh PyTorch CUDA dan library AI berukuran besar.

1. **Clone repositori GitHub:**
   ```powershell
   git clone https://github.com/Dierlyawan-Wiguna/Exim.git
   cd Exim
   ```

2. **Buat virtual environment (`.venv`) dan pasang paket web + pengujian saja:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install fastapi "uvicorn[standard]" numpy requests python-dotenv beautifulsoup4 pytest httpx
   ```

*(Jika di laptop Anda `.venv` sudah pernah dibuat, langkah ini bisa langsung dilewati.)*

---

## 3. Menjalankan Aplikasi Web

### Cara Cepat (Sekali Jalan)
Jalankan perintah berikut di folder proyek (`exim-main` atau `Exim`):

```powershell
$env:PRELOAD_MODELS="0"; $env:AUTO_INGEST_SECONDS="0"; .\run.ps1
```

* Buka browser ke: **`http://127.0.0.1:8029`**
* Akun masuk tamu (*Guest*):
  * **Username:** `guest`
  * **Password:** `i am guest`
* Untuk menghentikan server, tekan **`Ctrl + C`** di terminal.

### Cara Permanen (Opsional, Pakai `.env`)
Jika tidak ingin mengetik `$env:PRELOAD_MODELS="0"` setiap kali menyalakan server:
1. Salin `.env.example` menjadi `.env`:
   ```powershell
   Copy-Item .env.example .env
   ```
2. Buka `.env`, lalu ubah dua baris berikut menjadi `0`:
   ```env
   PRELOAD_MODELS=0
   AUTO_INGEST_SECONDS=0
   ```
3. Setelah itu cukup jalankan:
   ```powershell
   .\run.ps1
   ```

---

## 4. Menjalankan Pengujian Otomatis (`pytest`)

1. **Jalankan khusus test keamanan (Security Headers & Rate Limiting — ±12 detik):**
   ```powershell
   .\.venv\Scripts\python.exe -m pytest tests/test_web_security.py -v
   ```

2. **Jalankan seluruh test modul web & inti (tanpa test ekstraktor/PyTorch):**
   ```powershell
   .\.venv\Scripts\python.exe -m pytest tests/test_authentication.py tests/test_answer_endpoints.py tests/test_answer_streams.py tests/test_config.py tests/test_safety.py tests/test_conversations.py tests/test_storage.py tests/test_retrieval.py tests/test_web_security.py -q
   ```

---

## 5. Panduan Demo Saat Presentasi

### A. Demo *HTTP Security Headers*
1. Nyalakan server web (`http://127.0.0.1:8029`).
2. Buka browser → tekan **`F12`** → buka tab **Network** → *refresh* halaman.
3. Klik request pertama (`127.0.0.1`) → lihat bagian **Response Headers**:
   * `Content-Security-Policy`
   * `X-Frame-Options: DENY`
   * `X-Content-Type-Options: nosniff`
   * `Referrer-Policy: strict-origin-when-cross-origin`
   * `Permissions-Policy: camera=(), microphone=(), geolocation=()`
   * `Cross-Origin-Opener-Policy: same-origin`
4. Atau cek cepat lewat PowerShell (saat server berjalan):
   ```powershell
   (Invoke-WebRequest -Uri "http://127.0.0.1:8029/").Headers
   ```

### B. Demo *Rate Limiting* (`HTTP 429`)
Saat server berjalan, kirim burst request ke `/api/public/overview` (batas bawaan: 60 request / 60 detik) lewat PowerShell:

```powershell
1..65 | ForEach-Object {
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:8029/api/public/overview" -UseBasicParsing
        "Req $_ : $($r.StatusCode) (Remaining: $($r.Headers['X-RateLimit-Remaining']))"
    } catch {
        "Req $_ : $($_.Exception.Response.StatusCode.value__) TOO MANY REQUESTS"
    }
}
```
Request ke-1 s.d. ke-60 akan mengembalikan `200`, sedangkan request ke-61 s.d. ke-65 langsung ditolak dengan **`429 TOO MANY REQUESTS`**.

### C. Perbandingan Keamanan di GitHub
* Buka repositori GitHub dan tunjukkan 2 commit yang terpisah:
  1. `chore: initial baseline exim project` (*baseline*)
  2. `feat: add HTTP security headers and sliding-window rate limiting` (*solusi*)

### D. Demo Pengembangan Respons AI

1. Buka dua pasangan gambar pada [bagian perbandingan respons di laporan](laporan_uas_keamanan_dan_respons_ai.md#43-pengujian-dan-hasil-pengamatan). Contoh pertama memakai pertanyaan bawaan web tentang prosedur ekspor. Contoh kedua memakai pertanyaan pemilik usaha kecil tentang persiapan ekspor kopi.
2. Tunjukkan bagaimana jawaban setelah pengembangan menyampaikan batas informasi lebih jelas, memberi arah tindak lanjut, dan menyusun langkah saat pertanyaan memerlukannya. Tunjukkan juga sitasi pada jawaban.
3. Untuk demo langsung, siapkan aplikasi sesuai [langkah mulai cepat](README.md#mulai-cepat), pilih backend AI yang siap dipakai, lalu kirim pertanyaan dari percakapan baru. Jika model demo berbeda dari GPT-6.1 Terra yang dipakai pada perbandingan, sebutkan model yang tampil di web.

---

## 6. Dokumen Pendukung Lainnya di Proyek Ini
* [`laporan_uas_keamanan_dan_respons_ai.md`](laporan_uas_keamanan_dan_respons_ai.md) — Latar belakang, baseline, hasil uji keamanan, dan perbandingan respons AI.
* [`kerangka_makalah_uas.md`](kerangka_makalah_uas.md) — Kerangka makalah UAS siap isi.
