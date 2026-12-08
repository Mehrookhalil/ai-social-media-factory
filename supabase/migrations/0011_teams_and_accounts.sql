-- Teams and account management (SaaS stage 3).
--
-- * Workspace roles: owner > admin > publisher > editor > analyst. "viewer" (old name) becomes "analyst".
-- * users.sessions_valid_after: "sign out everywhere" and suspension end every session issued before it.
-- * invitations: invite a person by email into a workspace with a role. Only a hash of the link token is
--   stored. Row-level security keeps each workspace's invitations private.

alter table memberships drop constraint if exists memberships_role_check;
update memberships set role = 'analyst' where role = 'viewer';
alter table memberships add constraint memberships_role_check
    check (role in ('owner', 'admin', 'publisher', 'editor', 'analyst'));

alter table users add column if not exists sessions_valid_after timestamptz;

create table if not exists invitations (
    id uuid primary key default gen_random_uuid(),
    org_id uuid not null references organizations(id) on delete cascade,
    email text not null,
    role text not null check (role in ('owner', 'admin', 'publisher', 'editor', 'analyst')),
    token_hash text not null unique,
    invited_by uuid references users(id) on delete set null,
    created_at timestamptz not null default now(),
    expires_at timestamptz not null,
    accepted_at timestamptz,
    revoked_at timestamptz
);
create index if not exists invitations_org_idx on invitations (org_id, created_at desc);
create index if not exists invitations_email_idx on invitations (lower(email));

alter table invitations enable row level security;
drop policy if exists org_isolation on invitations;
create policy org_isolation on invitations
    using (org_id = app_current_org()) with check (org_id = app_current_org());
grant select, insert, update, delete on invitations to factory_app;
do $$
begin
    if exists (select 1 from pg_roles where rolname = 'anon') then
        execute 'revoke all on invitations from anon';
    end if;
    if exists (select 1 from pg_roles where rolname = 'authenticated') then
        execute 'revoke all on invitations from authenticated';
    end if;
end$$;
