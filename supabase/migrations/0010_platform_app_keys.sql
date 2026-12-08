-- Platform-wide developer apps (Google/YouTube, Meta, TikTok).
--
-- Until now the keys typed on the API Configuration page were saved inside the workspace of whoever typed
-- them, so a new customer workspace could not connect any account. From now on they live in
-- system_settings (key 'platform_app:<platform>'), which only the platform administrator can change and
-- which customer sessions cannot read. This copies the keys the platform administrator already saved.
-- The secret stays encrypted with the same TOKEN_ENCRYPTION_KEY. Existing rows are left in place.
insert into system_settings (key, value, secret_enc)
select distinct on (p.name)
       'platform_app:' || p.name,
       jsonb_build_object('client_id', p.config ->> 'client_id'),
       p.secret_enc
from ai_providers p
join memberships m on m.org_id = p.org_id
join users u on u.id = m.user_id and u.is_superadmin
where p.kind = 'platform'
  and coalesce(p.config ->> 'client_id', '') <> ''
  and p.secret_enc is not null
order by p.name, p.updated_at desc
on conflict (key) do nothing;
