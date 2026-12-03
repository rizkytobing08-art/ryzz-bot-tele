-- Mini Game Dadu RyzzCuan: poin hiburan, tidak terkait saldo uang.
create table if not exists public.dice_game_stats (
    user_id bigint primary key references public.users(id) on delete cascade,
    points integer not null default 0 check (points >= 0),
    wins integer not null default 0 check (wins >= 0),
    losses integer not null default 0 check (losses >= 0),
    plays integer not null default 0 check (plays >= 0),
    updated_at timestamptz not null default now()
);
alter table public.dice_game_stats enable row level security;

create or replace function public.record_dice_game(p_user_id bigint, p_won boolean)
returns jsonb language plpgsql security definer set search_path = public as $$
declare result_row public.dice_game_stats%rowtype;
begin
    if not exists (select 1 from public.users where id = p_user_id) then
        raise exception 'user not found';
    end if;
    insert into public.dice_game_stats(user_id, points, wins, losses, plays, updated_at)
    values (p_user_id, case when p_won then 1 else 0 end,
            case when p_won then 1 else 0 end,
            case when p_won then 0 else 1 end, 1, now())
    on conflict (user_id) do update set
        points = public.dice_game_stats.points + case when p_won then 1 else 0 end,
        wins = public.dice_game_stats.wins + case when p_won then 1 else 0 end,
        losses = public.dice_game_stats.losses + case when p_won then 0 else 1 end,
        plays = public.dice_game_stats.plays + 1, updated_at = now()
    returning * into result_row;
    return jsonb_build_object('user_id', result_row.user_id, 'points', result_row.points,
        'wins', result_row.wins, 'losses', result_row.losses, 'plays', result_row.plays);
end;
$$;
revoke all on function public.record_dice_game(bigint, boolean) from public, anon, authenticated;
grant execute on function public.record_dice_game(bigint, boolean) to service_role;
