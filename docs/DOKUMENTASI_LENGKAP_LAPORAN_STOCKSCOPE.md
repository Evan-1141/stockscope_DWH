# Dokumentasi Lengkap Laporan Pengembangan Proyek — StockScope

Dokumen ini disusun mengikuti struktur laporan pengembangan proyek Pangkalan Data (**Bab 1 s/d Bab 6**, dimulai langsung dari **Halaman 2** tanpa halaman sampul) menggunakan **data aktual MySQL (`stockscope`)** per **2 Desember 2026**. Seluruh penanda `[SISIPKAN GAMBAR ...]` disiapkan agar mudah dipindahkan ke Microsoft Word (Times New Roman 12 pt, spasi 1,5, rata kanan-kiri / Justify, kertas A4).

---

## 1. Deskripsi Project

**StockScope** adalah aplikasi web analitik berbasis **Python** dan **Streamlit** untuk mengambil (*capture*), memvalidasi, menyimpan secara historis, dan memantau data pasar saham Bursa Efek Indonesia (BEI) dari platform **Stockbit**. Aplikasi ini berfokus pada **Broker Summary (Broksum)** sebagai fitur prioritas utama untuk melihat aktivitas pembelian (*buyer*) dan penjualan (*seller*) sekuritas, serta tetap menyediakan tampilan **Orderbook** historis.

Berbeda dari pendekatan *scraping* HTML/DOM maupun penyadapan jaringan (*Chrome DevTools Protocol* / *WebSocket interception*), StockScope menerapkan metode **Windows UI Automation (UIA)** secara ***read-only*** melalui `pywinauto`. Pengguna membuka Stockbit pada jendela browser terpisah dan melakukan login secara manual, lalu StockScope membaca *accessibility tree* tabel Broker Summary secara aman tanpa menyimpan kata sandi, *cookie*, maupun token autentikasi. Seluruh hasil capture yang terverifikasi dinormalisasi, dicegah duplikasinya menggunakan *content hash* **SHA-256**, dan disimpan ke basis data relasional **MySQL (Laragon)** dalam 5 tabel ternormalisasi untuk kemudian divisualisasikan pada dashboard web bergaya *dark analytical terminal*.

---

## 2. Teknologi yang Digunakan

### 2.1 Python 3.12 (`.venv312`)
Python 3.12 digunakan sebagai runtime utama pengendali seluruh lapisan aplikasi, mulai dari pembacaan *accessibility tree* UIA, normalisasi dan validasi data, orkestrasi transaksi basis data, hingga penyajian dashboard web. Penggunaan *virtual environment* `.venv312` menjaga isolasi dependensi proyek dari instalasi Python global.

### 2.2 Windows UI Automation (UIA) via `pywinauto`, `comtypes`, dan `pywin32`
`pywinauto` (backend `uia`) digunakan untuk mengenumerasi jendela browser Stockbit secara terpisah (mengabaikan jendela dashboard `localhost` / StockScope) dan membaca struktur tabel Broker Summary langsung dari *accessibility tree* Windows secara *read-only*. Metode ini tidak mengirim klik atau ketikan otomatis ke Stockbit dan tetap dapat membaca data meskipun jendela Stockbit tidak menjadi fokus aktif (selama tidak dalam kondisi *minimized*).

### 2.3 MySQL (Laragon) + SQLAlchemy + PyMySQL
MySQL berfungsi sebagai *data warehouse* relasional permanen untuk menyimpan sesi capture, metadata job, detail Broker Summary, detail Orderbook, dan log audit ekstraksi. **SQLAlchemy** dan **PyMySQL** menangani pemetaan ORM, transaksi atomik (*rollback* otomatis jika terjadi kegagalan), pemisahan nilai kosong sebagai `NULL` (bukan `0`), serta deduplikasi snapshot berbasis *hash* **SHA-256**.

### 2.4 Pandas & NumPy
Pandas dan NumPy digunakan untuk mengonversi notasi tampilan Stockbit (`371.9K`, `224.8B`, `6,040`) menjadi tipe numerik baku (`Int64` dan `Float64`), memvalidasi aturan integritas baris (`valid`, `needs_review`, `invalid`), melakukan agregasi KPI (*Total Buy/Sell Value*, *Top Buyer/Seller*, *Net Lot Flow*), serta menyiapkan data grafik dan ekspor.

### 2.5 Streamlit, Altair, dan Openpyxl
**Streamlit** digunakan untuk membangun antarmuka web analitik interaktif pada `http://localhost:8501` dengan 6 halaman utama (*Overview*, *Broker Summary*, *Orderbook*, *Capture History*, *Data Export*, dan *Settings*). **Altair** menghasilkan visualisasi *Diverging Butterfly Chart* (*Top Buyers vs Top Sellers*), grafik aktivitas historis, dan tren lintas waktu. **Openpyxl** mendukung ekspor data historis ke format Excel (`.xlsx`) selain CSV (`.csv`).

### 2.6 Python-dotenv & Pytest
`python-dotenv` mengelola konfigurasi lingkungan secara terpisah pada berkas `.env` (kredensial MySQL lokal dan zona waktu **WITA / `Asia/Makassar`**). `pytest` digunakan untuk menjalankan **47 pengujian regresi otomatis** yang memverifikasi kontrak ekstraksi UIA, deduplikasi MySQL, validasi numerik, dan layanan dashboard.

---

## 3. Skema Database

Basis data **`stockscope`** terdiri dari **5 tabel relasional ternormalisasi** dengan aturan integritas referensial `ON DELETE CASCADE` dan `ON UPDATE CASCADE`:

1. **`capture_sessions`** *(Tabel Induk Sesi)*: Mencatat waktu mulai (`started_at`), waktu selesai/closing (`finished_at`), `status` (`running`, `completed`, `failed`), dan `error_message`.
2. **`capture_jobs`** *(Tabel Metadata & Audit Job — FK `session_id`)*: Mencatat setiap eksekusi per emiten (`emiten`, `data_type`, `captured_at`, `stored_at`, `status`) serta metadata audit UIA (`source_method`, `source_trade_date`, `transaction_mode`, dan `content_hash` SHA-256 untuk deduplikasi).
3. **`broker_summary_snapshots`** *(Tabel Detail Broker Summary — FK `job_id`)*: Menyimpan baris transaksi per broker (`emiten`, `capture_timestamp`, `broker_code`, `side`, `broker_order`, `lot`, `val`, `avg_price`, `validation_status`).
4. **`orderbook_snapshots`** *(Tabel Detail Orderbook — FK `job_id`)*: Menyimpan antrean *bid/offer* per level harga (`level`, `bid_price`, `bid_lot`, `offer_price`, `offer_lot`, `validation_status`).
5. **`ocr_audit_logs`** *(Tabel Log Audit Ekstraksi — FK `job_id`)*: Menyimpan catatan audit ekstraksi untuk kebutuhan diagnostik.

```
[SISIPKAN GAMBAR 3.1: Diagram PDM / ERD 5 Tabel Relasional Database stockscope]
```
**Gambar 3.1 PDM Skema Database `stockscope`**

Diagram di atas memperlihatkan hirarki relasi *one-to-many* dari `capture_sessions` menuju `capture_jobs`, kemudian dari `capture_jobs` menuju tiga tabel detail (`broker_summary_snapshots`, `orderbook_snapshots`, dan `ocr_audit_logs`). Pemisahan kolom `captured_at` (waktu pengambilan dalam WITA) dan `source_trade_date` (tanggal bursa data sumber) memudahkan pelacakan historis meskipun capture dilakukan setelah pasar tutup.

---

## 4. Metode Pengerjaan

### 4.1 Deteksi Jendela Stockbit Terpisah (Read-Only UIA)
Modul `src/uia_stockbit.py` memindai seluruh jendela top-level Windows melalui backend UIA dan hanya memilih jendela browser Stockbit yang judulnya mengandung `stockbit` atau `broker summary`, sambil secara eksplisit menolak jendela `localhost` / `StockScope`. Selanjutnya sistem menelusuri node `Document` dan memverifikasi keberadaan header `Broker Summary`, enam kolom baku (`B.Val`, `B.Lot`, `B.Avg`, `S.Val`, `S.Lot`, `S.Avg`), serta elemen `Table`/`DataItem` sebelum mengekstrak baris.

### 4.2 Ekstraksi, Normalisasi, Validasi, dan Deduplikasi
Modul `src/uia_capture.py` dan `src/validation.py` memetakan setiap baris UIA menjadi pasangan sisi `buyer` dan `seller`. Notasi ringkas Stockbit (`K`, `M`, `B`, `T`) dikonversi ke nilai numerik penuh, sedangkan tanda hubung (`-`) atau sel kosong tetap dipertahankan sebagai `NULL` (tidak pernah diubah menjadi `0`). Sebelum disimpan ke MySQL, sistem menghitung *fingerprint* **SHA-256 (`content_hash`)** dari kombinasi `emiten`, `source_trade_date`, `transaction_mode`, dan seluruh isi baris. Jika *hash* yang sama sudah berstatus `completed` di `capture_jobs`, penyimpanan dilewati secara otomatis untuk mencegah duplikasi.

### 4.3 Mode Capture Single Ticker & Antrean Batch Multi-Ticker
Pengguna dapat mengambil data melalui dua mode pada halaman **Broker Summary**:
1. **Single Ticker (1 Saham)**: Melakukan *Probe UIA*, mencocokkan pratinjau baris terhadap layar Stockbit, mencentang konfirmasi visual, lalu menyimpan ke MySQL.
2. **Batch Queue (Multi-Ticker)**: Pengguna memasukkan daftar beberapa ticker (mis. `BBCA, BBRI, BMRI, BBNI, TLKM`), lalu aplikasi menampilkan *progress bar* dan status per emiten (`Tersimpan Baru`, `Isi Sama / Duplikasi`, `Gagal`, atau `Dilewati`) secara terpandu.

### 4.4 Penyajian pada Dashboard Web 6 Halaman
Antarmuka Streamlit (`src/app.py`, `src/dashboard_service.py`, `src/ui_components.py`) menyajikan:
1. **Overview**: KPI utama (Jumlah Ticker, Record Broksum, Validitas UIA, Status Job), grafik aktivitas historis, tabel **Stocks Captured**, **Ringkasan 5 Tabel MySQL**, dan pencarian **Master Saham BEI**.
2. **Broker Summary**: Dropdown **Saved Capture**, 5 KPI cards (`Stock`, `Buy Value`, `Sell Value`, `Top Buyer`, `Top Seller`), **Diverging Butterfly Chart** (`Value`/`Lot`), tabel **Buyers & Sellers** berdampingan dengan pengurutan (`Value`, `Lot`, `Peringkat`), filter Side/Kode Broker/Net-Gross, serta tren historis.
3. **Orderbook**: Tampilan antrean *bid/offer* historis tersimpan dari MySQL.
4. **Capture History**: Status sesi & closing job, riwayat eksekusi job (`Sumber: UIA`, `Tanggal Sumber`, `Mode`), log diagnostik, dan pembersihan riwayat dengan konfirmasi eksplisit.
5. **Data Export**: Pratinjau dan unduh dataset Broker Summary maupun Orderbook ke **CSV** atau **Excel (.xlsx)**.
6. **Settings**: Pemeriksaan koneksi MySQL, kontrol UIA, dan konfigurasi diagnostik internal.

---

## 5. Hasil yang Dicapai

### 5.1 Jumlah Data
Berdasarkan hasil capture aktual pada basis data **`stockscope`** per **2 Desember 2026 pukul 20:01 WITA**, berikut rincian jumlah record yang tersimpan pada MySQL:

| No | Tabel | Jumlah Record | Keterangan |
|---:|---|---:|---|
| 1 | `capture_sessions` | 239 | Mencatat seluruh sesi capture (termasuk sesi UIA terbaru) |
| 2 | `capture_jobs` | 39 | 35 *completed*, 4 *failed* (termasuk 7 job UIA Broker Summary pada 5 emiten) |
| 3 | `broker_summary_snapshots` | 378 | **295 baris UIA (100% valid)** untuk emiten `BBCA`, `BBRI`, `BMRI`, `BBNI`, dan `TLKM`, ditambah 83 baris uji *legacy* |
| 4 | `orderbook_snapshots` | 381 | Data historis antrean *bid/offer* tersimpan |
| 5 | `ocr_audit_logs` | 1.062 | Log audit ekstraksi historis |
| | **Total Record** | **2.099** | Terverifikasi langsung pada MySQL Laragon |

Rincian **7 Job Capture UIA Broker Summary (100% Valid)**:

| Job ID | Emiten | Tanggal Bursa | Mode | Waktu Capture (WITA) | Buyer | Seller | Total Baris | Valid |
|---:|---|---|---|---:|---:|---:|---:|---:|
| 1379 | BBCA | 2026-12-01 | net | 2026-12-02 17:40:29 | 14 | 25 | 39 | 39 (100%) |
| 1380 | BBCA | 2026-12-02 | net | 2026-12-02 19:31:27 | 16 | 25 | 41 | 41 (100%) |
| 1381 | BBRI | 2026-12-02 | net | 2026-12-02 19:41:33 | 25 | 25 | 50 | 50 (100%) |
| 1382 | BMRI | 2026-12-02 | net | 2026-12-02 19:52:49 | 25 | 12 | 37 | 37 (100%) |
| 1383 | BBNI | 2026-12-02 | net | 2026-12-02 19:53:35 | 25 | 23 | 48 | 48 (100%) |
| 1384 | TLKM | 2026-12-02 | net | 2026-12-02 19:54:10 | 25 | 15 | 40 | 40 (100%) |
| 1385 | BBCA | 2026-12-02 | net | 2026-12-02 20:01:14 | 25 | 15 | 40 | 40 (100%) |

### 5.2 Waktu Eksekusi
Berdasarkan log durasi penyimpanan di tabel `capture_jobs` dan pengujian otomatis:

| Jenis Proses | Cakupan | Waktu Eksekusi | Catatan |
|---|---|---|---|
| Capture & Simpan UIA (1 Emiten) | 37–50 baris broker | ≤ 1,0 detik | Validasi + hash SHA-256 + commit MySQL |
| Batch Queue UIA (5 Emiten) | BBCA, BBRI, BMRI, BBNI, TLKM | ~1–2 menit (terpandu) | Termasuk perpindahan ticker manual oleh pengguna |
| Pengujian Regresi (`pytest`) | 47 test case (8 modul) | 2,78 – 7,08 detik | 47/47 *passed* tanpa error |

### 5.3 Contoh Data Hasil

```
[SISIPKAN GAMBAR 5.1: Screenshot Halaman Overview StockScope (KPI, Validitas UIA 100%, Stocks Captured, dan Ringkasan Tabel MySQL)]
```
**Gambar 5.1 Tampilan Dashboard Overview StockScope**

```
[SISIPKAN GAMBAR 5.2: Screenshot Halaman Broker Summary (5 KPI Cards, Diverging Butterfly Chart, dan Tabel Buyers/Sellers BBCA)]
```
**Gambar 5.2 Contoh Data Broker Summary (`BBCA`) pada Dashboard StockScope**

```
[SISIPKAN GAMBAR 5.3: Screenshot Hasil Query SELECT tabel broker_summary_snapshots pada HeidiSQL / phpMyAdmin / SQLyog]
```
**Gambar 5.3 Verifikasi Data Broker Summary pada MySQL**

---

## 6. Kesimpulan dan Saran

### 6.1 Kesimpulan
Proyek **StockScope** berhasil membangun sistem pengambilan data pasar saham BEI dari Stockbit menggunakan metode **Windows UI Automation (UIA)** secara *read-only*, penyimpanan relasional 5 tabel pada **MySQL (Laragon)** dengan mekanisme deduplikasi **SHA-256**, serta dashboard analitik web **Streamlit**. Pengujian aktual berhasil menangkap **295 baris Broker Summary UIA dengan tingkat validitas 100%** lintas 5 emiten utama (`BBCA`, `BBRI`, `BMRI`, `BBNI`, `TLKM`) dengan waktu persistensi ≤ 1 detik per emiten, serta lulus 47 pengujian regresi otomatis.

### 6.2 Saran Pengembangan Selanjutnya
1. **Dukungan Pengambilan Orderbook via UIA**: Memperluas parser UIA agar dapat membaca antrean *bid/offer* secara langsung tanpa bergantung pada pipeline OCR lama.
2. **Penambahan Kolom Tipe Broker & Frekuensi**: Melengkapi master referensi kode broker BEI (Lokal/Asing/Pemerintah) pada tabel dimensi tersendiri apabila diperlukan analisis kategorisasi investor.
3. **Penjadwalan Otomatis Pasca-Penutupan Bursa**: Mengintegrasikan jadwal otomatis pada Windows Task Scheduler setelah jam penutupan bursa untuk memperbarui data harian secara rutin.
4. **Optimasi Ukuran Lingkungan Proyek**: Memisahkan dependensi OCR (*PaddlePaddle/PaddleOCR*) ke berkas `requirements-ocr.txt` opsional agar instalasi produksi berbasis UIA tetap ringan.
