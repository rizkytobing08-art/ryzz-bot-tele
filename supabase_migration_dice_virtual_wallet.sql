-- Kredit virtual Mini Game Dadu. Tidak terhubung ke users.saldo/dompet.
create table if not exists public.dice_game_wallets (
  user_id bigint primary key references public.users(id) on delete cascade,
  balance bigint not null default 10000 check (balance >= 0),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create or replace function public.dice_credit_get(p_user_id bigint)
returns bigint language plpgsql security definer set search_path = public
as $$
declare v_balance bigint;
begin
  insert into dice_game_wallets(user_id) values (p_user_id)
  on conflict (user_id) do nothing;
  select balance into v_balance from dice_game_wallets where user_id = p_user_id;
  return v_balance;
end;
$$;

create or replace function public.dice_credit_play(p_user_id bigint, p_stake bigint, p_won boolean)
returns bigint language plpgsql security definer set search_path = public
as $$
declare v_balance bigint;
begin
  if p_stake not in (1000,2000,5000,10000,20000,50000,100000) then
    raise exception 'Nominal taruhan tidak valid';
  end if;
  insert into dice_game_wallets(user_id) values (p_user_id)
  on conflict (user_id) do nothing;
  select balance into v_balance from dice_game_wallets
    where user_id = p_user_id for update;
  if v_balance < p_stake then
    raise exception 'Kredit Mini Game tidak cukup';
  end if;
  -- Potong taruhan; jika menang, bayarkan total pengembalian 2x taruhan.
  v_balance := v_balance - p_stake;
  if p_won then
    v_balance := v_balance + (p_stake * 2);
  end if;
  update dice_game_wallets set balance = v_balance, updated_at = now()
    where user_id = p_user_id;
  return v_balance;
end;
$$;

revoke all on function public.dice_credit_get(bigint) from public;
revoke all on function public.dice_credit_play(bigint,bigint,boolean) from public;
grant execute on function public.dice_credit_get(bigint) to anon, authenticated, service_role;
grant execute on function public.dice_credit_play(bigint,bigint,boolean) to anon, authenticated, service_role;
