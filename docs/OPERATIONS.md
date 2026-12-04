# Operating the factory

## How automation runs
The **worker** (`python -m app.workers.run`, or the `worker` container) has three loops:
- **Scheduler** (every minute): from each organization's *production start time* (default 06:00 Riyadh) it
  queues each active channel's daily target, within the organization's daily (default 10) and monthly
  (default 300) limits. Keys like `produce:<channel>:<date>:<slot>` make duplicates impossible. It also
  queues analytics collection every N hours.
- **Production**: renders one video at a time: script → voice → visuals → render → QC → thumbnails →
  metadata → scheduled jobs. Videos that fail safety, copyright, duplicate or quality checks are **held**
  with the reasons shown in the Studio.
- **Publishing**: uploads due jobs. A job becomes *published* only when the platform confirms it.
  Temporary errors retry after 2, 10, 30, 120 and 360 minutes; permanent errors fail with the platform's
  message and a notification.

**Emergency stop** (top bar) pauses rendering and publishing for your organization immediately.
`GLOBAL_KILL_SWITCH=true` in `.env` stops everything.

## Local-only limits
Automation runs **only while the worker and your computer are running**. If the computer sleeps, missed
publishing slots are published when it wakes (they are not skipped), and that day's production catches up.
Disable sleep (or schedule wake) on the machine if you need posts at exact times. Rendering speed depends on
your CPU: roughly 10–40 s per 30-second Short on a modern laptop; long 16:9 videos take minutes.

## Free hosting options and their limits
Rendering needs FFmpeg, several GB of disk and real CPU, and the LLM needs RAM, so **free cloud tiers are not
suitable for the worker**. Practical setups at zero cost:
- **Everything on your computer** (recommended). Use a free tunnel only if you need TikTok OAuth.
- **Always-free VM** (e.g. Oracle Cloud Always Free Ampere A1, 4 cores / 24 GB at the time of writing; check
  current terms and that your region has capacity). Runs the whole Docker stack 24/7. Put the dashboard
  behind HTTPS (Caddy or Cloudflare Tunnel) and set `COOKIE_SECURE=true`.
- Database on **Supabase Free** with the app local: works, but remember the 500 MB cap and pausing.
Serverless free tiers (Vercel, Netlify, Render free) can host the dashboard only; they cannot run the
worker (time limits, no FFmpeg, sleeping instances).

## Backups and recovery
What to back up: the **database**, the **storage** folder (videos, thumbnails, voices, music) and the
**.env file** (its `TOKEN_ENCRYPTION_KEY` decrypts stored tokens and keys).

```bash
scripts/backup.sh docker          # Docker install
DATABASE_URL=... scripts/backup.sh   # manual install
```
Backups go to `./backups/<timestamp>/` (`factory.dump`, `storage.tgz`, `env.backup`). Copy them to an
external drive or private cloud storage. Schedule daily with cron / Task Scheduler.

Restore:
```bash
# database (Docker)
docker compose up -d db
docker compose exec -T db pg_restore -U factory -d factory --clean --if-exists < backups/<ts>/factory.dump
# storage (Docker volume)
docker run --rm -v factory_storage:/data -v "$PWD/backups/<ts>":/in alpine tar xzf /in/storage.tgz -C /data
# .env: restore the same file, otherwise reconnect all accounts and re-enter API keys
docker compose up -d
```
Manual install: `pg_restore -d "$DATABASE_URL" --clean --if-exists factory.dump` and extract
`storage.tgz` into `storage/`.

## Storage housekeeping
Rendered videos stay on disk for history and re-export. Delete old videos in the Studio (published ones are
kept as records but you can remove their files), and watch *Storage used* in Budget Management.
