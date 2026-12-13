# Laporan Pengembangan Keamanan dan Respons AI pada Aplikasi Web Exim RAG

> [!NOTE]
> Dokumen ini merangkum pengembangan keamanan web dan percobaan perbaikan respons AI pada satu aplikasi Exim RAG. Hasil keamanan di bawah berasal dari laporan pengujian sebelumnya; percobaan respons AI dibahas pada bagian 4.

---

## 1. Latar Belakang & Analisis Celah Keamanan (*Baseline*)

Aplikasi **Exim RAG** ([server.py](app/server.py)) berjalan menggunakan **FastAPI** dan melayani antarmuka web serta endpoint API yang mahal secara komputasi (pencarian hibrida BM25 + vektor di `/api/search` dan *streaming* tanya-jawab AI di `/api/ask`).

Pada kondisi awal (*baseline*):
1. **Proteksi *Brute-Force* Belum Merata:** Pembatasan percobaan hanya diterapkan pada login melalui `LoginThrottle` di [authentication.py](app/authentication.py), sedangkan seluruh endpoint API (`/api/ask`, `/api/search`, `/api/public/overview`, dll.) **belum memiliki *rate limiting***. Akibatnya, satu klien dapat membanjiri endpoint pencarian/LLM tanpa batas.
2. **Belum Ada *HTTP Security Headers*:** Respons halaman (`/`, `/app`), aset statis (`/static/*`), dan endpoint API tidak menyertakan header keamanan standar OWASP (`Content-Security-Policy`, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`), sehingga klien tetap rentan terhadap *clickjacking*, *MIME sniffing*, dan risiko XSS apabila terjadi injeksi skrip.

---

## 2. Arsitektur Solusi yang Diimplementasikan

Seluruh komponen keamanan web dibangun secara ringan (*in-memory*, tanpa Redis/Docker) pada modul baru [web_security.py](app/web_security.py), dikonfigurasi melalui [config.py](app/config.py) serta [.env.example](.env.example), dan diintegrasikan ke pipeline middleware FastAPI di [server.py](app/server.py).

### 2.1. Susunan Middleware (LIFO)

```mermaid
flowchart LR
    C["Klien / Browser"] --> SH["1. _apply_security_headers<br/>(Outermost)"]
    SH --> RL["2. _enforce_rate_limit<br/>(Sliding Window per IP & Tier)"]
    RL -->|"Melebihi kuota"| R429["HTTP 429 Too Many Requests<br/>+ Retry-After & X-RateLimit-*"]
    RL -->|"Dalam kuota"| AUTH["3. _require_session<br/>(Cookie HMAC-SHA256)"]
    AUTH --> HANDLER["Route Handler FastAPI<br/>(/api/search, /api/ask, /, /app)"]
    HANDLER --> SH
    R429 --> SH
```

Penempatan `_apply_security_headers` di lapisan terluar menjamin bahwa respons normal (`200`), penolakan autentikasi (`401`/`303`), maupun penolakan *rate limit* (`429`) semuanya tetap menerima *security headers*.

### 2.2. *HTTP Security Headers* (`SecurityHeadersPolicy`)

Hasil audit frontend ([landing.html](web/landing.html) dan [index.html](web/index.html)) menunjukkan aplikasi tidak memakai `<script>` *inline*, sehingga kebijakan CSP dapat ditegakkan ketat dengan `script-src 'self'`:

| Header | Nilai yang Diterapkan | Fungsi Keamanan |
|---|---|---|
| `Content-Security-Policy` | `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'` | Mencegah eksekusi skrip XSS dari domain asing maupun *inline script* (khusus `/docs` & `/redoc` memakai `DOCS_CONTENT_SECURITY_POLICY` agar Swagger UI tetap berfungsi). |
| `X-Frame-Options` | `DENY` | Mencegah serangan *clickjacking* melalui `<iframe>`. |
| `X-Content-Type-Options` | `nosniff` | Mencegah browser menebak tipe MIME secara sembarangan. |
| `Referrer-Policy` | `strict-origin-when-cross-origin` | Membatasi kebocoran URL/path sensitif saat navigasi lintas origin. |
| `Permissions-Policy` | `camera=(), microphone=(), geolocation=()` | Memblokir akses fitur perangkat yang tidak dibutuhkan aplikasi. |
| `Cross-Origin-Opener-Policy` | `same-origin` | Mengisolasi konteks *browsing* dari tab lintas origin. |

### 2.3. *Sliding-Window Rate Limiter* (`SlidingWindowRateLimiter` & `RateLimitPolicy`)

* **Algoritma:** *Sliding Window* menggunakan `collections.deque` dan `time.monotonic()` yang *thread-safe* (`threading.Lock`) dengan pembersihan otomatis *bucket* kedaluwarsa agar penggunaan RAM tetap terbatas.
* **Anti-Spoofing IP:** Header proxy (`CF-Connecting-IP`, `X-Forwarded-For`) hanya dipercaya bila `RATE_LIMIT_TRUST_PROXY=1`; secara bawaan (`0`) memakai IP koneksi langsung (`request.client.host`) agar penyerang tidak dapat memalsukan header untuk menghindari batas kuota.
* **Kuota Berjenjang (*Tiered Quotas*, per 60 detik):**
  * `POST /api/ask`: maks **10 request** (`RATE_LIMIT_ASK_MAX`)
  * `POST /api/search`: maks **20 request** (`RATE_LIMIT_SEARCH_MAX`)
  * `GET /api/public/*` & `/api/auth/me`: maks **60 request** (`RATE_LIMIT_PUBLIC_MAX`)
  * Endpoint `/api/*` lainnya: maks **120 request** (`RATE_LIMIT_API_MAX`)
  * Halaman HTML & aset statis (`/`, `/app`, `/static/*`, `/docs`): **dikecualikan** agar pemuatan antarmuka tidak pernah terhambat.

---

## 3. Hasil Pengujian & Perbandingan *Baseline vs Solusi*

Pengujian dilakukan pada aplikasi `RagWebApplication` dengan `Settings` terisolasi dan *stub* handler ringan (`15 ms` simulasi retrieval untuk `/api/search`, `25 ms` simulasi stream setup untuk `/api/ask`).

### 3.1. Audit *HTTP Security Headers*

| Endpoint Uji | Baseline | Solusi | Status UI di Browser (Chrome) |
|---|---|---|---|
| `GET /` | 0/5 header | **5/5 header** (+ COOP) | Tampil normal, **0 error konsol / 0 pelanggaran CSP** |
| `GET /app` | 0/5 header | **5/5 header** (+ COOP) | Tampil normal, **0 error konsol / 0 pelanggaran CSP** |
| `GET /static/landing.css` | 0/5 header | **5/5 header** (+ COOP) | Dimuat normal (HTTP 200) |
| `GET /api/public/overview` | 0/5 header | **5/5 header** (+ COOP) | JSON statistik terbaca normal |

### 3.2. Simulasi Serangan *Flood / Spam Request*

| Skenario Uji | Metrik | Baseline | Solusi | Perubahan / Dampak |
|---|---|---|---|---|
| **Flood `POST /api/search`** (50 request dari IP penyerang) | Respons `200` vs `429` | 50 OK / 0 ditolak | 20 OK / **30 ditolak (`429`)** | **60,0%** request spam diblokir |
| | Eksekusi backend retrieval | 50 kali | **20 kali** | **60,0%** beban pencarian dicegah |
| | Total waktu penanganan | 1.159,53 ms | **812,27 ms** | **29,9% lebih cepat** (penolakan rata-rata **8,11 ms**) |
| **Flood `POST /api/ask`** (25 request dari IP penyerang) | Respons `200` vs `429` | 25 OK / 0 ditolak | 10 OK / **15 ditolak (`429`)** | **60,0%** request spam diblokir |
| | Eksekusi backend LLM | 25 kali | **10 kali** | **60,0%** beban pipeline AI dicegah |
| | Total waktu penanganan | 1.001,37 ms | **454,07 ms** | **54,7% lebih cepat** (penolakan rata-rata **6,22 ms**) |
| **Flood `GET /api/public/overview`** (80 request) | Respons `200` vs `429` | 80 OK / 0 ditolak | 60 OK / **20 ditolak (`429`)** | **25,0%** kelebihan burst diblokir |
| | Total waktu penanganan | 2.447,07 ms | **1.746,64 ms** | **28,6% lebih cepat** (penolakan rata-rata **8,74 ms**) |
| **Klien Normal Lain** (3 request setelah flood) | Status respons | 3/3 OK (`200`) | **3/3 OK (`200`)** | **0% false-positive**; pengguna lain tetap terlayani |

### 3.3. Pengujian Otomatis (`pytest`)

* **Baseline:** 241 pengujian unit & integrasi lulus (dalam 43,68 detik).
* **Solusi:** Ditambahkan 13 pengujian baru di [test_web_security.py](tests/test_web_security.py) (menguji *sliding window expiry*, isolasi antar-IP/rule, *memory pruning*, verifikasi seluruh header OWASP pada `200`/`401`/`303`/`429`/SSE/`/docs`, serta proteksi anti-spoofing proxy header).
* **Hasil akhir:** **254 pengujian lulus** (0 gagal) dalam **40,01 detik** tanpa jaringan dan tanpa GPU.

> Angka pada bagian 3 merupakan hasil yang sudah tercatat dalam laporan keamanan sebelumnya. Angka tersebut tidak diukur ulang dalam percobaan respons AI di bawah.

---

## 4. Pengembangan Respons AI

### 4.1. Tujuan dan pendekatan

Selain keamanan, pengembangan dilakukan agar jawaban Exim RAG lebih mudah dipahami oleh orang yang baru mengenal ekspor-impor. Model diarahkan untuk menyampaikan inti jawaban terlebih dahulu, menggunakan kalimat yang jelas dan tidak terlalu panjang, serta menjelaskan istilah teknis saat pertama kali digunakan. Jawaban disusun secara komunikatif dan sopan tanpa mengurangi ketepatan informasi.

Jawaban tetap harus menggunakan kutipan dokumen yang diperoleh dan menyertakan sitasi. Apabila kutipan belum cukup, model diminta menjelaskan keterbatasannya serta membedakan ketentuan umum dari kasus khusus. Angka dan nomor peraturan tetap harus sesuai dengan sumber.

### 4.2. Perbandingan sebelum dan sesudah

| Aspek | Sebelum | Sesudah pengembangan |
|---|---|---|
| Gaya bahasa | “Dokumen yang terindeks belum memuat rincian prosedur kepabeanan...” | “Kutipan yang tersedia belum memuat prosedur kepabeanan secara umum...” lalu langsung memberi langkah yang bisa dicoba. |
| Istilah | Penjelasan istilah awam belum diminta secara khusus. | Model diminta menjelaskan istilah dan singkatan saat pertama digunakan. |
| Fokus | Jawaban dapat memuat uraian panjang tentang kasus khusus. | Model diminta menjawab pertanyaan utama dan menjelaskan batas kasus khusus. |
| Dasar jawaban | Jawaban menggunakan konteks dokumen dan sitasi. | Konteks dokumen dan sitasi tetap digunakan; informasi yang tidak ditemukan dalam kutipan perlu dinyatakan. |

### 4.3. Pengujian dan hasil pengamatan

Percobaan menggunakan GPT-6.1 Terra melalui Codex CLI dengan indeks dokumen yang sama. Dua pertanyaan dibandingkan: pertanyaan bawaan web tentang prosedur ekspor dan pertanyaan yang diketik sendiri mengenai persiapan ekspor kopi untuk usaha kecil.

**Cara membandingkan.** Jawaban sebelum dibuat dengan instruksi lama di `PromptBuilder`; jawaban sesudah dibuat dengan instruksi baru yang meminta bahasa lebih ramah dan jelas. Model, indeks dokumen, dan pertanyaan dibuat sama agar perubahan gaya jawabannya lebih mudah dibandingkan. Waktu dan penggunaan memori tidak diukur.

Perbandingan berikut memakai pertanyaan yang sama, yaitu “Bagaimana prosedur kepabeanan untuk mengekspor barang?”:

| Sebelum | Sesudah |
|---|---|
| “Dokumen yang terindeks belum memuat rincian prosedur kepabeanan ... secara umum.” Setelah itu jawaban panjang membahas aturan khusus ekspor kembali barang impor sementara sebelum memberi saran. | “Kutipan yang tersedia belum memuat prosedur kepabeanan secara umum ...” Jawaban lalu memberi tautan FAQ Bea Cukai dan menjelaskan bahwa aturan ekspor kembali hanya berlaku untuk kasus khusus. |

Untuk pertanyaan panjang tentang persiapan ekspor kopi, jawaban sesudah pengembangan menyusun informasi menjadi langkah-langkah, menjelaskan data yang disebutkan untuk pendaftaran e-SKA, dan menandai persyaratan yang belum dapat dipastikan dari kutipan. Contoh ini menunjukkan perubahan cara penyampaian; hasilnya belum menjadi pengukuran kuantitatif atau jaminan bahwa setiap jawaban akan selalu lebih baik.

**Cara memberi skor:** setiap jawaban dinilai dari 1 sampai 5. Skor kejelasan melihat apakah bahasanya mudah diikuti; skor fokus melihat apakah inti jawaban disampaikan lebih dulu; skor batas sumber melihat apakah jawaban menjelaskan informasi yang belum ditemukan. Skor 1 berarti masih kurang dan 5 berarti sangat baik.

| Pertanyaan | Versi | Kejelasan | Fokus | Batas sumber |
|---|---|---:|---:|---:|
| Prosedur kepabeanan ekspor | Sebelum | 3 | 2 | 3 |
| Prosedur kepabeanan ekspor | Sesudah | 4 | 5 | 5 |
| Persiapan ekspor kopi | Sebelum | 3 | 3 | 4 |
| Persiapan ekspor kopi | Sesudah | 4 | 4 | 5 |

Skor ini adalah penilaian kualitatif atas dua contoh jawaban, bukan hasil uji statistik atau penilaian independen. Hasilnya belum tentu mewakili semua pertanyaan.

Pencarian pada percobaan lokal menggunakan kata kunci tanpa reranker, sehingga dokumen yang diperoleh tidak selalu paling relevan. Sebagian sumber merupakan hasil OCR atau dokumen lama; pengguna perlu memeriksa naskah dan keberlakuannya. Kutipan dokumen dikirim ke OpenAI ketika backend Codex digunakan.

### 4.4. Penerapan pengembangan

Pengembangan diterapkan pada instruksi utama pembentuk jawaban di `app/rag.py`, sehingga menjadi bagian dari kode web. AI diarahkan untuk menjawab dengan ramah, menyampaikan inti terlebih dahulu, menjelaskan istilah teknis secara sederhana, dan memberikan jawaban yang tetap berdasarkan kutipan serta sitasi. Jika kutipan hanya menjawab sebagian pertanyaan, AI diminta menjelaskan batas informasi dengan bahasa yang membantu.

---

## 5. Kesimpulan

Exim RAG memiliki dua bidang pengembangan yang dibahas dalam laporan ini: perlindungan lapisan web melalui security headers dan rate limiting, serta perbaikan respons AI agar lebih mudah dipahami. Hasil uji keamanan terdahulu menunjukkan respons terhadap simulasi yang dijelaskan pada bagian 3. Pengujian respons AI menunjukkan perubahan penyajian pada contoh pertanyaan, tetapi masih memerlukan pengujian lebih luas dan peningkatan relevansi pencarian.
