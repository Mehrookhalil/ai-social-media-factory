-- Professional sign-up: profile fields, email verification, password reset and install-wide settings.

alter table users
    add column first_name text,
    add column last_name text,
    add column account_type text not null default 'individual' check (account_type in ('individual','company')),
    add column company_name text,
    add column country text check (country is null or country ~ '^[A-Z]{2}$'),
    add column email_verified_at timestamptz,
    add column password_changed_at timestamptz,
    add column is_superadmin boolean not null default false;

-- Accounts that existed before this change keep working: treat them as verified.
update users set email_verified_at = coalesce(email_verified_at, created_at);

-- The first account ever created runs the install (email settings etc.).
update users set is_superadmin = true
 where id = (select id from users order by created_at, id limit 1);

-- One-time codes and links for email verification and password reset.
-- Only hashes are stored: the 6-digit code is HMAC'd with the server secret, the link token is SHA-256'd.
create table email_tokens (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references users(id) on delete cascade,
    purpose text not null check (purpose in ('verify_email','reset_password')),
    code_hash text not null,
    link_hash text not null unique,
    attempts integer not null default 0,
    expires_at timestamptz not null,
    consumed_at timestamptz,
    created_at timestamptz not null default now()
);
create index email_tokens_user_idx on email_tokens(user_id, purpose, created_at desc);

-- Install-wide settings that exist before any workspace does (e.g. outgoing email / SMTP).
create table system_settings (
    key text primary key,
    value jsonb not null default '{}'::jsonb,
    secret_enc text,
    updated_at timestamptz not null default now()
);

-- Neither table is tenant data: only the backend owner role touches them, never factory_app / PostgREST.
alter table email_tokens enable row level security;
alter table system_settings enable row level security;
revoke all on email_tokens, system_settings from factory_app;
do $$
begin
    if exists (select 1 from pg_roles where rolname = 'anon') then
        execute 'revoke all on email_tokens, system_settings from anon';
    end if;
    if exists (select 1 from pg_roles where rolname = 'authenticated') then
        execute 'revoke all on email_tokens, system_settings from authenticated';
    end if;
end$$;
