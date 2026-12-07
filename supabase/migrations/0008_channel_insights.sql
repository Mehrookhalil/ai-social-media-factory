-- Channel research: one row per analysis run of a connected account (YouTube, Facebook Page, TikTok).
-- report holds only data the platforms / free sources actually returned, plus AI title ideas built from it.
create table if not exists channel_insights (
    id uuid primary key default gen_random_uuid(),
    org_id uuid not null references organizations(id) on delete cascade,
    social_account_id uuid not null references social_accounts(id) on delete cascade,
    channel_id uuid references channels(id) on delete set null,
    platform text not null,
    status text not null default 'queued',      -- queued | running | done | failed
    step text not null default '',
    seeds text[] not null default '{}',
    report jsonb not null default '{}'::jsonb,
    error text,
    created_at timestamptz not null default now(),
    finished_at timestamptz
);
create index if not exists channel_insights_account_idx on channel_insights (social_account_id, created_at desc);

alter table channel_insights enable row level security;
drop policy if exists org_isolation on channel_insights;
create policy org_isolation on channel_insights
    using (org_id = app_current_org()) with check (org_id = app_current_org());
grant select, insert, update, delete on channel_insights to factory_app;

-- Titles picked from a channel analysis become topics with source 'research'.
alter table content_topics drop constraint if exists content_topics_source_check;
alter table content_topics add constraint content_topics_source_check
    check (source in ('ai','manual','rss','research'));
