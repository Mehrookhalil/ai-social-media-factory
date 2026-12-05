-- Which voice engine actually narrated each video (kokoro / piper / espeak), the voice the channel asked
-- for, and why a fallback happened. Shown in the dashboard so a robotic fallback is never silent.
alter table videos add column if not exists voice jsonb not null default '{}'::jsonb;
