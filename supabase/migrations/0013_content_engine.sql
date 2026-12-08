-- AI content engine (SaaS stage 5).
--
-- * channels: sub-niche, country (ISO 3166 alpha-2, empty = worldwide) and tone, used by research and scripts.
-- * content_topics.research: the research brief made before a script (audience interest, questions people
--   ask, angles, facts with the source each one came from). The sources themselves stay in .sources.
-- * custom_niches: niches a workspace adds on top of the built-in list. Private to the workspace (RLS).
-- No existing rows change.

alter table channels add column if not exists sub_niche text not null default '';
alter table channels add column if not exists country text not null default '';
alter table channels add column if not exists tone text not null default '';

alter table content_topics add column if not exists research jsonb not null default '{}'::jsonb;

create table if not exists custom_niches (
    id uuid primary key default gen_random_uuid(),
    org_id uuid not null references organizations(id) on delete cascade,
    name text not null check (length(name) between 2 and 60),
    sub_niches text[] not null default '{}',
    created_at timestamptz not null default now()
);
create unique index if not exists custom_niches_org_name on custom_niches (org_id, lower(name));

alter table custom_niches enable row level security;
drop policy if exists org_isolation on custom_niches;
create policy org_isolation on custom_niches
    using (org_id = app_current_org()) with check (org_id = app_current_org());
grant select, insert, update, delete on custom_niches to factory_app;
do $$
begin
    if exists (select 1 from pg_roles where rolname = 'anon') then
        execute 'revoke all on custom_niches from anon';
    end if;
    if exists (select 1 from pg_roles where rolname = 'authenticated') then
        execute 'revoke all on custom_niches from authenticated';
    end if;
end$$;
