-- Hapus seluruh sisa tabel dan RPC Mini Game Dadu.
-- Tidak menyentuh tabel utama users, tasks, submissions, transactions, referrals, atau vouchers.
drop function if exists public.dice_credit_play(bigint, bigint, boolean);
drop function if exists public.dice_credit_get(bigint);
drop function if exists public.record_dice_game(bigint, boolean);
drop table if exists public.dice_game_wallets;
drop table if exists public.dice_game_stats;
