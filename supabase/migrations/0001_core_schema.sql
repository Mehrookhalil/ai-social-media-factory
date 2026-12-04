-- AI Social Media Factory: core schema
-- Works on Supabase Free PostgreSQL and on any PostgreSQL 14+ (local Docker / native).
-- Large media files are NEVER stored here: only paths on the storage backend.

create extension if not exists pgcrypto;

-- ---------------------------------------------------------------------------
-- Tenancy and users
-- ---------------------------------------------------------------------------
create table organizations (
    id uuid primary key default gen_random_uuid(),
    name text not null,
    timezone text not null default 'Asia/Riyadh',
    automation_paused boolean not null default false,       -- emergency stop
    paused_reason text,
    settings jsonb not null default '{}'::jsonb,             -- limits, budget, zero_paid_mode ...
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table users (
    id uuid primary key default gen_random_uuid(),
    email text not null,
    password_hash text,                                      -- null when using Supabase Auth only
    full_name text,
    is_active boolean not null default true,
    supabase_user_id uuid unique,
    created_at timestamptz not null default now(),
    last_login_at timestamptz
);
create unique index users_email_lower_uq on users (lower(email));

create table memberships (
    org_id uuid not null references organizations(id) on delete cascade,
    user_id uuid not null references users(id) on delete cascade,
    role text not null default 'owner' check (role in ('owner','admin','editor','viewer')),
    created_at timestamptz not null default now(),
    primary key (org_id, user_id)
);
create index memberships_user_idx on memberships(user_id);

-- ---------------------------------------------------------------------------
-- Channels
-- ---------------------------------------------------------------------------
create table channels (
    id uuid primary key default gen_random_uuid(),
    org_id uuid not null references organizations(id) on delete cascade,
    name text not null,
    niche text not null,
    description text not null default '',
    target_audience text not null default '',
    language text not null default 'en',
    brand jsonb not null default '{}'::jsonb,                -- {primary_color, secondary_color, accent_color, logo_path, font}
    default_voice jsonb not null default '{}'::jsonb,        -- {engine, voice_id, speed}
    video_style text not null default 'faceless' check (video_style in ('faceless','animated','realistic')),
    content_strategy text not null default '',
    daily_target integer not null default 1 check (daily_target between 0 and 100),
    is_active boolean not null default true,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (org_id, name)
);
create index channels_org_idx on channels(org_id);

create table channel_settings (
    channel_id uuid primary key references channels(id) on delete cascade,
    org_id uuid not null references organizations(id) on delete cascade,
    duration_min_sec integer not null default 30 check (duration_min_sec >= 5),
    duration_max_sec integer not null default 60 check (duration_max_sec <= 1800),
    aspect_ratio text not null default '9:16' check (aspect_ratio in ('9:16','16:9','1:1')),
    publish_schedule jsonb not null default '{}'::jsonb,     -- {"youtube":["09:00"], "tiktok":[...]}
    publish_days integer[] not null default '{0,1,2,3,4,5,6}', -- 0=Monday
    default_hashtags text[] not null default '{}',
    disclaimer text not null default '',
    cta text not null default '',
    rss_sources text[] not null default '{}',
    music_enabled boolean not null default true,
    subtitles_enabled boolean not null default true,
    subtitle_style jsonb not null default '{}'::jsonb,
    thumbnail_template text not null default 'bold',
    llm_provider text,                                       -- null = org default
    auto_publish boolean not null default true,
    require_review boolean not null default false,
    updated_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- Social accounts and encrypted tokens
-- ---------------------------------------------------------------------------
create table social_accounts (
    id uuid primary key default gen_random_uuid(),
    org_id uuid not null references organizations(id) on delete cascade,
    platform text not null check (platform in ('youtube','tiktok','facebook','instagram')),
    external_id text not null,
    name text not null,
    handle text,
    status text not null default 'connected' check (status in ('connected','expired','revoked','error')),
    scopes text[] not null default '{}',
    meta jsonb not null default '{}'::jsonb,
    token_expires_at timestamptz,
    last_published_at timestamptz,
    last_error text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (org_id, platform, external_id)
);
create index social_accounts_org_idx on social_accounts(org_id, platform);

create table oauth_tokens (
    id uuid primary key default gen_random_uuid(),
    org_id uuid not null references organizations(id) on delete cascade,
    social_account_id uuid not null unique references social_accounts(id) on delete cascade,
    access_token_enc text not null,                          -- Fernet ciphertext, never plaintext
    refresh_token_enc text,
    token_type text,
    expires_at timestamptz,
    refresh_expires_at timestamptz,
    updated_at timestamptz not null default now()
);

create table oauth_states (
    state text primary key,
    org_id uuid not null references organizations(id) on delete cascade,
    user_id uuid not null references users(id) on delete cascade,
    platform text not null,
    code_verifier text,
    created_at timestamptz not null default now()
);

create table channel_social_accounts (
    channel_id uuid not null references channels(id) on delete cascade,
    social_account_id uuid not null references social_accounts(id) on delete cascade,
    org_id uuid not null references organizations(id) on delete cascade,
    enabled boolean not null default true,
    primary key (channel_id, social_account_id)
);

-- ---------------------------------------------------------------------------
-- Content pipeline
-- ---------------------------------------------------------------------------
create table content_topics (
    id uuid primary key default gen_random_uuid(),
    org_id uuid not null references organizations(id) on delete cascade,
    channel_id uuid not null references channels(id) on delete cascade,
    title text not null,
    angle text not null default '',
    source text not null default 'ai' check (source in ('ai','manual','rss')),
    sources jsonb not null default '[]'::jsonb,              -- [{title,url,published_at}]
    status text not null default 'new' check (status in ('new','used','rejected')),
    fingerprint text not null,
    created_at timestamptz not null default now(),
    unique (channel_id, fingerprint)
);
create index content_topics_channel_idx on content_topics(channel_id, status);

create table scripts (
    id uuid primary key default gen_random_uuid(),
    org_id uuid not null references organizations(id) on delete cascade,
    channel_id uuid not null references channels(id) on delete cascade,
    topic_id uuid references content_topics(id) on delete set null,
    language text not null default 'en',
    title text not null default '',
    hook text not null default '',
    body text not null default '',
    cta text not null default '',
    full_text text not null,
    scenes jsonb not null default '[]'::jsonb,               -- [{text, visual_query, on_screen_text, chart?}]
    sources jsonb not null default '[]'::jsonb,
    provider text not null default 'manual',
    model text,
    status text not null default 'draft' check (status in ('draft','approved','needs_review','rejected','used')),
    checks jsonb not null default '{}'::jsonb,               -- duplicate + factual + safety results
    fingerprint text not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
create index scripts_channel_idx on scripts(channel_id, created_at desc);
create index scripts_fp_idx on scripts(org_id, fingerprint);

create table videos (
    id uuid primary key default gen_random_uuid(),
    org_id uuid not null references organizations(id) on delete cascade,
    channel_id uuid not null references channels(id) on delete cascade,
    script_id uuid references scripts(id) on delete set null,
    title text not null default '',
    status text not null default 'queued' check (status in
        ('queued','rendering','held','ready','scheduled','published','failed','cancelled')),
    production_mode text not null default 'faceless' check (production_mode in ('faceless','animated','realistic')),
    aspect_ratio text not null default '9:16',
    target_duration_sec integer,
    duration_sec numeric(10,2),
    width integer,
    height integer,
    file_path text,                                          -- relative to storage root
    subtitle_path text,
    file_size bigint,
    render_seconds numeric(10,2),
    qc jsonb not null default '{}'::jsonb,
    hold_reasons text[] not null default '{}',
    attributions jsonb not null default '[]'::jsonb,
    error text,
    production_date date,                                    -- org-local date it counts against
    slot_index integer,                                      -- n-th video of that channel/day
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
-- Duplicate production-job prevention: one video per channel/day/slot.
create unique index videos_channel_day_slot_uq on videos(channel_id, production_date, slot_index)
    where production_date is not null and slot_index is not null;
create index videos_org_status_idx on videos(org_id, status);
create index videos_channel_idx on videos(channel_id, created_at desc);

create table thumbnails (
    id uuid primary key default gen_random_uuid(),
    org_id uuid not null references organizations(id) on delete cascade,
    video_id uuid not null references videos(id) on delete cascade,
    kind text not null check (kind in ('youtube','vertical','square')),
    template text not null,
    params jsonb not null default '{}'::jsonb,
    file_path text not null,
    width integer not null,
    height integer not null,
    is_selected boolean not null default true,
    created_at timestamptz not null default now()
);
create index thumbnails_video_idx on thumbnails(video_id);

create table captions (
    id uuid primary key default gen_random_uuid(),
    org_id uuid not null references organizations(id) on delete cascade,
    video_id uuid not null references videos(id) on delete cascade,
    platform text not null check (platform in ('youtube','tiktok','facebook','instagram')),
    title text not null default '',
    description text not null default '',
    hashtags text[] not null default '{}',
    tags text[] not null default '{}',
    keywords text[] not null default '{}',
    category text,
    language text not null default 'en',
    updated_at timestamptz not null default now(),
    unique (video_id, platform)
);

create table media_assets (
    id uuid primary key default gen_random_uuid(),
    org_id uuid not null references organizations(id) on delete cascade,
    provider text not null,
    external_id text not null,
    kind text not null check (kind in ('video','photo','image','music')),
    source_url text,
    page_url text,
    local_path text,
    width integer,
    height integer,
    duration_sec numeric(10,2),
    author text,
    author_url text,
    license text,
    query text,
    created_at timestamptz not null default now(),
    unique (org_id, provider, external_id)
);

-- ---------------------------------------------------------------------------
-- Publishing
-- ---------------------------------------------------------------------------
create table publishing_jobs (
    id uuid primary key default gen_random_uuid(),
    org_id uuid not null references organizations(id) on delete cascade,
    video_id uuid not null references videos(id) on delete cascade,
    social_account_id uuid references social_accounts(id) on delete set null,
    platform text not null check (platform in ('youtube','tiktok','facebook','instagram')),
    scheduled_at timestamptz not null,
    status text not null default 'scheduled' check (status in
        ('scheduled','processing','published','failed','awaiting_manual','cancelled','held')),
    attempts integer not null default 0,
    max_attempts integer not null default 5,
    next_attempt_at timestamptz,
    idempotency_key text not null unique,
    external_id text,
    external_url text,
    platform_state jsonb not null default '{}'::jsonb,       -- resumable upload/session state
    last_error text,
    published_at timestamptz,
    locked_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
create index publishing_jobs_due_idx on publishing_jobs(status, scheduled_at);
create index publishing_jobs_org_idx on publishing_jobs(org_id, scheduled_at desc);
create index publishing_jobs_video_idx on publishing_jobs(video_id);

create table publishing_history (
    id bigserial primary key,
    org_id uuid not null references organizations(id) on delete cascade,
    job_id uuid not null references publishing_jobs(id) on delete cascade,
    event text not null,
    detail jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now()
);
create index publishing_history_job_idx on publishing_history(job_id, created_at);

-- ---------------------------------------------------------------------------
-- Analytics (only real metrics returned by platform APIs; null = not available)
-- ---------------------------------------------------------------------------
create table analytics (
    id bigserial primary key,
    org_id uuid not null references organizations(id) on delete cascade,
    channel_id uuid references channels(id) on delete cascade,
    social_account_id uuid references social_accounts(id) on delete cascade,
    publishing_job_id uuid references publishing_jobs(id) on delete cascade,
    platform text not null,
    scope text not null default 'post' check (scope in ('post','account')),
    external_id text,
    captured_at timestamptz not null default now(),
    views bigint,
    likes bigint,
    comments bigint,
    shares bigint,
    saves bigint,
    watch_time_sec bigint,
    followers bigint,
    raw jsonb not null default '{}'::jsonb
);
create index analytics_org_time_idx on analytics(org_id, captured_at desc);
create index analytics_job_idx on analytics(publishing_job_id, captured_at desc);

-- ---------------------------------------------------------------------------
-- Providers, usage, notifications, audit, tasks
-- ---------------------------------------------------------------------------
create table ai_providers (
    id uuid primary key default gen_random_uuid(),
    org_id uuid not null references organizations(id) on delete cascade,
    kind text not null check (kind in ('llm','tts','stock','image','platform')),
    name text not null,
    enabled boolean not null default false,
    is_paid boolean not null default false,
    config jsonb not null default '{}'::jsonb,               -- non-secret settings
    secret_enc text,                                         -- Fernet-encrypted API key / client secret
    priority integer not null default 100,
    updated_at timestamptz not null default now(),
    unique (org_id, kind, name)
);

create table api_usage (
    id bigserial primary key,
    org_id uuid not null references organizations(id) on delete cascade,
    provider text not null,
    kind text not null,
    operation text not null,
    units numeric(14,2) not null default 0,
    tokens_in integer,
    tokens_out integer,
    seconds numeric(12,2),
    bytes bigint,
    est_cost_usd numeric(12,6) not null default 0,
    created_at timestamptz not null default now()
);
create index api_usage_org_time_idx on api_usage(org_id, created_at desc);

create table notifications (
    id uuid primary key default gen_random_uuid(),
    org_id uuid not null references organizations(id) on delete cascade,
    level text not null default 'info' check (level in ('info','success','warning','error')),
    title text not null,
    body text not null default '',
    link text,
    read_at timestamptz,
    created_at timestamptz not null default now()
);
create index notifications_org_idx on notifications(org_id, created_at desc);

create table audit_logs (
    id bigserial primary key,
    org_id uuid references organizations(id) on delete cascade,
    user_id uuid references users(id) on delete set null,
    action text not null,
    entity text,
    entity_id text,
    detail jsonb not null default '{}'::jsonb,
    ip text,
    created_at timestamptz not null default now()
);
create index audit_logs_org_idx on audit_logs(org_id, created_at desc);

-- Durable Postgres-backed work queue (no Redis needed).
create table tasks (
    id uuid primary key default gen_random_uuid(),
    org_id uuid not null references organizations(id) on delete cascade,
    kind text not null,
    payload jsonb not null default '{}'::jsonb,
    status text not null default 'queued' check (status in ('queued','running','done','failed','cancelled')),
    run_at timestamptz not null default now(),
    attempts integer not null default 0,
    max_attempts integer not null default 3,
    locked_at timestamptz,
    locked_by text,
    last_error text,
    idempotency_key text unique,
    created_at timestamptz not null default now(),
    finished_at timestamptz
);
create index tasks_due_idx on tasks(status, run_at);
create index tasks_org_idx on tasks(org_id, created_at desc);
