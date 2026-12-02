-- Cabut komisi referral ketika pengguna yang diundang keluar dari grup/channel wajib.
-- Aman dijalankan berulang: referral hanya diproses jika status masih 'paid'.
create or replace function public.revoke_referral_commission(p_user_id bigint)
returns bigint
language plpgsql
security definer
set search_path = public
as $$
declare
    v_referrer_id bigint;
    v_commission bigint;
    v_old_balance bigint;
    v_new_balance bigint;
    v_debit bigint := 0;
begin
    select referrer_id, coalesce(komisi, 0)
      into v_referrer_id, v_commission
      from public.referrals
     where referred_id = p_user_id
       and status = 'paid'
     for update;

    if not found then
        return 0;
    end if;

    if v_commission > 0 then
        select coalesce(saldo, 0)
          into v_old_balance
          from public.users
         where id = v_referrer_id
         for update;

        if found then
            v_new_balance := greatest(v_old_balance - v_commission, 0);
            v_debit := greatest(v_old_balance - v_new_balance, 0);
            update public.users set saldo = v_new_balance where id = v_referrer_id;

            if v_debit > 0 then
                insert into public.transactions(user_id, jenis, jumlah, keterangan, status)
                values (
                    v_referrer_id,
                    'referral_reversal',
                    v_debit,
                    'Komisi referral dicabut karena pengguna undangan keluar dari grup/channel wajib',
                    'approved'
                );
            end if;
        end if;
    end if;

    update public.referrals
       set status = 'revoked'
     where referred_id = p_user_id
       and status = 'paid';

    return v_debit;
end;
$$;

revoke all on function public.revoke_referral_commission(bigint) from public, anon, authenticated;
grant execute on function public.revoke_referral_commission(bigint) to service_role;
