# RyzzCuan Bot

Telegram marketplace microwork bot berbasis Python 3.11, `python-telegram-bot` 20.7, dan Supabase PostgreSQL.

## Fitur

- Wajib bergabung dengan 1 grup dan 2 channel sebelum akun aktif.
- Referral Rp800 untuk setiap referral yang berhasil diaktifkan; pengumuman dikirim ke channel info.
- Leaderboard referral harian: minimal 10 referral per hari; hadiah 3 besar Rp5.000, Rp3.000, dan Rp1.500.
- Menu akun menampilkan jumlah referral, komisi diterima, dan tugas yang disetujui.
- Tugas promosi tetap, request tugas, upload bukti, dan pemeriksaan admin.
- Deposit QRIS dengan bukti dan persetujuan admin.
- Penarikan minimal Rp15.000 dengan persetujuan admin.
- Kode penukaran yang dibuat admin.
- Notifikasi operasional ke channel info.

## Deploy ke Railway

1. Hubungkan repository GitHub ini ke Railway.
2. Gunakan branch `main untuk deployment produksi.
3. Railway akan memasang dependensi dari `requirements.txt`; perintah worker ada di `Procfile`.
4. Pastikan service dijalankan sebagai worker/background service karena bot memakai Telegram long polling.
5. Isi environment variables sesuai tabel di bawah.
6. Jalankan migrasi SQL di Supabase sebelum bot versi baru dijalankan.
7. Setelah deploy, periksa Railway Deploy Logs dan pastikan log `RyzzCuan Bot starting` muncul tanpa traceback.

## Environment variables

| Variable | Keterangan |
|---|---|
| `BOT_TOKEN` | Token bot Telegram yang aktif dan sudah dirotasi jika pernah bocor |
| `SUPABASE_URL` | URL project Supabase |
| `SUPABASE_KEY` | Service-role key Supabase; simpan sebagai secret, jangan commit ke Git |
| `ADMIN_ID` | Telegram user ID admin |
| `OWNER_ID` | Telegram user ID pemilik |
| `FIXED_TASK_ADMIN_ID` | Telegram user ID admin pemeriksa tugas tetap dan withdraw |
| `GROUP_ID` | ID grup wajib (biasanya format `-100...`) |
| `GROUP_LINK` | Link undangan grup, default `https://t.me/marketplaceryzz` |
| `CHANNEL_ID` | ID/username channel wajib pertama, default `@testimonyryzz` |
| `CHANNEL_LINK` | Link channel wajib pertama |
| `CHANNEL2_ID` | ID/username channel wajib kedua, default `@inpocuanryzz` |
| `CHANNEL2_LINK` | Link channel wajib kedua |
| `PROMO_CHANNEL_ID` | Channel info untuk pengumuman dan promosi, default `@inpocuanryzz` |
| `BOT_USERNAME` | Username bot tanpa @, default `ryzzcuan_bot` |
| `OWNER_QRIS_PHOTO` | Path gambar QRIS, default `qris.webp` |
| `MIN_WITHDRAW` | Minimal penarikan; aplikasi memaksa minimal Rp15.000 |
| `MAX_WITHDRAW` | Maksimal penarikan per transaksi |
| `MIN_DEPOSIT` | Minimal deposit |
| `MAX_DEPOSIT` | Maksimal deposit |
| `FEE_PERSEN` | Persentase biaya tugas |
| `TASK_DEFAULT_REWARD` | Reward default tugas baru |
| `TASK_DEFAULT_QUOTA` | Kuota default tugas baru |
| `CONTACT_ADMIN` | Kontak admin yang ditampilkan di menu Tentang |
| `TIMEZONE` | Zona waktu, default `Asia/Jakarta` |

Jangan menaruh token bot, service-role key, atau data pembayaran ke repository.

## Pengaturan Telegram wajib

- Bot harus menjadi admin di grup dan kedua channel agar pemeriksaan keanggotaan dapat bekerja.
- Bot harus memiliki izin mengirim pesan ke channel info.
- Admin harus membuka bot dan menekan `/start` agar bot dapat mengirim notifikasi pribadi.
- Pastikan `GROUP_ID`, `CHANNEL_ID`, dan `CHANNEL2_ID` mengarah ke tiga chat berbeda.
- Pastikan QRIS yang dipasang adalah QRIS penerima dana yang benar.

## Migrasi Supabase

Jalankan seluruh isi `supabase_migration_rewards_withdraw.sql` melalui Supabase SQL Editor sebelum menjalankan versi baru. Periksa hasil query dan pastikan semua fungsi, trigger, tabel, serta kolom berhasil dibuat.

Jangan jalankan migrasi pada database produksi tanpa backup. Migrasi mengubah fungsi pembayaran referral, leaderboard, penarikan, dan tugas tetap.

## Pemeriksaan setelah deploy

1. Tes /start dengan akun yang belum join; pastikan bot meminta join 1 grup dan 2 channel.
2. Tes akun yang sudah join ketiganya; pastikan akun aktif.
3. Tes referral dari link undangan dan pastikan komisi serta pengumuman channel hanya terjadi satu kali.
4. Tes pengiriman bukti tugas, deposit, dan penarikan; pastikan admin menerima tombol pemeriksaan.
5. Tes penolakan withdraw dan pastikan saldo dikembalikan.
6. Tes leaderboard pada hari uji dengan data yang memenuhi syarat.
7. Periksa Railway logs dan Supabase logs.

## Menjalankan lokal

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```
