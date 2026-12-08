-- Social integrations (SaaS stage 7).
-- 'awaiting_user': the platform has the video but the creator must finish it in the platform's own app
-- (TikTok "upload as draft" lands in the TikTok inbox). The worker keeps checking until it is posted.
alter table publishing_jobs drop constraint if exists publishing_jobs_status_check;
alter table publishing_jobs add constraint publishing_jobs_status_check check (status in
    ('scheduled','processing','published','failed','awaiting_manual','cancelled','held','awaiting_user'));

-- Webhooks (TikTok post.publish.*) find the job by the platform's publish id.
create index if not exists publishing_jobs_publish_id_idx
    on publishing_jobs ((platform_state->>'publish_id')) where platform_state ? 'publish_id';
