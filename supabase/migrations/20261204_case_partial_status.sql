-- Allow the orchestrator to distinguish a usable partial case from a failed case.
-- Additive only; no existing case records are deleted or rewritten.
alter table public.cases
    drop constraint if exists cases_status_check;

alter table public.cases
    add constraint cases_status_check
    check (status in ('open', 'processing', 'partial', 'reviewed', 'closed', 'failed'));
