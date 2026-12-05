-- Per-video extras: chapter timings, alternative titles, thumbnail variants for YouTube Test & Compare.
alter table videos add column if not exists meta jsonb not null default '{}'::jsonb;
