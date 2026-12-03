-- Perbaikan referral RyzzCuan:
-- 1) Bayar setelah semua join wajib diverifikasi (tanpa syarat menyelesaikan tugas).
-- 2) Gunakan nominal komisi pada referrals. Default nominal baru Rp1.500.
alter table public.referrals alter column komisi set default 1500;
update public.referrals set komisi = 1500 where status = 'pending';

create or replace function public.pay_referral_if_eligible(p_user_id bigint)
returns boolean language plpgsql security definer set search_path=public as $$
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
end $$;

revoke all on function public.pay_referral_if_eligible(bigint) from public, anon, authenticated;
grant execute on function public.pay_referral_if_eligible(bigint) to service_role;
