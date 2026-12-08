-- Live render progress shown in the Video Production Studio: {"stage","label","pct","started_at","updated_at"}.
alter table videos add column if not exists progress jsonb not null default '{}'::jsonb;
