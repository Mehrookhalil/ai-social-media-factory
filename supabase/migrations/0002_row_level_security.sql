-- Row Level Security.
--
-- The API never queries tenant data as the table owner. Each API transaction runs
--   SET LOCAL ROLE factory_app;
--   SELECT set_config('app.current_org_id', '<org uuid>', true);
--   SELECT set_config('app.current_user_id', '<user uuid>', true);
-- so PostgreSQL itself guarantees one organization can never read another's rows.
-- With no org set (e.g. Supabase anon/authenticated PostgREST roles), every policy
-- evaluates to false and nothing is visible.

do $$
begin
    if not exists (select 1 from pg_roles where rolname = 'factory_app') then
        create role factory_app nologin;
    end if;
end$$;

-- Allow the migration/connection user to switch into the restricted role.
do $$
begin
    execute format('grant factory_app to %I', current_user);
exception when others then
    raise notice 'grant factory_app to current_user skipped: %', sqlerrm;
end$$;

create or replace function app_current_org() returns uuid
language sql stable as $$
    select nullif(current_setting('app.current_org_id', true), '')::uuid
$$;

create or replace function app_current_user() returns uuid
language sql stable as $$
    select nullif(current_setting('app.current_user_id', true), '')::uuid
$$;

grant usage on schema public to factory_app;
grant execute on function app_current_org() to factory_app;
grant execute on function app_current_user() to factory_app;
grant select, insert, update, delete on all tables in schema public to factory_app;
grant usage, select on all sequences in schema public to factory_app;

-- organizations: only the current org row
alter table organizations enable row level security;
create policy org_isolation on organizations
    using (id = app_current_org()) with check (id = app_current_org());

-- users: yourself, plus members of your current org (read only for others)
alter table users enable row level security;
create policy users_self on users
    using (id = app_current_user()) with check (id = app_current_user());
create policy users_same_org_read on users for select
    using (exists (select 1 from memberships m where m.user_id = users.id and m.org_id = app_current_org()));

-- Every tenant table keyed by org_id gets the same isolation policy.
do $$
declare t text;
begin
    foreach t in array array[
        'memberships','channels','channel_settings','social_accounts','oauth_tokens','oauth_states',
        'channel_social_accounts','content_topics','scripts','videos','thumbnails','captions',
        'media_assets','publishing_jobs','publishing_history','analytics','ai_providers','api_usage',
        'notifications','audit_logs','tasks']
    loop
        execute format('alter table %I enable row level security', t);
        execute format('create policy org_isolation on %I using (org_id = app_current_org()) with check (org_id = app_current_org())', t);
    end loop;
end$$;

-- Tokens are extra sensitive: only the backend role may touch them, never PostgREST roles.
revoke all on oauth_tokens from public;
do $$
begin
    if exists (select 1 from pg_roles where rolname = 'anon') then
        execute 'revoke all on all tables in schema public from anon';
    end if;
    if exists (select 1 from pg_roles where rolname = 'authenticated') then
        execute 'revoke all on oauth_tokens, oauth_states, ai_providers from authenticated';
    end if;
end$$;
