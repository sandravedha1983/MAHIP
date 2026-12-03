-- Persist the structured, human-readable case assessment alongside legacy fields.
-- Additive migration; existing case records are preserved.
alter table public.cases
    add column if not exists clinical_report jsonb;
