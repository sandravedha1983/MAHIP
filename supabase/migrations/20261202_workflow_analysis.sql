-- Persist full image inference output and explicit failed workflow states.
-- Additive migration; existing medical and case records are preserved.

alter table public.medical_images
    add column if not exists analysis_result jsonb;

alter table public.cases
    add column if not exists failure_reason text;

alter table public.cases
    add column if not exists workflow_status jsonb not null default '{}'::jsonb;

alter table public.cases
    drop constraint if exists cases_status_check;

alter table public.cases
    add constraint cases_status_check
    check (status in ('open', 'processing', 'reviewed', 'closed', 'failed'));
