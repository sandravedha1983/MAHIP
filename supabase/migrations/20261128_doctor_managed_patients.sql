-- Additive migration for doctor-managed patients and consultation history.
-- Run after supabase/schema.sql. This does not delete or rewrite existing rows.

alter table public.patients
    alter column profile_id drop not null;

alter table public.patients
    add column if not exists patient_type text not null default 'registered'
        check (patient_type in ('registered', 'walk_in')),
    add column if not exists record_number text,
    add column if not exists full_name text,
    add column if not exists contact_phone text,
    add column if not exists contact_email text,
    add column if not exists existing_conditions text,
    add column if not exists current_medications text,
    add column if not exists initial_observations text;

create unique index if not exists patients_record_number_key
    on public.patients(record_number) where record_number is not null;

create table if not exists public.doctor_patient_relationships (
    id uuid primary key default gen_random_uuid(),
    doctor_id uuid not null references public.doctors(id) on delete cascade,
    patient_id uuid not null references public.patients(id) on delete cascade,
    relationship_status text not null default 'active'
        check (relationship_status in ('active', 'revoked')),
    consent_note text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (doctor_id, patient_id)
);

create table if not exists public.clinical_consultations (
    id uuid primary key default gen_random_uuid(),
    doctor_id uuid not null references public.doctors(id) on delete restrict,
    patient_id uuid not null references public.patients(id) on delete cascade,
    case_id uuid references public.cases(id) on delete set null,
    symptoms text,
    medical_history text,
    clinical_notes text,
    recommendations text,
    follow_up_date date,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create index if not exists doctor_patient_relationships_doctor_idx
    on public.doctor_patient_relationships(doctor_id, relationship_status);
create index if not exists doctor_patient_relationships_patient_idx
    on public.doctor_patient_relationships(patient_id, relationship_status);
create index if not exists clinical_consultations_patient_idx
    on public.clinical_consultations(patient_id, created_at desc);

alter table public.cases
    add column if not exists doctor_id uuid references public.doctors(id) on delete set null,
    add column if not exists consultation_id uuid references public.clinical_consultations(id) on delete set null;
alter table public.medical_reports
    add column if not exists doctor_id uuid references public.doctors(id) on delete set null,
    add column if not exists consultation_id uuid references public.clinical_consultations(id) on delete set null;
alter table public.medical_images
    add column if not exists doctor_id uuid references public.doctors(id) on delete set null,
    add column if not exists consultation_id uuid references public.clinical_consultations(id) on delete set null;

alter table public.doctor_patient_relationships enable row level security;
alter table public.clinical_consultations enable row level security;

drop policy if exists "doctors access assigned relationships"
on public.doctor_patient_relationships;

create policy "doctors access assigned relationships" on public.doctor_patient_relationships
for all to authenticated using (
    doctor_id in (select id from public.doctors where profile_id = auth.uid())
    or patient_id in (select id from public.patients where profile_id = auth.uid())
) with check (
    doctor_id in (select id from public.doctors where profile_id = auth.uid())
);

create policy "care team access consultations" on public.clinical_consultations
for all to authenticated using (
    doctor_id in (select id from public.doctors where profile_id = auth.uid())
    or patient_id in (select id from public.patients where profile_id = auth.uid())
) with check (
    doctor_id in (select id from public.doctors where profile_id = auth.uid())
);

-- Keep public/auth-triggered profile creation on the least-privileged role.
-- Doctor promotion is performed by the backend OAuth/signup flow and admin
-- approval remains required before doctor functionality is available.
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  insert into public.profiles (id, full_name, email, role)
  values (new.id, coalesce(new.raw_user_meta_data ->> 'full_name', ''), new.email, 'patient')
  on conflict (id) do nothing;
  return new;
end;
$$;

-- Buckets remain private. Backend-issued signed URLs are the preferred read
-- path; these policies also protect direct Supabase access for authenticated
-- users when the first path segment is a patient UUID.
drop policy if exists "care team can read medical reports" on storage.objects;
create policy "care team can read medical reports" on storage.objects
for select to authenticated using (
    bucket_id = 'medical-reports' and (
        (storage.foldername(name))[1] in (select id::text from public.patients where profile_id = auth.uid())
        or (storage.foldername(name))[1] in (
            select p.id::text from public.patients p
            join public.doctor_patient_relationships r on r.patient_id = p.id
            join public.doctors d on d.id = r.doctor_id
            where d.profile_id = auth.uid() and r.relationship_status = 'active'
        )
    )
);

drop policy if exists "care team can read medical images" on storage.objects;
create policy "care team can read medical images" on storage.objects
for select to authenticated using (
    bucket_id = 'medical-images' and (
        (storage.foldername(name))[1] in (select id::text from public.patients where profile_id = auth.uid())
        or (storage.foldername(name))[1] in (
            select p.id::text from public.patients p
            join public.doctor_patient_relationships r on r.patient_id = p.id
            join public.doctors d on d.id = r.doctor_id
            where d.profile_id = auth.uid() and r.relationship_status = 'active'
        )
    )
);
