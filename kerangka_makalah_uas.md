# Kerangka Makalah UAS — Pengembangan Aplikasi Web

> **Petunjuk pengisian:** Ganti setiap bagian `[...]` dengan narasi/kalimat lengkap. Untuk angka, tabel, dan diagram teknis, rujuk file [`laporan_uas_keamanan_dan_respons_ai.md`](laporan_uas_keamanan_dan_respons_ai.md).

---

## Halaman Judul / Sampul
* **Judul Makalah:** *[Misal: Pengembangan Keamanan dan Respons AI pada Aplikasi Web Exim RAG]*
* **Mata Kuliah:** Pengembangan Aplikasi Web
* **Nama Anggota Kelompok & NIM:** *[Isi nama & NIM seluruh anggota]*
* **Program Studi / Fakultas / Universitas:** *[Isi institusi]*
* **Tahun:** 2026

---

## Abstrak
* `[Latar belakang singkat: 1–2 kalimat tentang aplikasi Exim RAG dan celah keamanannya]`
* `[Solusi keamanan: HTTP Security Headers & Sliding-Window Rate Limiting; pengembangan AI: peningkatan keterbacaan respons]`
* `[Metode evaluasi: perbandingan Baseline vs Solusi]`
* `[Ringkasan hasil utama: skor header keamanan, persentase spam terblokir, kelulusan pengujian]`
* **Kata Kunci:** *Keamanan Web, FastAPI, HTTP Security Headers, Content-Security-Policy, Rate Limiting, Sliding Window, Exim RAG.*

---

## Bab 1 — Pendahuluan
### 1.1 Latar Belakang
* `[Jelaskan gambaran umum aplikasi Exim RAG (sistem tanya jawab regulasi ekspor-impor berbasis FastAPI)]`
* `[Jelaskan mengapa lapisan web dan API pada aplikasi ini rentan jika tidak diamankan (endpoint pencarian/AI mahal secara komputasi & respons HTTP belum memiliki proteksi browser)]`

### 1.2 Rumusan Masalah
* `[Poin 1: Bagaimana melindungi browser pengguna dari risiko XSS, clickjacking, dan MIME sniffing?]`
* `[Poin 2: Bagaimana membatasi lonjakan/spam request pada endpoint API agar server tidak terbebani?]`
* `[Poin 3: Seberapa besar efektivitas perbaikan dibandingkan kondisi baseline aplikasi?]`

### 1.3 Tujuan Penelitian / Proyek
* `[Tujuan perancangan & implementasi Security Headers + Rate Limiting pada Exim RAG]`
* `[Tujuan pengukuran perbandingan Baseline vs Solusi]`

### 1.4 Ruang Lingkup & Batasan
* `[Fokus pada keamanan lapisan web HTTP dan pengembangan instruksi respons AI; model dan korpus sumber tidak dimodifikasi]`
* `[Pengujian dilakukan secara lokal menggunakan TestClient, pytest, dan verifikasi browser Chrome]`

---

## Bab 2 — Landasan Teori
### 2.1 Arsitektur Web Aplikasi Exim RAG (*FastAPI* & *Middleware*)
* `[Penjelasan singkat konsep REST API, SSE streaming, dan mekanisme HTTP Middleware pada FastAPI/Starlette]`

### 2.2 *HTTP Security Headers* (Standar OWASP)
* `[Penjelasan singkat fungsi masing-masing header:]`
  * *Content-Security-Policy (CSP)*
  * *X-Frame-Options*
  * *X-Content-Type-Options*
  * *Referrer-Policy*
  * *Permissions-Policy*
  * *Cross-Origin-Opener-Policy (COOP)*

### 2.3 *Rate Limiting* (*Sliding Window*)
* `[Penjelasan konsep Rate Limiting, status HTTP 429 Too Many Requests, header Retry-After & X-RateLimit-*]`
* `[Alasan memilih algoritma Sliding Window in-memory dibanding Fixed Window atau penyimpanan eksternal]`

---

## Bab 3 — Metodologi & Perancangan Sistem
### 3.1 Deskripsi Kondisi *Baseline*
* `[Uraikan kondisi awal kode Exim RAG (commit baseline f99bded): sudah ada LoginThrottle di app/authentication.py, tetapi belum ada Rate Limiter API dan Security Headers di app/server.py]`

### 3.2 Perancangan Solusi (*Proposed Architecture*)
* `[Sisipkan/jelaskan diagram alur 3 lapisan middleware LIFO: _apply_security_headers -> _enforce_rate_limit -> _require_session]`
* `[Jelaskan rancangan SecurityHeadersPolicy (CSP ketat script-src 'self' untuk aplikasi & CSP khusus /docs)]`
* `[Jelaskan rancangan SlidingWindowRateLimiter & RateLimitPolicy (kuota berjenjang per endpoint & anti-spoofing IP lewat RATE_LIMIT_TRUST_PROXY)]`

### 3.3 Implementasi Kode & Konfigurasi
* `[Daftar file yang ditambahkan/diubah beserta perannya: app/web_security.py, app/server.py, app/config.py, .env.example, tests/test_web_security.py]`
* `[Cuplikan/penjelasan singkat konfigurasi di .env.example]`

### 3.4 Skenario Pengujian & Metrik Evaluasi
* `[Jelaskan 3 skenario pengujian yang digunakan untuk membandingkan Baseline vs Solusi:]`
  1. `[Audit kelengkapan HTTP Security Headers pada /, /app, /static/*, /api/public/overview]`
  2. `[Simulasi flood/spam request pada POST /api/search, POST /api/ask, GET /api/public/overview + uji klien normal lain]`
  3. `[Pengujian otomatis unit & integrasi (pytest) + verifikasi render & konsol CSP di Chrome]`

---

## Bab 4 — Hasil dan Pembahasan
### 4.1 Perbandingan Kelengkapan *HTTP Security Headers*
* `[Masukkan Tabel 3.1 dari laporan_uas_keamanan_dan_respons_ai.md (0/5 menjadi 5/5 + COOP)]`
* `[Bahas hasil verifikasi di browser Chrome: tidak ada pelanggaran CSP / 0 error konsol]`

### 4.2 Perbandingan Ketahanan terhadap *Flood / Spam Request*
* `[Masukkan Tabel 3.2 dari laporan_uas_keamanan_dan_respons_ai.md + buat grafik batang perbandingan waktu/jumlah request 200 vs 429]`
* `[Analisis penurunan beban backend (60% pada /api/search & /api/ask), kecepatan penolakan (6–9 ms), dan 0% false-positive pada user lain]`

### 4.3 Hasil Pengujian Otomatis (`pytest`)
* `[Bandingkan jumlah test lulus: 241 test (baseline) -> 254 test (solusi) tanpa error/gagal]`

### 4.4 Ringkasan Ketercapaian & *Trade-off*
* `[Diskusikan kelebihan (ringan, tanpa Redis, langsung melindungi server) dan keterbatasan solusi (in-memory per-instance; jika multi-worker/cluster perlu store bersama seperti Redis)]`

### 4.5 Perbandingan Respons AI
* `[Bandingkan gaya bahasa jawaban sebelum dan sesudah percobaan menggunakan pertanyaan contoh web dan pertanyaan ekspor kopi.]`
* `[Jelaskan bahwa kualitas respons bergantung pada relevansi dokumen yang ditemukan dan hasilnya masih perlu diuji lebih luas.]`

---

## Bab 5 — Penutup
### 5.1 Kesimpulan
* `[Poin 1: Keberhasilan implementasi Security Headers & Rate Limiting]`
* `[Poin 2: Ringkasan angka peningkatan Baseline vs Solusi]`

### 5.2 Saran Pengembangan Selanjutnya
* `[Misal: dukungan store terdistribusi (Redis) untuk deployment multi-server, penambahan HSTS saat HTTPS penuh di origin, dan integrasi pelaporan CSP (report-uri)]`

---

## Daftar Pustaka
* `[Referensi dokumentasi resmi FastAPI / Starlette Middleware]`
* `[Referensi OWASP Secure Headers Project & OWASP API Security Top 10]`
* `[Referensi RFC 6585 (HTTP 429 Too Many Requests) & W3C Content Security Policy]`
* `[Referensi repositori sumber Exim RAG (alfa-yohannis/exim)]`
