-- Worker / scheduler liveness (not tenant data). Lets the dashboard show whether automation is
-- actually running, since local automation only runs while the computer and worker are on.
create table system_heartbeats (
    name text primary key,
    last_seen timestamptz not null default now(),
    info jsonb not null default '{}'::jsonb
);
alter table system_heartbeats enable row level security;
create policy heartbeat_read on system_heartbeats for select using (true);
grant select on system_heartbeats to factory_app;
