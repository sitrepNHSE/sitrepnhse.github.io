-- South East Incident Plotting Table — Supabase Schema
-- Run this in the Supabase SQL Editor before enabling config.js.
-- Stores ONLY counter call signs, colours, map positions, desk timestamps, and preset call signs.
-- No task descriptions or closure assignments are stored.

create table if not exists public.units (
  id text primary key,
  call_sign text not null,
  unit_type text not null default 'patrol',
  lat double precision not null,
  lon double precision not null,
  road text not null default '',
  junction text not null default '',
  post_ref text not null default '',
  location_label text not null default '',
  snap_kind text not null default 'post',
  is_demo boolean not null default false,
  updated_by text not null default 'Desk',
  updated_at timestamptz not null default now()
);

create index if not exists idx_units_updated_at on public.units (updated_at desc);

create table if not exists public.call_signs (
  id text primary key,
  call_sign text not null unique,
  group_name text not null default 'General',
  unit_type text not null default 'patrol',
  created_at timestamptz not null default now()
);

create index if not exists idx_call_signs_group on public.call_signs (group_name, call_sign);

-- Enable Row-Level Security: ONLY authenticated users can read or write.
alter table public.units enable row level security;
alter table public.call_signs enable row level security;

drop policy if exists "Authenticated users can read units" on public.units;
create policy "Authenticated users can read units"
  on public.units for select to authenticated using (true);

drop policy if exists "Authenticated users can insert units" on public.units;
create policy "Authenticated users can insert units"
  on public.units for insert to authenticated with check (true);

drop policy if exists "Authenticated users can update units" on public.units;
create policy "Authenticated users can update units"
  on public.units for update to authenticated using (true) with check (true);

drop policy if exists "Authenticated users can delete units" on public.units;
create policy "Authenticated users can delete units"
  on public.units for delete to authenticated using (true);

drop policy if exists "Authenticated users can read call_signs" on public.call_signs;
create policy "Authenticated users can read call_signs"
  on public.call_signs for select to authenticated using (true);

drop policy if exists "Authenticated users can insert call_signs" on public.call_signs;
create policy "Authenticated users can insert call_signs"
  on public.call_signs for insert to authenticated with check (true);

drop policy if exists "Authenticated users can update call_signs" on public.call_signs;
create policy "Authenticated users can update call_signs"
  on public.call_signs for update to authenticated using (true) with check (true);

drop policy if exists "Authenticated users can delete call_signs" on public.call_signs;
create policy "Authenticated users can delete call_signs"
  on public.call_signs for delete to authenticated using (true);

-- Enable Postgres Realtime for live multi-desk updates on both tables
do $$
begin
  if not exists (
    select 1 from pg_publication_tables
    where pubname = 'supabase_realtime' and schemaname = 'public' and tablename = 'units'
  ) then
    alter publication supabase_realtime add table public.units;
  end if;
  if not exists (
    select 1 from pg_publication_tables
    where pubname = 'supabase_realtime' and schemaname = 'public' and tablename = 'call_signs'
  ) then
    alter publication supabase_realtime add table public.call_signs;
  end if;
end $$;
