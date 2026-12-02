-- RyzzCuan feature migration
-- Run this once in Supabase SQL Editor before deploying the updated bot.

alter table public.tasks
    add column if not exists is_free boolean not null default false;

alter table public.transactions
    add column if not exists metode_penarikan text;

create table if not exists public.reward_codes (
    kode text primary key,
    nominal bigint not null check (nominal > 0),
    max_pakai integer not null check (max_pakai > 0),
    terpakai integer not null default 0 check (terpakai >= 0),
    expired_at timestamptz not null,
    dibuat_oleh bigint references public.users(id),
    created_at timestamptz not null default now()
);

create table if not exists public.reward_code_claims (
    id uuid primary key default gen_random_uuid(),
    kode text not null references public.reward_codes(kode),
    user_id bigint not null references public.users(id),
    nominal bigint not null,
    created_at timestamptz not null default now(),
    unique (kode, user_id)
);

create index if not exists idx_reward_codes_expiry
    on public.reward_codes(expired_at);

create or replace function public.claim_reward_code(p_user_id bigint, p_code text)
returns bigint
language plpgsql
security definer
set search_path = public
as $$
declare
    v_code reward_codes%rowtype;
begin
    select * into v_code
    from reward_codes
    where kode = upper(trim(p_code))
    for update;

    if not found then
        raise exception 'Kode penukaran tidak ditemukan';
    end if;
    if v_code.expired_at <= now() then
        raise exception 'Kode penukaran sudah kedaluwarsa';
    end if;
    if v_code.terpakai >= v_code.max_pakai then
        raise exception 'Kuota kode penukaran sudah habis';
    end if;
    if exists (
        select 1 from reward_code_claims
        where kode = v_code.kode and user_id = p_user_id
    ) then
        raise exception 'Kode ini sudah pernah kamu gunakan';
    end if;

    insert into reward_code_claims(kode, user_id, nominal)
    values (v_code.kode, p_user_id, v_code.nominal);

    update reward_codes
    set terpakai = terpakai + 1
    where kode = v_code.kode;

    update users
    set saldo = saldo + v_code.nominal
    where id = p_user_id;
    if not found then
        raise exception 'User tidak ditemukan';
    end if;

    insert into transactions(user_id, jenis, jumlah, keterangan, status)
    values (p_user_id, 'reward_code', v_code.nominal,
            'Penukaran kode ' || v_code.kode, 'approved');

    return v_code.nominal;
end;
$$;

create or replace function public.create_withdraw_v2(
    p_user_id bigint,
    p_amount bigint,
    p_nomor text,
    p_method text
)
returns uuid
language plpgsql
security definer
set search_path = public
as $$
declare
    v_id uuid;
    v_method text := upper(trim(p_method));
    v_number text := regexp_replace(coalesce(p_nomor, ''), '\s+', '', 'g');
begin
    if p_amount < 15000 or p_amount > 100000 then
        raise exception 'Nominal withdraw di luar batas';
    end if;

    if v_method not in ('DANA', 'GOPAY', 'OVO', 'SEABANK') then
        raise exception 'Metode penarikan tidak valid';
    end if;

    if v_method = 'SEABANK' then
        if v_number !~ '^[0-9]{10,16}$' then
            raise exception 'Nomor rekening SeaBank tidak valid';
        end if;
    else
        if v_number !~ '^08[0-9]{8,11}$' then
            raise exception 'Nomor e-wallet tidak valid';
        end if;
    end if;

    if exists (
        select 1 from transactions
        where user_id = p_user_id and jenis = 'withdraw' and status = 'pending'
    ) then
        raise exception 'Masih ada withdraw pending';
    end if;

    update users
    set saldo = saldo - p_amount
    where id = p_user_id and saldo >= p_amount;
    if not found then
        raise exception 'Saldo tidak cukup';
    end if;

    insert into transactions(
        user_id, jenis, jumlah, nomor_dana, metode_penarikan, keterangan, status
    )
    values (
        p_user_id, 'withdraw', p_amount, v_number, v_method,
        'Penarikan ke ' || v_method, 'pending'
    )
    returning id into v_id;

    return v_id;
end;
$$;

revoke all on function public.claim_reward_code(bigint, text) from public, anon, authenticated;
revoke all on function public.create_withdraw_v2(bigint, bigint, text, text) from public, anon, authenticated;
grant execute on function public.claim_reward_code(bigint, text) to service_role;
grant execute on function public.create_withdraw_v2(bigint, bigint, text, text) to service_role;


alter table public.users add column if not exists total_earning bigint not null default 0;

-- Tugas tetap dengan reward acak Rp400-Rp600 dan verifikasi admin.
create table if not exists public.fixed_task_submissions (
    id uuid primary key default gen_random_uuid(),
    task_key text not null,
    user_id bigint not null references public.users(id),
    reward bigint not null check (reward between 400 and 600),
    photo_file_id text not null,
    proof_text text,
    status text not null default 'pending'
        check (status in ('pending', 'approved', 'rejected')),
    reviewed_by bigint,
    reviewed_at timestamptz,
    rejection_reason text,
    created_at timestamptz not null default now(),
    unique (task_key, user_id)
);

create index if not exists idx_fixed_task_submissions_user
    on public.fixed_task_submissions(user_id, status);

create or replace function public.submit_fixed_task(
    p_task_key text,
    p_user_id bigint,
    p_reward bigint,
    p_photo text,
    p_text text default ''
)
returns uuid
language plpgsql
security definer
set search_path = public
as $$
declare
    v_id uuid;
    v_status text;
begin
    if p_task_key not in (
        'tiktok_follow', 'instagram_follow', 'telegram_group',
        'telegram_testimony', 'telegram_infocuan'
    ) then
        raise exception 'Tugas tetap tidak dikenal';
    end if;
    if p_reward < 400 or p_reward > 600 then
        raise exception 'Reward tugas tidak valid';
    end if;
    if coalesce(trim(p_photo), '') = '' then
        raise exception 'Screenshot bukti wajib dikirim';
    end if;

    select status into v_status
    from fixed_task_submissions
    where task_key = p_task_key and user_id = p_user_id
    for update;

    if found and v_status <> 'rejected' then
        raise exception 'Kamu sudah mengirim bukti untuk tugas ini';
    end if;

    if found then
        update fixed_task_submissions
        set reward = p_reward, photo_file_id = p_photo, proof_text = p_text,
            status = 'pending', reviewed_by = null, reviewed_at = null,
            rejection_reason = null, created_at = now()
        where task_key = p_task_key and user_id = p_user_id
        returning id into v_id;
    else
        insert into fixed_task_submissions(task_key, user_id, reward, photo_file_id, proof_text)
        values (p_task_key, p_user_id, p_reward, p_photo, p_text)
        returning id into v_id;
    end if;
    return v_id;
end;
$$;

create or replace function public.review_fixed_task_submission(
    p_submission_id uuid,
    p_status text,
    p_reviewer_id bigint,
    p_reason text default null
)
returns bigint
language plpgsql
security definer
set search_path = public
as $$
declare
    v_sub fixed_task_submissions%rowtype;
begin
    if p_status not in ('approved', 'rejected') then
        raise exception 'Status verifikasi tidak valid';
    end if;

    select * into v_sub
    from fixed_task_submissions
    where id = p_submission_id
    for update;

    if not found then
        raise exception 'Bukti tugas tidak ditemukan';
    end if;
    if v_sub.status <> 'pending' then
        raise exception 'Bukti ini sudah diproses';
    end if;

    if p_status = 'approved' then
        update users
        set saldo = coalesce(saldo, 0) + v_sub.reward,
            total_earning = coalesce(total_earning, 0) + v_sub.reward
        where id = v_sub.user_id;
        if not found then
            raise exception 'Akun pengguna tidak ditemukan';
        end if;
        insert into transactions(user_id, jenis, jumlah, keterangan, status)
        values (
            v_sub.user_id, 'fixed_task_reward', v_sub.reward,
            'Reward tugas tetap ' || v_sub.task_key, 'approved'
        );
    end if;

    update fixed_task_submissions
    set status = p_status,
        reviewed_by = p_reviewer_id,
        reviewed_at = now(),
        rejection_reason = case when p_status = 'rejected' then coalesce(p_reason, 'Bukti belum sesuai') else null end
    where id = p_submission_id;

    return case when p_status = 'approved' then v_sub.reward else 0 end;
end;
$$;

revoke all on function public.submit_fixed_task(text, bigint, bigint, text, text) from public, anon, authenticated;
revoke all on function public.review_fixed_task_submission(uuid, text, bigint, text) from public, anon, authenticated;
grant execute on function public.submit_fixed_task(text, bigint, bigint, text, text) to service_role;
grant execute on function public.review_fixed_task_submission(uuid, text, bigint, text) to service_role;


-- Deposit QRIS: hapus transaksi yang tidak dibayar setelah 15 menit.
alter table public.transactions
    add column if not exists qris_message_id bigint;

-- Bonus leaderboard referral harian: masing-masing peringkat 1-3 menerima Rp5.000.
create table if not exists public.daily_referral_leaderboard_rewards (
    id uuid primary key default gen_random_uuid(),
    reward_date date not null,
    user_id bigint not null references public.users(id),
    referral_count integer not null,
    rank_position integer not null check (rank_position between 1 and 3),
    reward_amount bigint not null default 5000,
    created_at timestamptz not null default now(),
    unique (reward_date, user_id),
    unique (reward_date, rank_position)
);

create or replace function public.award_daily_referral_leaderboard(p_day date)
returns integer
language plpgsql
security definer
set search_path = public
as $$
declare
    v_awarded integer := 0;
begin
    with counts as (
        select referrer_id as user_id, count(*)::integer as referral_count
        from referrals
        where created_at >= (p_day::timestamp at time zone 'Asia/Jakarta')
          and created_at < ((p_day + 1)::timestamp at time zone 'Asia/Jakarta')
        group by referrer_id
    ),
    ranked as (
        select user_id, referral_count,
               row_number() over (order by referral_count desc, user_id asc)::integer as rank_position
        from counts
        where referral_count > 0
    ),
    inserted as (
        insert into daily_referral_leaderboard_rewards
            (reward_date, user_id, referral_count, rank_position, reward_amount)
        select p_day, user_id, referral_count, rank_position, 5000
        from ranked
        where rank_position <= 3
        on conflict do nothing
        returning user_id, reward_amount, rank_position
    ),
    credited as (
        update users u
        set saldo = coalesce(u.saldo, 0) + i.reward_amount
        from inserted i
        where u.id = i.user_id
        returning u.id, i.reward_amount, i.rank_position
    )
    insert into transactions(user_id, jenis, jumlah, keterangan, status)
    select id, 'daily_referral_bonus', reward_amount,
           'Bonus leaderboard referral harian peringkat ' || rank_position || ' tanggal ' || p_day,
           'approved'
    from credited;

    get diagnostics v_awarded = row_count;
    return v_awarded;
end;
$$;

revoke all on function public.award_daily_referral_leaderboard(date) from public, anon, authenticated;
grant execute on function public.award_daily_referral_leaderboard(date) to service_role;


-- Komisi referral baru menjadi Rp800. Perbarui referral yang masih menunggu.
update public.referrals
set komisi = 800
where status = 'pending';

-- Backfill akun lama yang sudah memiliki referral_by tetapi belum tercatat di referrals.
insert into public.referrals(referrer_id, referred_id, komisi, status, created_at)
select u.referral_by, u.id, 800, 'pending', coalesce(u.created_at, now())
from public.users u
where u.referral_by is not null
  and u.referral_by <> u.id
  and not exists (
      select 1 from public.referrals r where r.referred_id = u.id
  );

-- Buat catatan referral otomatis ketika akun baru dibuat dari link ref_...
create or replace function public.create_referral_for_new_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
    if new.referral_by is not null and new.referral_by <> new.id then
        insert into public.referrals(referrer_id, referred_id, komisi, status)
        select new.referral_by, new.id, 800, 'pending'
        where not exists (
            select 1 from public.referrals r where r.referred_id = new.id
        );
    end if;
    return new;
end;
$$;

drop trigger if exists trg_create_referral_for_new_user on public.users;
create trigger trg_create_referral_for_new_user
after insert on public.users
for each row execute function public.create_referral_for_new_user();

-- Peringkat dihitung hanya dari peserta dengan minimal 10 referral.
-- Peserta di bawah 10 tetap terlihat di leaderboard bot, tetapi tidak mendapat hadiah.
create or replace function public.award_daily_referral_leaderboard(p_day date)
returns integer
language plpgsql
security definer
set search_path = public
as $$
declare
    v_awarded integer := 0;
begin
    with counts as (
        select referrer_id as user_id, count(*)::integer as referral_count
        from public.referrals
        where created_at >= (p_day::timestamp at time zone 'Asia/Jakarta')
          and created_at < ((p_day + 1)::timestamp at time zone 'Asia/Jakarta')
        group by referrer_id
    ),
    ranked as (
        select user_id, referral_count,
               row_number() over (order by referral_count desc, user_id asc)::integer as rank_position
        from counts
        where referral_count >= 10
    ),
    inserted as (
        insert into public.daily_referral_leaderboard_rewards
            (reward_date, user_id, referral_count, rank_position, reward_amount)
        select p_day, user_id, referral_count, rank_position,
               case rank_position when 1 then 5000 when 2 then 3000 when 3 then 1500 end
        from ranked
        where rank_position <= 3
        on conflict do nothing
        returning user_id, reward_amount, rank_position
    ),
    credited as (
        update public.users u
        set saldo = coalesce(u.saldo, 0) + i.reward_amount
        from inserted i
        where u.id = i.user_id
        returning u.id, i.reward_amount, i.rank_position
    )
    insert into public.transactions(user_id, jenis, jumlah, keterangan, status)
    select id, 'daily_referral_bonus', reward_amount,
           'Bonus leaderboard referral harian peringkat ' || rank_position || ' tanggal ' || p_day,
           'approved'
    from credited;

    get diagnostics v_awarded = row_count;
    return v_awarded;
end;
$$;

revoke all on function public.create_referral_for_new_user() from public, anon, authenticated;
revoke all on function public.award_daily_referral_leaderboard(date) from public, anon, authenticated;
grant execute on function public.award_daily_referral_leaderboard(date) to service_role;

-- Pengaturan aktif/nonaktif tugas tetap yang dapat diubah admin dari Telegram.
create table if not exists public.bot_settings (
    key text primary key,
    value text not null
);

insert into public.bot_settings(key, value)
values ('fixed_tasks_enabled', 'true')
on conflict (key) do nothing;
