-- Video templates (SaaS stage 6): the channel remembers which reusable video template it uses
-- (cinematic documentary, news style, podcast style, ...). Empty = the channel's own settings as before.
alter table channels add column if not exists video_template text not null default '';
