-- 3D fitness style: an animated training mannequin with glowing muscles (Shorts and long workouts).
alter table channels drop constraint if exists channels_video_style_check;
alter table channels add constraint channels_video_style_check
    check (video_style in ('faceless','animated','realistic','doodle','fitness3d'));
alter table videos drop constraint if exists videos_production_mode_check;
alter table videos add constraint videos_production_mode_check
    check (production_mode in ('faceless','animated','realistic','doodle','fitness3d'));
