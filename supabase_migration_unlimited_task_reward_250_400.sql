-- Batasi reward tugas unlimited agar tidak pernah melebihi Rp400.
-- Reward baru tetap diacak oleh bot per pengguna dalam rentang Rp250-Rp400.
-- Riwayat yang sudah approved tidak diubah karena reward-nya mungkin sudah dibayarkan.

do $$
begin
  if not exists (
    select 1
    from pg_constraint
    where conname = 'fixed_task_submissions_reward_250_400_check'
      and conrelid = 'public.fixed_task_submissions'::regclass
  ) then
    alter table public.fixed_task_submissions
      add constraint fixed_task_submissions_reward_250_400_check
      check (reward between 250 and 400) not valid;
  end if;
end;
$$;

-- Sesuaikan submission yang belum disetujui agar tetap memenuhi batas baru.
update public.fixed_task_submissions
set reward = least(400, greatest(250, reward))
where status <> 'approved'
  and (reward < 250 or reward > 400);

-- NOT VALID sengaja dipakai agar catatan pembayaran lama tetap tersimpan;
-- constraint tetap diberlakukan untuk insert/update berikutnya.
