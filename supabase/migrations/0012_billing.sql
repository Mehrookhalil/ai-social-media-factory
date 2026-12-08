-- Plans, subscriptions, usage quotas, payments and coupons (SaaS stage 4).
--
-- plans and coupons are platform-wide and edited only by the platform administrator.
-- Prices are stored in halalas (1 SAR = 100 halalas), the unit Moyasar uses. The seeded prices and limits
-- are starting suggestions; the administrator changes them on the Billing page, nothing is hardcoded.
-- Existing workspaces start on Free; the platform administrator's own workspaces are never limited.

create table if not exists plans (
    id text primary key,                       -- 'free', 'starter', 'pro', 'agency' or any new id
    name text not null,
    description text not null default '',
    price_monthly integer not null default 0,  -- halalas
    price_yearly integer not null default 0,   -- halalas, 0 = no yearly option
    currency text not null default 'SAR',
    trial_days integer not null default 0,
    limits jsonb not null default '{}'::jsonb,
    features jsonb not null default '[]'::jsonb,
    is_public boolean not null default true,
    sort integer not null default 0,
    updated_at timestamptz not null default now()
);

insert into plans (id, name, description, price_monthly, price_yearly, trial_days, limits, features, sort) values
('free', 'Free', 'Try the factory with a small monthly allowance.', 0, 0, 0,
 '{"videos_per_month": 4, "ai_generations_per_month": 30, "channels": 1, "social_accounts": 1, "team_members": 1, "storage_gb": 2, "scheduled_publishing": false, "auto_publishing": false, "priority": 0, "watermark": true}',
 '["4 videos a month", "1 channel and 1 social account", "Manual publishing", "Basic dashboard"]', 10),
('starter', 'Starter', 'For a creator running one or two channels.', 4900, 49000, 7,
 '{"videos_per_month": 30, "ai_generations_per_month": 300, "channels": 2, "social_accounts": 4, "team_members": 2, "storage_gb": 20, "scheduled_publishing": true, "auto_publishing": true, "priority": 1, "watermark": false}',
 '["30 videos a month", "2 channels, 4 social accounts", "Scheduled and automatic publishing", "Basic analytics"]', 20),
('pro', 'Pro', 'For serious creators with several channels.', 14900, 149000, 7,
 '{"videos_per_month": 120, "ai_generations_per_month": 1500, "channels": 6, "social_accounts": 12, "team_members": 5, "storage_gb": 80, "scheduled_publishing": true, "auto_publishing": true, "priority": 2, "watermark": false}',
 '["120 videos a month", "6 channels, 12 social accounts", "All video styles", "Detailed analytics", "Priority rendering"]', 30),
('agency', 'Agency', 'For agencies managing clients and teams.', 39900, 399000, 0,
 '{"videos_per_month": 400, "ai_generations_per_month": 5000, "channels": 25, "social_accounts": 50, "team_members": 20, "storage_gb": 300, "scheduled_publishing": true, "auto_publishing": true, "priority": 3, "watermark": false}',
 '["400 videos a month", "25 channels, 50 social accounts", "20 team members", "Highest rendering priority"]', 40)
on conflict (id) do nothing;

create table if not exists subscriptions (
    org_id uuid primary key references organizations(id) on delete cascade,
    plan_id text not null references plans(id),
    status text not null default 'active' check (status in ('active', 'trialing', 'past_due', 'canceled')),
    billing_period text not null default 'monthly' check (billing_period in ('monthly', 'yearly')),
    current_period_start timestamptz not null default now(),
    current_period_end timestamptz,            -- null = no end (Free)
    cancel_at_period_end boolean not null default false,
    pending_plan_id text references plans(id), -- downgrade that starts at the end of the period
    trial_used boolean not null default false,
    provider text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table if not exists usage_counters (
    org_id uuid not null references organizations(id) on delete cascade,
    period text not null,                       -- 'YYYY-MM' in the workspace's time zone
    metric text not null,                       -- 'videos', 'ai_generations'
    used integer not null default 0,
    primary key (org_id, period, metric)
);

create table if not exists payments (
    id uuid primary key default gen_random_uuid(),
    org_id uuid not null references organizations(id) on delete cascade,
    provider text not null,
    provider_ref text,                          -- Moyasar invoice id
    pay_url text,
    plan_id text references plans(id),
    billing_period text,
    amount integer not null,                    -- halalas, after discount
    discount integer not null default 0,
    currency text not null default 'SAR',
    coupon_code text,
    status text not null default 'pending' check (status in ('pending', 'paid', 'failed', 'expired', 'refunded', 'canceled')),
    invoice_number text not null unique,
    description text not null default '',
    paid_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
create index if not exists payments_org_idx on payments (org_id, created_at desc);
create unique index if not exists payments_provider_ref_idx on payments (provider, provider_ref) where provider_ref is not null;

create table if not exists coupons (
    code text primary key,                      -- stored upper-case
    percent_off integer check (percent_off between 1 and 100),
    amount_off integer check (amount_off > 0),  -- halalas
    plan_ids jsonb not null default '[]'::jsonb, -- empty = any paid plan
    max_redemptions integer,
    redeemed integer not null default 0,
    valid_until timestamptz,
    active boolean not null default true,
    created_at timestamptz not null default now(),
    check (percent_off is not null or amount_off is not null)
);

-- Every existing workspace gets a subscription row (Free).
insert into subscriptions (org_id, plan_id) select id, 'free' from organizations on conflict do nothing;

-- Row-level security
alter table plans enable row level security;
drop policy if exists plans_read on plans;
create policy plans_read on plans for select using (true);
grant select on plans to factory_app;

alter table coupons enable row level security;           -- no policy: only the backend owner role reads it
revoke all on coupons from factory_app;

do $$
declare t text;
begin
    foreach t in array array['subscriptions', 'usage_counters', 'payments'] loop
        execute format('alter table %I enable row level security', t);
        execute format('drop policy if exists org_isolation on %I', t);
        execute format('create policy org_isolation on %I using (org_id = app_current_org()) with check (org_id = app_current_org())', t);
        execute format('grant select, insert, update, delete on %I to factory_app', t);
    end loop;
    if exists (select 1 from pg_roles where rolname = 'anon') then
        execute 'revoke all on plans, coupons, subscriptions, usage_counters, payments from anon';
    end if;
    if exists (select 1 from pg_roles where rolname = 'authenticated') then
        execute 'revoke all on coupons, subscriptions, usage_counters, payments from authenticated';
    end if;
end$$;
