# StockScope

StockScope adalah dashboard data warehouse untuk **Broker Summary Stockbit**.
Data dibaca melalui Windows UI Automation (UIA), dinormalisasi, divalidasi, lalu
disimpan ke MySQL. Dashboard Streamlit menampilkan data tersimpan, status
capture, tabel buyer/seller, dan visualisasi ringkas.

## Metode dan batasan

```mermaid
flowchart LR
    A[Pengguna membuka Broker Summary Stockbit] --> B[Windows UI Automation]
    B --> C[Validasi struktur dan pemetaan kolom]
    C --> D[Normalisasi K/M/B dan validasi data]
    D --> E[(MySQL / Laragon)]
    E --> F[Dashboard Streamlit]
```

- Tidak menggunakan OCR, Chrome DevTools Protocol, Playwright, WebSocket,
  network interception, atau endpoint internal Stockbit.
- StockScope tidak mengirim klik, keyboard, atau navigasi tanggal ke Stockbit.
  Pengguna sendiri yang membuka ticker, tanggal, dan panel Broker Summary.
- Nilai kosong, nol, dan kolom yang tidak terbaca dibedakan. Nilai kosong tidak
  pernah diubah menjadi nol.
- Capture identik untuk ticker, tanggal sumber, mode transaksi, dan isi tabel
  yang sama akan dilewati agar tidak membuat duplikasi.

## Prasyarat

- Windows 10/11 (UIA hanya tersedia pada desktop Windows interaktif).
- Python 3.12 dan virtual environment `.venv312`.
- MySQL aktif melalui Laragon atau server MySQL lokal.
- Google Chrome atau Microsoft Edge dengan Stockbit sudah login.

## Instalasi pertama kali

1. Buka PowerShell pada folder proyek.

   ```powershell
   cd "C:\Users\Evan Danendra\Documents\SEMESTER 3\PANGKALAN DATA\StockScope"
   ```

2. Aktifkan environment dan pasang dependensi.

   ```powershell
   .\.venv312\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

3. Buat `.env` dari contoh jika belum ada.

   ```powershell
   Copy-Item .env.example .env
   ```

4. Sesuaikan koneksi database pada `.env`.

   ```ini
   DB_HOST=localhost
   DB_PORT=3306
   DB_NAME=stockscope
   DB_USER=root
   DB_PASSWORD=
   TIMEZONE=Asia/Makassar
   ```

   Jangan menyimpan kredensial Stockbit, cookie, token, atau password browser di
   file ini.

5. Nyalakan MySQL dari Laragon, lalu inisialisasi database.

   ```powershell
   python scripts/init_db.py
   ```

   Perintah ini aman dijalankan ulang. Pada instalasi lama, kolom metadata UIA
   (`source_method`, `source_trade_date`, `transaction_mode`, dan `content_hash`)
   akan ditambahkan tanpa menghapus data atau tabel lama.

## Menjalankan dashboard

Jalankan:

```powershell
.\.venv312\Scripts\python.exe -m streamlit run src/app.py
```

Buka alamat yang tampil di terminal, biasanya <http://localhost:8501>.
Biarkan StockScope dan Stockbit berada pada **jendela browser terpisah**.

## Capture Broker Summary satu ticker

1. Di Stockbit, login seperti biasa dan buka ticker yang diinginkan.
2. Buka **Broker Analysis > Stock Activity > Broker Summary**.
3. Atur tanggal sumber dan mode `Net`/`Gross` langsung di Stockbit. Untuk data
   historis, lakukan langkah ini satu tanggal per satu waktu; StockScope tidak
   mengubah tanggal secara otomatis.
4. Di StockScope, buka halaman **Settings**.
5. Pada bagian **Koneksi UIA Stockbit**, isi ticker, tanggal data yang sedang
   tampil di Stockbit, dan mode transaksi sumber.
6. Tekan **Test Connection**. Pastikan jendela Stockbit dan Broker Summary
   terdeteksi, baris UIA lebih dari 0, serta statusnya
   `STRUCTURE_VALID__DISPLAY_COMPARISON_REQUIRED`.
7. Bandingkan beberapa baris UIA yang ditampilkan dengan tabel Stockbit.
   Setelah cocok, centang konfirmasi perbandingan visual lalu tekan
   **Capture & Simpan UIA 1 Ticker**.
8. Aplikasi menyimpan data valid ke MySQL dan menampilkan jumlah record valid,
   record yang perlu review, atau informasi bila snapshot identik sudah ada.

Hasil capture dapat diperiksa pada:

- **Broker Summary**: filter ticker, rentang tanggal, waktu snapshot, side, dan
  kode broker; tabel dapat diurutkan dari header kolom Streamlit.
- **Capture History**: status job, sumber `UIA`, tanggal sumber, mode transaksi,
  dan durasi penyimpanan.
- **Data Export**: ekspor query warehouse ke CSV atau Excel.

## Pengujian

Jalankan seluruh pengujian:

```powershell
.\.venv312\Scripts\python.exe -m pytest -q
```

Untuk menguji akses UIA langsung terhadap jendela Stockbit yang terbuka:

```powershell
.\.venv312\Scripts\python.exe tests\test_uia_broksum.py
```

Laporan diagnostik ditulis ke `captures/uia_poc_report.json`. Keberhasilan UIA
menunjukkan struktur dapat dibaca, bukan pengganti perbandingan visual oleh
pengguna sebelum data disimpan.

## Troubleshooting

| Gejala | Tindakan |
|---|---|
| Jendela Stockbit tidak ditemukan | Buka Stockbit pada jendela Chrome/Edge lain dan pastikan judulnya memuat Stockbit. |
| Broker Summary tidak terdeteksi | Buka panel Broker Summary lalu tekan **Test Connection** lagi. |
| Baris UIA = 0 | Tunggu tabel selesai dimuat, pastikan tab Stockbit yang benar aktif, lalu ulangi probe. |
| Database offline | Nyalakan MySQL pada Laragon, cek nilai `DB_*` di `.env`, lalu gunakan **Test Database Connection** di Settings. |
| Snapshot tidak tersimpan ulang | Ini normal bila isi snapshot, ticker, tanggal sumber, dan mode transaksi sama; duplikasi memang dicegah. |

## Catatan penggunaan data

Data adalah snapshot tampilan pada waktu capture, bukan data tick-by-tick,
rekomendasi investasi, atau prediksi harga. Pastikan pengguna memiliki akses
yang sah ke Stockbit dan mematuhi ketentuan layanan yang berlaku.
