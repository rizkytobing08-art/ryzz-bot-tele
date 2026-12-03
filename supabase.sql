create extension if not exists pgcrypto;

create table if not exists public.users (
 id bigint primary key, username text, first_name text, saldo bigint not null default 0,
 total_earning bigint not null default 0, referral_by bigint references public.users(id),
 is_banned boolean not null default false, is_verified_join boolean not null default false,
 created_at timestamptz not null default now()
);
create table if not exists public.tasks (
 id uuid primary key default gen_random_uuid(), owner_id bigint not null references public.users(id),
 platform text not null, jenis_tugas text not null, title text not null, link text not null,
 cara text not null, bukti_perlu text not null, harga int not null check(harga>=200),
 kuota int not null check(kuota>=4), sisa_kuota int not null, status text not null default 'active',
 created_at timestamptz not null default now()
);
create table if not exists public.submissions (
 id uuid primary key default gen_random_uuid(), task_id uuid not null references public.tasks(id),
 user_id bigint not null references public.users(id), bukti_foto text, bukti_text text,
 status text not null default 'pending', reject_reason text, created_at timestamptz not null default now(),
 unique(task_id,user_id)
);
create table if not exists public.transactions (
 id uuid primary key default gen_random_uuid(), user_id bigint not null references public.users(id),
 jenis text not null, jumlah bigint not null, keterangan text, nomor_dana text, bukti_foto text,
 status text not null default 'pending', created_at timestamptz not null default now()
);
create table if not exists public.referrals (
 id uuid primary key default gen_random_uuid(), referrer_id bigint not null references public.users(id),
 referred_id bigint not null unique references public.users(id), komisi int not null default 1500,
 status text not null default 'pending', group_joined boolean default false,
 channel_joined boolean default false, created_at timestamptz not null default now()
);
create table if not exists public.vouchers (
 kode text primary key, nominal_diskon int not null, tipe text not null default 'potongan',
 max_pakai int not null, terpakai int not null default 0, expired_at timestamptz not null,
 dibuat_oleh bigint
);
create table if not exists public.user_vouchers (
 id uuid primary key default gen_random_uuid(), user_id bigint not null references public.users(id),
 kode_voucher text not null references public.vouchers(kode), status text not null default 'aktif',
 unique(user_id,kode_voucher)
);

create index if not exists idx_tasks_active on public.tasks(status,sisa_kuota);
create index if not exists idx_transactions_pending on public.transactions(jenis,status);
create index if not exists idx_submissions_pending on public.submissions(task_id,status);

-- RLS tetap aktif. Client anon tidak diberi policy; hanya backend dengan service role
-- yang boleh mengakses tabel. Jangan pernah masukkan service role key ke aplikasi client.
alter table public.users enable row level security;
alter table public.tasks enable row level security;
alter table public.submissions enable row level security;
alter table public.transactions enable row level security;
alter table public.referrals enable row level security;
alter table public.vouchers enable row level security;
alter table public.user_vouchers enable row level security;

create or replace function public.wallet_add(p_user_id bigint,p_amount bigint,p_earning boolean default false)
returns bigint language plpgsql security definer set search_path=public as $$
declare v bigint;
begin
 if p_amount<0 then raise exception 'amount invalid'; end if;
 update users set saldo=saldo+p_amount,
 total_earning=total_earning+case when p_earning then p_amount else 0 end
 where id=p_user_id returning saldo into v;
 if not found then raise exception 'user not found'; end if;
 return v;
end $$;

create or replace function public.wallet_subtract(p_user_id bigint,p_amount bigint)
returns bigint language plpgsql security definer set search_path=public as $
declare v bigint;
begin
 if p_amount<=0 then raise exception 'amount invalid'; end if;
 update users set saldo=saldo-p_amount where id=p_user_id and saldo>=p_amount returning saldo into v;
 if not found then raise exception 'saldo tidak cukup'; end if;
 return v;
end $;

create or replace function public.admin_deduct_wallet(
 p_user_id bigint,
 p_amount bigint,
 p_admin_id bigint
) returns bigint
language plpgsql
security definer
set search_path=public
as $
declare
 v_saldo bigint;
begin
 if p_user_id<=0 or p_admin_id<=0 or p_amount<=0 then
   raise exception 'parameter tidak valid';
 end if;

 update public.users
 set saldo=saldo-p_amount
 where id=p_user_id and saldo>=p_amount
 returning saldo into v_saldo;

 if not found then
   if not exists (select 1 from public.users where id=p_user_id) then
     raise exception 'user not found';
   end if;
   raise exception 'saldo tidak cukup';
 end if;

 insert into public.transactions(user_id,jenis,jumlah,keterangan,status)
 values (
   p_user_id,
   'admin_deduction',
   p_amount,
   'Pencabutan saldo oleh admin ID ' || p_admin_id::text,
   'approved'
 );

 return v_saldo;
end;
$;

create or replace function public.submit_task(p_task_id uuid,p_user_id bigint,p_photo text,p_text text)
returns uuid language plpgsql security definer set search_path=public as $$
declare
 v uuid;
 t tasks%rowtype;
 s submissions%rowtype;
begin
 select * into t from tasks where id=p_task_id for update;
 if not found or t.status<>'active' or t.sisa_kuota<=0 or t.owner_id=p_user_id then
   raise exception 'tugas tidak tersedia';
 end if;

 select * into s from submissions
 where task_id=p_task_id and user_id=p_user_id
 for update;

 if found then
   if s.status in ('pending','approved') then
     raise exception 'submission masih diproses atau sudah disetujui';
   end if;
   if s.status<>'rejected' then
     raise exception 'status submission tidak valid';
   end if;
   update submissions
   set bukti_foto=p_photo,bukti_text=p_text,status='pending',
       reject_reason=null,created_at=now()
   where id=s.id returning id into v;
 else
   insert into submissions(task_id,user_id,bukti_foto,bukti_text)
   values(p_task_id,p_user_id,p_photo,p_text) returning id into v;
 end if;
 return v;
end $$;

create or replace function public.review_submission(p_submission_id uuid,p_status text,p_reason text default null)
returns boolean language plpgsql security definer set search_path=public as $$
declare s submissions%rowtype; t tasks%rowtype;
begin
 if p_status not in ('approved','rejected') then raise exception 'status invalid'; end if;
 select * into s from submissions where id=p_submission_id for update;
 if not found or s.status<>'pending' then raise exception 'submission tidak pending'; end if;
 select * into t from tasks where id=s.task_id for update;
 update submissions set status=p_status,reject_reason=p_reason where id=s.id;
 if p_status='approved' then
   update tasks set sisa_kuota=sisa_kuota-1,status=case when sisa_kuota-1<=0 then 'selesai' else status end where id=t.id and sisa_kuota>0;
   update users set saldo=saldo+t.harga,total_earning=total_earning+t.harga where id=s.user_id;
   insert into transactions(user_id,jenis,jumlah,keterangan,status) values(s.user_id,'earning',t.harga,'Approved task '||t.id,'approved');
   perform pay_referral_if_eligible(s.user_id);
 end if;
 return true;
end $$;

create or replace function public.create_withdraw(p_user_id bigint,p_amount bigint,p_nomor text)
returns uuid language plpgsql security definer set search_path=public as $$
declare v uuid;
begin
 if p_amount<10000 or p_amount>100000 then raise exception 'nominal withdraw di luar batas'; end if;
 if p_nomor !~ '^08[0-9]{8,11}$' then raise exception 'nomor DANA tidak valid'; end if;
 if exists(select 1 from transactions where user_id=p_user_id and jenis='withdraw' and status='pending') then raise exception 'masih ada withdraw pending'; end if;
 update users set saldo=saldo-p_amount where id=p_user_id and saldo>=p_amount;
 if not found then raise exception 'saldo tidak cukup'; end if;
 insert into transactions(user_id,jenis,jumlah,nomor_dana,status) values(p_user_id,'withdraw',p_amount,p_nomor,'pending') returning id into v;
 return v;
end $$;

create or replace function public.approve_withdraw(p_tx_id uuid)
returns boolean language plpgsql security definer set search_path=public as $$
begin
 update transactions set status='approved' where id=p_tx_id and jenis='withdraw' and status='pending';
 if not found then raise exception 'withdraw tidak pending'; end if;
 return true;
end $$;
create or replace function public.reject_withdraw(p_tx_id uuid,p_reason text)
returns boolean language plpgsql security definer set search_path=public as $$
declare t transactions%rowtype;
begin
 select * into t from transactions where id=p_tx_id for update;
 if not found or t.jenis<>'withdraw' or t.status<>'pending' then raise exception 'withdraw tidak pending'; end if;
 update transactions set status='rejected',keterangan=p_reason where id=p_tx_id;
 update users set saldo=saldo+t.jumlah where id=t.user_id;
 return true;
end $$;

create or replace function public.approve_deposit(p_tx_id uuid)
returns boolean language plpgsql security definer set search_path=public as $$
declare t transactions%rowtype;
begin
 select * into t from transactions where id=p_tx_id for update;
 if not found or t.jenis<>'deposit' or t.status not in ('pending','menunggu_bukti') then raise exception 'deposit tidak valid'; end if;
 update transactions set status='approved' where id=p_tx_id;
 update users set saldo=saldo+t.jumlah where id=t.user_id;
 return true;
end $$;
create or replace function public.reject_deposit(p_tx_id uuid,p_reason text default 'Bukti tidak sesuai')
returns boolean language plpgsql security definer set search_path=public as $$
begin
 update transactions set status='rejected',keterangan=p_reason where id=p_tx_id and jenis='deposit' and status in ('pending','menunggu_bukti');
 if not found then raise exception 'deposit tidak valid'; end if;
 return true;
end $$;
create or replace function public.set_transaction_status(p_tx_id uuid,p_status text)
returns boolean language plpgsql security definer set search_path=public as $$
begin
 update transactions set status=p_status where id=p_tx_id;
 return found;
end $$;

create or replace function public.claim_voucher(p_user_id bigint,p_code text)
returns uuid language plpgsql security definer set search_path=public as $$
declare v vouchers%rowtype; r uuid;
begin
 select * into v from vouchers where kode=upper(p_code) for update;
 if not found or v.expired_at<now() or v.terpakai>=v.max_pakai then raise exception 'voucher tidak valid/kedaluwarsa'; end if;
 insert into user_vouchers(user_id,kode_voucher) values(p_user_id,v.kode) returning id into r;
 update vouchers set terpakai=terpakai+1 where kode=v.kode;
 return r;
end $$;

create or replace function public.pay_referral_if_eligible(p_user_id bigint)
returns boolean language plpgsql security definer set search_path=public as $
declare
 u users%rowtype;
 r referrals%rowtype;
 v_commission bigint;
begin
 select * into u from users where id=p_user_id for update;
 if not found or u.referral_by is null or u.referral_by=p_user_id then
   return false;
 end if;

 -- Referral dibayar setelah seluruh kewajiban join diverifikasi oleh bot.
 -- Tidak mensyaratkan teman menyelesaikan tugas.
 if not coalesce(u.is_verified_join, false) then
   return false;
 end if;

 select * into r from referrals where referred_id=p_user_id for update;
 if not found then
   insert into referrals(referrer_id,referred_id,komisi,status,group_joined,channel_joined)
   values(u.referral_by,p_user_id,1500,'pending',true,true)
   returning * into r;
 end if;

 if r.status <> 'pending' or r.referrer_id <> u.referral_by then
   return false;
 end if;

 v_commission := greatest(coalesce(r.komisi, 1500), 0);
 if v_commission = 0 then
   return false;
 end if;

 update users set saldo=saldo+v_commission where id=r.referrer_id;
 if not found then
   raise exception 'referrer tidak ditemukan';
 end if;

 update referrals
    set status='paid', komisi=v_commission, group_joined=true, channel_joined=true
  where id=r.id;

 insert into transactions(user_id,jenis,jumlah,keterangan,status)
 values(r.referrer_id,'referral',v_commission,'Referral user '||p_user_id,'approved');
 return true;
end $;

-- Hanya service role backend yang boleh menjalankan fungsi sensitif.
revoke all on function public.wallet_add(bigint,bigint,boolean) from public, anon, authenticated;
revoke all on function public.wallet_subtract(bigint,bigint) from public, anon, authenticated;
revoke all on function public.submit_task(uuid,bigint,text,text) from public, anon, authenticated;
revoke all on function public.review_submission(uuid,text,text) from public, anon, authenticated;
revoke all on function public.create_withdraw(bigint,bigint,text) from public, anon, authenticated;
revoke all on function public.approve_withdraw(uuid) from public, anon, authenticated;
revoke all on function public.reject_withdraw(uuid,text) from public, anon, authenticated;
revoke all on function public.approve_deposit(uuid) from public, anon, authenticated;
revoke all on function public.reject_deposit(uuid,text) from public, anon, authenticated;
revoke all on function public.set_transaction_status(uuid,text) from public, anon, authenticated;
revoke all on function public.claim_voucher(bigint,text) from public, anon, authenticated;
revoke all on function public.pay_referral_if_eligible(bigint) from public, anon, authenticated;
grant execute on all functions in schema public to service_role;
