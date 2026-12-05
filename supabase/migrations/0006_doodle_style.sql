-- Whiteboard "doodle" explainer style (hand-drawn icons, pencil hand, bullets, cartoon thumbnails).
alter table channels drop constraint if exists channels_video_style_check;
alter table channels add constraint channels_video_style_check
    check (video_style in ('faceless','animated','realistic','doodle'));
alter table videos drop constraint if exists videos_production_mode_check;
alter table videos add constraint videos_production_mode_check
    check (production_mode in ('faceless','animated','realistic','doodle'));
-- Style extras the writer produces alongside the script (e.g. the thumbnail idea).
alter table scripts add column if not exists meta jsonb not null default '{}'::jsonb;
