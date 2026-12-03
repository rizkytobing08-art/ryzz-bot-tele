-- Pencabutan saldo worker oleh admin secara atomik + audit transaksi.
-- Jalankan file ini di Supabase SQL Editor sebelum menggunakan /cabut.

create or replace function public.admin_deduct_wallet(
 p_user_id bigint,
 p_amount bigint,
 p_admin_id bigint
) returns bigint
language plpgsql
security definer
set search_path=public
as $$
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
$$;
