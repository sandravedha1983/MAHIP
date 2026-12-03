-- Durable analysis queue backed by the existing Supabase Postgres database.
-- All RPCs are service-role only; clients poll the authenticated API endpoint.
create table if not exists public.analysis_jobs (
    id uuid primary key default gen_random_uuid(),
    job_type text not null check (job_type in ('report', 'image', 'orchestrator')),
    target_id uuid not null,
    patient_id uuid not null references public.patients(id) on delete cascade,
    payload jsonb not null default '{}'::jsonb,
    status text not null default 'queued' check (status in ('queued', 'processing', 'completed', 'failed')),
    progress jsonb not null default '{"stage":"queued"}'::jsonb,
    attempts integer not null default 0 check (attempts >= 0),
    max_attempts integer not null default 3 check (max_attempts > 0),
    available_at timestamptz not null default now(),
    locked_at timestamptz,
    last_error text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (job_type, target_id)
);

create index if not exists analysis_jobs_claim_idx
    on public.analysis_jobs (status, available_at, created_at);
create index if not exists analysis_jobs_patient_idx
    on public.analysis_jobs (patient_id, created_at desc);

alter table public.analysis_jobs enable row level security;
revoke all on public.analysis_jobs from anon, authenticated;
grant all on public.analysis_jobs to service_role;

create or replace function public.enqueue_analysis_job(
    p_job_type text,
    p_target_id uuid,
    p_patient_id uuid,
    p_payload jsonb default '{}'::jsonb
) returns setof public.analysis_jobs
language sql security definer set search_path = public
as $$
    insert into public.analysis_jobs (job_type, target_id, patient_id, payload)
    values (p_job_type, p_target_id, p_patient_id, coalesce(p_payload, '{}'::jsonb))
    on conflict (job_type, target_id) do update set
        patient_id = excluded.patient_id,
        payload = excluded.payload,
        status = case when analysis_jobs.status = 'processing' then 'processing' else 'queued' end,
        attempts = case when analysis_jobs.status = 'processing' then analysis_jobs.attempts else 0 end,
        available_at = now(),
        locked_at = case when analysis_jobs.status = 'processing' then analysis_jobs.locked_at else null end,
        last_error = null,
        progress = case when analysis_jobs.status = 'processing' then analysis_jobs.progress else '{"stage":"queued"}'::jsonb end,
        updated_at = now()
    returning *;
$$;

create or replace function public.claim_analysis_job()
returns setof public.analysis_jobs
language plpgsql security definer set search_path = public
as $$
declare
    claimed public.analysis_jobs;
    ignored integer;
begin
    with expired as (
        update public.analysis_jobs
           set status = case when attempts >= max_attempts then 'failed' else 'queued' end,
               locked_at = null,
               available_at = now(),
               last_error = case when attempts >= max_attempts then 'Worker lease expired after the retry limit.' else last_error end,
               progress = case when attempts >= max_attempts then '{"stage":"failed","reason":"worker_lease_expired"}'::jsonb else '{"stage":"retry_queued","reason":"worker_lease_expired"}'::jsonb end,
               updated_at = now()
         where status = 'processing' and locked_at < now() - interval '20 minutes'
         returning job_type, target_id, status
    ), failed_reports as (
    update public.medical_reports r
       set analysis_status = 'failed',
           analysis_result = jsonb_build_object('status', 'failed', 'message', 'Analysis worker stopped before completing this report.')
      from expired e
     where e.job_type = 'report' and e.status = 'failed' and r.id = e.target_id
    ), failed_images as (
    update public.medical_images i
       set analysis_status = 'failed',
           analysis_result = jsonb_build_object('status', 'failed', 'message', 'Analysis worker stopped before completing this image.')
      from expired e
     where e.job_type = 'image' and e.status = 'failed' and i.id = e.target_id
    ), failed_cases as (
    update public.cases c
       set status = 'failed', failure_reason = 'Analysis worker stopped before completing this case.'
      from expired e
     where e.job_type = 'orchestrator' and e.status = 'failed' and c.id = e.target_id
    )
    select 1 into ignored;

    select * into claimed
      from public.analysis_jobs
     where status = 'queued' and available_at <= now()
     order by created_at
     for update skip locked
     limit 1;
    if not found then return; end if;

    update public.analysis_jobs
       set status = 'processing', attempts = attempts + 1, locked_at = now(),
           progress = '{"stage":"worker_started"}'::jsonb, updated_at = now()
     where id = claimed.id
     returning * into claimed;
    return next claimed;
end;
$$;

create or replace function public.update_analysis_job_progress(p_job_id uuid, p_progress jsonb)
returns void language sql security definer set search_path = public
as $$
    update public.analysis_jobs
       set progress = coalesce(p_progress, '{}'::jsonb), updated_at = now()
     where id = p_job_id and status = 'processing';
$$;

create or replace function public.finish_analysis_job(p_job_id uuid, p_succeeded boolean, p_error text default null)
returns setof public.analysis_jobs
language sql security definer set search_path = public
as $$
    update public.analysis_jobs
       set status = case when p_succeeded then 'completed' when attempts >= max_attempts then 'failed' else 'queued' end,
           locked_at = null,
           available_at = case when p_succeeded or attempts >= max_attempts then available_at else now() + make_interval(secs => (15 * power(2, greatest(attempts - 1, 0)))::integer) end,
           last_error = case when p_succeeded then null else left(coalesce(p_error, 'Analysis job failed.'), 200) end,
           progress = case when p_succeeded then '{"stage":"completed"}'::jsonb when attempts >= max_attempts then '{"stage":"failed","reason":"retry_limit"}'::jsonb else jsonb_build_object('stage', 'retry_queued', 'attempt', attempts) end,
           updated_at = now()
     where id = p_job_id
     returning *;
$$;

revoke all on function public.enqueue_analysis_job(text, uuid, uuid, jsonb) from public, anon, authenticated;
revoke all on function public.claim_analysis_job() from public, anon, authenticated;
revoke all on function public.update_analysis_job_progress(uuid, jsonb) from public, anon, authenticated;
revoke all on function public.finish_analysis_job(uuid, boolean, text) from public, anon, authenticated;
grant execute on function public.enqueue_analysis_job(text, uuid, uuid, jsonb) to service_role;
grant execute on function public.claim_analysis_job() to service_role;
grant execute on function public.update_analysis_job_progress(uuid, jsonb) to service_role;
grant execute on function public.finish_analysis_job(uuid, boolean, text) to service_role;
