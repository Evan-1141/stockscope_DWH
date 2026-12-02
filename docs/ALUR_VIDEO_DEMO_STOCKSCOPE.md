# Referensi Lengkap & Alur Video Demo — StockScope

Dokumen ini disusun sebagai **referensi teknis dan storyboard lengkap** untuk pembuatan skrip/naskah video demo proyek **StockScope** (Mata Kuliah Pangkalan Data). Seluruh informasi di bawah ini sesuai dengan implementasi aktual di dalam kode proyek.

---

## 1. Identitas & Konsep Utama Aplikasi

- **Nama Aplikasi**: **StockScope** (*Visual Market Intelligence*)
- **Tujuan**: Sistem pengambilan (*data capture*), validasi, penyimpanan historis (*data warehouse*), dan visualisasi data pasar saham Bursa Efek Indonesia (BEI) dari **Stockbit**, dengan prioritas utama pada **Broker Summary** (serta dukungan tampilan **Orderbook**).
- **Konsep Metode Capture (Keunggulan Orisinalitas)**:
  - Menggunakan **Windows UI Automation (UIA)** secara ***read-only*** melalui library `pywinauto` (backend `uia`).
  - **Tidak** memanggil endpoint API internal Stockbit, **tidak** melakukan *scraping* HTML/DOM, **tidak** memakai *network interception* / WebSocket listener / Chrome DevTools Protocol (CDP), dan **tidak** mengirim klik atau ketikan otomatis (*bot*) ke jendela Stockbit.
  - Pengguna membuka Stockbit di jendela browser terpisah dan login secara manual. StockScope hanya membaca *accessibility tree* dari jendela Stockbit yang sah (dan secara otomatis mengabaikan jendela dashboard `localhost` / StockScope sendiri).
  - **Privasi & Keamanan**: Tidak pernah menyimpan password, cookie, atau token autentikasi Stockbit di source code, log, maupun database.

---

## 2. Alat, Teknologi, dan Stack yang Digunakan

| Kategori | Tools / Library | Peran dalam Implementasi |
|---|---|---|
| **Sumber Visual** | Stockbit Web (Chrome / Edge / Brave) | Sumber tampilan Broker Summary & Orderbook dengan sesi login manual pengguna. |
| **Bahasa & Runtime** | Python 3.12 (`.venv312`) | Pengendali ekstraksi UIA, normalisasi data, validasi, persistensi, dan dashboard. |
| **UI Automation** | `pywinauto` (backend `uia`), `comtypes`, `pywin32` | Membaca *accessibility tree* tabel Broker Summary Stockbit secara *read-only* tanpa harus menjadikan browser fokus aktif (asalkan tidak di-minimize). |
| **Pengolahan & Validasi** | `pandas`, `numpy` | Konversi notasi tampilan Stockbit (`371.9K`, `224.8B`, `6,040`), normalisasi tipe numerik (`Int64`/`Float64`), dan validasi aturan data (membedakan nilai kosong/`NULL` dari angka `0`). |
| **Database Warehouse** | MySQL (melalui **Laragon**), `SQLAlchemy`, `PyMySQL` | Penyimpanan relasional historis ternormalisasi, transaksi atomik (*rollback* saat gagal), dan deduplikasi snapshot. |
| **Dashboard & Visualisasi** | `Streamlit`, `Altair`, `openpyxl` | Antarmuka web bergaya *dark analytical terminal* (`http://localhost:8501`), *diverging butterfly chart* Buyer vs Seller, tabel detail interaktif, dan ekspor CSV/Excel. |
| **Konfigurasi & Pengujian** | `python-dotenv`, `pytest` | Konfigurasi environment (`.env`, zona waktu **WITA / `Asia/Makassar`**) serta 47 pengujian unit & integrasi otomatis. |

---

## 3. Arsitektur Database MySQL (`stockscope`)

Berbeda dari pendekatan tabel terpisah per saham, StockScope menerapkan **desain skema relasional ternormalisasi (5 tabel)** di MySQL (didefinisikan di `scripts/schema.sql` dan `src/database.py`):

1. **`capture_sessions`** *(Induk Sesi)*
   - Mencatat setiap sesi pengambilan (`id`, `started_at`, `finished_at`, `status`, `error_message`).
2. **`capture_jobs`** *(Metadata & Audit Job — FK ke `capture_sessions`)*
   - Mencatat setiap job per ticker dan tipe data (`emiten`, `data_type`, `captured_at`, `stored_at`, `status`).
   - Menyimpan metadata audit UIA:
     - `source_method` (`uia`)
     - `source_trade_date` (tanggal bursa data sumber — dipisahkan dari `captured_at` dalam WITA)
     - `transaction_mode` (`net` / `gross`)
     - `content_hash` (hash **SHA-256** deterministik dari isi tabel Broker Summary untuk **deduplikasi otomatis**).
3. **`broker_summary_snapshots`** *(Detail Broker Summary — FK ke `capture_jobs`)*
   - Menyimpan baris transaksi per broker: `emiten`, `capture_timestamp`, `broker_code`, `side` (`buyer`/`seller`), `broker_order` (peringkat), `lot` (`BIGINT`), `val` (`DOUBLE`), `avg_price` (`DOUBLE`), dan `validation_status` (`valid` / `needs_review` / `invalid`).
   - **Integritas `NULL`**: Jika suatu sel pada Stockbit tampil sebagai `-` atau tidak tersedia, sistem menyimpannya sebagai `NULL` (bukan `0`).
4. **`orderbook_snapshots`** *(Detail Orderbook — FK ke `capture_jobs`)*
   - Menyimpan antrean bid/offer per level (`level`, `bid_price`, `bid_lot`, `offer_price`, `offer_lot`, `validation_status`).
5. **`ocr_audit_logs`** *(Log Audit Ekstraksi — FK ke `capture_jobs`)*
   - Menyimpan jejak audit ekstraksi pada pipeline visual.

---

## 4. Alur Kerja Sistem (End-to-End Pipeline)

1. **Deteksi Jendela Target (`src/uia_stockbit.py`)**:
   - Memindai jendela Windows melalui UIA untuk menemukan browser Stockbit (mengabaikan tab `localhost` / StockScope).
   - Memverifikasi keberadaan container `Broker Summary`, 6 header kolom (`B.Val`, `B.Lot`, `B.Avg`, `S.Val`, `S.Lot`, `S.Avg`), dan elemen `Table`/`DataItem`.
2. **Ekstraksi & Pratinjau Visual (`src/uia_stockbit.py` + `src/app.py`)**:
   - Membaca pasangan sisi Buyer & Seller per baris tanpa menebak nilai.
   - Menampilkan pratinjau langsung di dashboard agar pengguna dapat mencocokkan dengan layar Stockbit.
3. **Normalisasi, Validasi & Deduplikasi (`src/uia_capture.py` + `src/validation.py`)**:
   - Mengonversi notasi tampilan (`K`, `M`, `B`, `T`) menjadi nilai numerik eksak dan membakukan tipe integer/float (aman terhadap pecahan desimal maupun `NULL`).
   - Menghitung `content_hash` (SHA-256) dari `emiten + source_trade_date + transaction_mode + isi baris`. Jika snapshot yang identik sudah tersimpan sebelumnya, penyimpanan dilewati (**deduplikasi**).
4. **Penyimpanan Transaksional ke MySQL (`src/database.py`)**:
   - Menyimpan `CaptureSession` → `CaptureJob` → `BrokerSummarySnapshot` dalam transaksi SQLAlchemy (*rollback* otomatis jika terjadi kegagalan).
5. **Penyajian & Ekspor (`src/dashboard_service.py` + `src/ui_components.py` + `src/app.py`)**:
   - Membaca data nyata dari MySQL untuk menampilkan KPI, *Diverging Butterfly Chart*, tabel Buyers/Sellers, riwayat sesi/job, dan ekspor CSV/XLSX.

---

## 5. Alur Storyboard Video Demo (Durasi Target: 4–5 Menit)

### Scene 1 — Pembukaan & Latar Belakang (±35 detik)
- **Visual**: Tampilkan Laragon (MySQL Running), jendela browser **Stockbit** (sudah login manual, menampilkan halaman saham + panel Broker Summary), dan jendela dashboard **StockScope** (`http://localhost:8501`).
- **Poin Narasi**:
  - Perkenalan diri, mata kuliah Pangkalan Data, dan nama proyek **StockScope**.
  - Jelaskan masalah: data Broker Summary di Stockbit bersifat visual dan tidak menyediakan ekspor historis langsung ke database lokal.
  - Jelaskan solusi unik StockScope: memanfaatkan **Windows UI Automation (UIA)** secara *read-only* tanpa scraping DOM/API ilegal, lalu menyimpannya ke **MySQL (Laragon)** dan memvisualisasikannya di **Streamlit**.

### Scene 2 — Halaman Overview & Bukti Struktur Database (±45 detik)
- **Visual**: Buka tab **Overview** di `http://localhost:8501`.
- **Poin Narasi**:
  - Tunjukkan **Sidebar Telemetry**: status **`Stockbit Window Locked`**, **`Warehouse: Connected`**, dan zona waktu **WITA**.
  - Tunjukkan 4 KPI Cards: **Jumlah Ticker**, **Record Broksum**, **Validitas UIA (`100%`)**, dan **Status Job (Selesai)**.
  - Scroll ke **Aktivitas Capture Historis**, tabel **Stocks Captured**, dan panel **Ringkasan Tabel MySQL** (5 tabel relasional ternormalisasi).
  - Buka sebentar **Cari Saham BEI** (ketik nama perusahaan, misal `Mandiri` atau `Central Asia`) untuk menunjukkan fitur pencarian master emiten BEI.

### Scene 3 — Live Capture UIA: Single Ticker, Batch Queue & Deduplikasi (±1,5 menit)
- **Visual**: Pindah ke tab **Broker Summary** → buka expander **`Capture Broker Summary via UIA (Single Ticker & Batch Queue)`**.
- **Poin Narasi**:
  - **Demo Single Ticker**:
    1. Tunjukkan saham yang sedang dibuka di Stockbit (misal `BBCA` / `BBRI` / `BMRI`).
    2. Klik **`Probe UIA Stockbit`** → tunjukkan pratinjau baris yang terbaca oleh UIA, lalu sandingkan langsung dengan angka di layar Stockbit agar dosen melihat kecocokan 100%.
    3. Centang konfirmasi perbandingan visual → klik **`Capture & Simpan ke MySQL`** → tunjukkan notifikasi berhasil disimpan (jumlah baris valid).
    4. **Demo Deduplikasi**: Klik **`Capture & Simpan ke MySQL`** sekali lagi untuk data yang sama → tunjukkan bahwa sistem mendeteksi `content_hash` identik dan melewati duplikasi!
  - **Demo Batch Queue (Multi-Ticker)**:
    1. Buka tab **Batch Queue (Multi-Ticker)**, masukkan daftar ticker (mis. `BBCA, BBRI, BMRI`).
    2. Tunjukkan **progress bar**, target aktif + nama perusahaan, dan log hasil (`Tersimpan Baru` / `Isi Sama (Duplikasi)`).

### Scene 4 — Analisis Grafik & Tabel Broker Summary (±1 menit)
- **Visual**: Tutup expander capture, fokus pada tampilan utama **Broker Summary**.
- **Poin Narasi**:
  - Pilih snapshot tersimpan melalui dropdown **`Saved Capture`** (mis. `BBCA · 2026-12-01 · NET · UIA`).
  - Tunjukkan **5 KPI Cards**: `Stock` (kode + nama perusahaan + tanggal), `Buy Value`, `Sell Value`, `Top Buyer`, dan `Top Seller`.
  - Tunjukkan **Diverging Butterfly Chart (`Top Buyers and Sellers`)**: batang hijau ke kiri untuk pembeli dan merah ke kanan untuk penjual; ubah **Metrik Grafik** (`Value` ↔ `Lot`).
  - Tunjukkan **Tabel Buyers & Sellers berdampingan**: coba fitur **Urutkan Tabel** (`Nilai (Value)` → `Lot` → `Peringkat`) dan **Filter Kode Broker** / **Kategori Side**.

### Scene 5 — Audit Riwayat, Ekspor Data & Verifikasi Langsung di MySQL (±50 detik)
- **Visual**: Buka tab **Capture History**, tab **Data Export**, lalu buka **HeidiSQL / phpMyAdmin / SQLyog** (Laragon).
- **Poin Narasi**:
  - Di **Capture History**: tunjukkan tabel **Status Sesi & Closing Job** serta **Riwayat Eksekusi Job** (lengkap dengan `Sumber: UIA`, `Tanggal Sumber`, `Mode: net`, `Durasi`, dan `Status: COMPLETED`), serta fitur pembersihan riwayat dengan konfirmasi aman di expander diagnostik.
  - Di **Data Export**: pilih `Broker Summary Snapshots`, pratinjau 10 baris, dan klik **Download CSV / Excel (.xlsx)**.
  - Di **MySQL Client (HeidiSQL/SQLyog/phpMyAdmin)**: jalankan query bukti penyimpanan nyata:
    ```sql
    SELECT emiten, side, broker_order, broker_code, lot, val, avg_price, validation_status
    FROM broker_summary_snapshots
    ORDER BY id DESC
    LIMIT 15;
    ```
  - Tunjukkan konsistensi penuh antara data di Stockbit, dashboard Streamlit, file ekspor, dan tabel fisik MySQL (termasuk nilai tidak tersedia sebagai `NULL`).

### Scene 6 — Penutup & Transparansi Keterbatasan (±25 detik)
- **Visual**: Kembali ke layar **Overview** atau **Broker Summary**.
- **Poin Narasi**:
  - Rangkum pencapaian: ekstraksi akurat via UIA tanpa intercept jaringan, penyimpanan relasional MySQL dengan deduplikasi, validitas data tinggi, dan dashboard interaktif.
  - Sampaikan keterbatasan secara jujur & ilmiah:
    1. Kolom **Tipe Broker (Asing/Lokal)** dan **Frekuensi** tidak diekspos pada tampilan visual tabel Broker Summary Stockbit di UIA sehingga tidak ditampilkan/tidak dibuat-buat.
    2. Pembacaan UIA memerlukan sesi desktop Windows yang sama dengan jendela Stockbit dan jendela browser tidak dalam kondisi *minimized*.
  - Ucapkan terima kasih dan tutup video.

---

## 6. Prompt Siap Pakai untuk ChatGPT

Anda dapat langsung menyalin seluruh dokumen ini ke ChatGPT dan menambahkan instruksi berikut di bagian bawah:

> *"Berdasarkan dokumen referensi StockScope di atas, buatkan skrip narasi (voiceover) video demo berdurasi 4–5 menit dalam bahasa Indonesia yang natural, profesional, dan meyakinkan untuk presentasi tugas akhir mata kuliah Pangkalan Data di hadapan dosen. Bagi naskah per scene lengkap dengan estimasi durasi, teks yang harus saya ucapkan, dan petunjuk aksi layar (screen cue) yang harus saya klik/tunjukkan."*
