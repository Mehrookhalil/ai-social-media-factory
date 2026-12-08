-- Automation reliability (SaaS stage 8).
-- * organizations.queue_priority: the plan's "priority" limit, kept in sync by the billing code, so the
--   worker can order work without re-deriving subscriptions inside the claim query.
-- * tasks.priority: per-task boost (a person pressed "Generate now" > automatic daily production).
-- * tasks.locked_at becomes a lease the worker renews every minute; a lease older than a few minutes means
--   the worker died, and the task goes back to the queue.
alter table organizations add column if not exists queue_priority integer not null default 0;
alter table tasks add column if not exists priority integer not null default 0;

update organizations o set queue_priority = coalesce((p.limits->>'priority')::int, 0)
from subscriptions s join plans p on p.id = s.plan_id
where s.org_id = o.id;

create index if not exists tasks_claim_idx on tasks (status, run_at) where status = 'queued';
create index if not exists tasks_running_org_idx on tasks (org_id, locked_at) where status = 'running';
alter table tasks add column if not exists started_at timestamptz;   -- last time a worker picked it up
