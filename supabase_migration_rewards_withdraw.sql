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
    if p_amount < 10000 or p_amount > 100000 then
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
