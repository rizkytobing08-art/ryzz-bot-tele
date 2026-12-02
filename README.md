# RyzzCuan Bot

Bot marketplace task-to-earn Telegram menggunakan Python 3.11+, python-telegram-bot 20.7 dan Supabase PostgreSQL.

## Fitur yang tersedia
- Join gate Group + Channel saat /start dan pemeriksaan ulang harian.
- Menu reply keyboard, daftar tugas, buat tugas berbayar dengan pajak, submission foto.
- Deposit QRIS dengan bukti foto diteruskan ke Owner dan approval.
- Withdraw DANA dengan batas nominal dan saldo dikunci saat pengajuan.
- Review submission, dompet, riwayat, referral dasar, voucher, panel admin.
- Saldo dan transaksi diproses melalui RPC PostgreSQL agar operasi penting atomik.

## Catatan penting sebelum produksi
1. SQL membuat RLS aktif tanpa policy publik. Gunakan `SUPABASE_SERVICE_ROLE_KEY` hanya pada server Koyeb. Jangan gunakan Anon Key untuk akses backend penuh dan jangan menonaktifkan RLS untuk seluruh tabel.
2. Bot harus menjadi admin di Group dan Channel agar `get_chat_member` dapat memeriksa status anggota. Isi ID numerik, biasanya diawali `-100`.
3. QRIS pada file `qris.webp` adalah aset pembayaran yang Anda unggah. Pastikan QRIS tersebut milik penerima dana yang benar sebelum menerima deposit.
4. Pemeriksaan otomatis keanggotaan hanya bisa diandalkan untuk Group/Channel tempat bot memiliki akses admin. Verifikasi join grup target dari link arbitrary, cek stay 3 hari, clawback referral 7 hari, leaderboard mingguan, withdraw pending referral terpisah, reject ulang submission satu kali, dan pemakaian voucher otomatis saat checkout memerlukan integrasi tambahan sebelum digunakan untuk uang sungguhan. Jangan mengiklankan fitur-fitur itu sebagai aktif pada build ini.
5. Bot menerima bukti tugas dan meneruskannya ke pemilik tugas. Deposit dan withdraw diteruskan ke `OWNER_ID`.
6. Pastikan kebijakan refund, bukti palsu, dispute, dan pencatatan keuangan diuji di lingkungan staging.

## 1. Buat project Supabase
1. Buka https://supabase.com lalu login.
2. Pilih **New Project**, isi nama dan password database.
3. Setelah project siap, buka **Project Settings → API**.
4. Salin **Project URL** dan **service_role key** untuk ENV server. Jangan bagikan service role key dan jangan taruh di GitHub.
5. Buka **SQL Editor → New query**, paste seluruh isi `supabase.sql`, lalu tekan **Run**.

Anon Key boleh digunakan untuk aplikasi client dengan RLS policy yang sesuai, tetapi bot server ini membutuhkan service role agar operasi database berjalan tanpa membuka tabel ke publik.

## 2. Siapkan Telegram
1. Buat bot melalui @BotFather dan salin token.
2. Tambahkan bot sebagai **Administrator** di `@marketplaceryzz` dan `@testimonyryzz`.
3. Beri izin yang diperlukan untuk membaca anggota dan mengirim pesan.
4. Untuk mendapatkan ID, forward pesan dari grup/channel ke @userinfobot atau gunakan bot ID checker. Simpan ID numerik di `GROUP_ID` dan `CHANNEL_ID` (channel/group umumnya `-100...`).
5. Pastikan channel memiliki bot sebagai admin. Channel private perlu ID numerik yang benar.
6. Set `OWNER_ID` ke Telegram user ID pemilik bot. `ADMIN_ID` untuk admin tambahan.

## 3. Deploy ke Koyeb
1. Upload folder ini ke repository GitHub (termasuk `supabase.sql`, jangan pernah upload `.env`).
2. Buka https://app.koyeb.com → Create App → Deploy from GitHub.
3. Pilih repository dan branch.
4. Build command: `pip install -r requirements.txt`
5. Run command: `python main.py`
6. Pilih service type Worker/Background Worker bila tersedia.
7. Masukkan semua ENV di bawah, lalu deploy.
8. Buka Logs dan pastikan ada `RyzzCuan Bot starting`.

## 4. ENV Koyeb
Isi satu per satu pada Environment Variables:

| Key | Keterangan |
|---|---|
| BOT_TOKEN | Token BotFather |
| SUPABASE_URL | Project URL Supabase |
| SUPABASE_SERVICE_ROLE_KEY | Service role key (rahasia, server-side saja) |
| ADMIN_ID | Telegram ID admin |
| OWNER_ID | Telegram ID penerima bukti & notifikasi |
| GROUP_ID | ID numerik group utama |
| CHANNEL_ID | ID numerik channel utama |
| GROUP_LINK | https://t.me/marketplaceryzz |
| CHANNEL_LINK | https://t.me/testimonyryzz |
| OWNER_QRIS_PHOTO | `qris.webp` (file QRIS di repository) atau path file |
| OWNER_DANA_NUMBER | Nomor DANA penerima |
| FEE_PERSEN | 5 |
| MIN_WITHDRAW | 10000 |
| MAX_WITHDRAW | 100000 |
| MIN_DEPOSIT | 1000 |
| MAX_DEPOSIT | 100000 |
| KOMISI_REFERRAL | 600 |
| CONTACT_ADMIN | Username kontak admin |

## 5. QRIS
Gambar QRIS yang diberikan disimpan sebagai `qris.webp`. Pastikan QR dapat dipindai dan rekening tujuan benar. Untuk mengganti QR, ganti file tersebut dengan nama yang sama atau set `OWNER_QRIS_PHOTO` ke lokasi file yang tersedia pada image/container.

## 6. Jalankan lokal
```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
cp .env.example .env
python main.py
```

## 7. Uji sebelum produksi
- Uji join/left group dan channel dengan akun test.
- Uji saldo tidak cukup, dua withdraw bersamaan, dua deposit pending, dan transaksi ditolak.
- Uji foto bukti rusak, file bukan foto, username kosong, dan link invalid.
- Lakukan transaksi nominal kecil terlebih dahulu.
- Gunakan akun dan QRIS yang Anda kendalikan. Jangan gunakan saldo nyata sampai seluruh alur bisnis dan rekonsiliasi diuji.
