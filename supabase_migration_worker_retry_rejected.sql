-- Worker hanya diblokir dari tugas yang submission-nya pending atau approved.
-- Jika submission ditolak, worker boleh mengirim ulang bukti pada tugas yang sama.
create or replace function public.submit_task(
 p_task_id uuid,
 p_user_id bigint,
 p_photo text,
 p_text text
)
returns uuid
language plpgsql
security definer
set search_path=public
as $$
declare
 v uuid;
 t tasks%rowtype;
 s submissions%rowtype;
begin
 select * into t
 from tasks
 where id = p_task_id
 for update;

 if not found
    or t.status <> 'active'
    or t.sisa_kuota <= 0
    or t.owner_id = p_user_id then
   raise exception 'tugas tidak tersedia';
 end if;

 select * into s
 from submissions
 where task_id = p_task_id
   and user_id = p_user_id
 for update;

 if found then
   if s.status in ('pending', 'approved') then
     raise exception 'submission masih diproses atau sudah disetujui';
   end if;

   if s.status <> 'rejected' then
     raise exception 'status submission tidak valid';
   end if;

   update submissions
   set bukti_foto = p_photo,
       bukti_text = p_text,
       status = 'pending',
       reject_reason = null,
       created_at = now()
   where id = s.id
   returning id into v;
 else
   insert into submissions(task_id, user_id, bukti_foto, bukti_text)
   values(p_task_id, p_user_id, p_photo, p_text)
   returning id into v;
 end if;

 return v;
end;
$$;
