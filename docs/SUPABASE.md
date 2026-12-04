# Using Supabase Free as the database

The factory works with any PostgreSQL 15+. Supabase Free is a hosted option at no cost.

1. Create a project at https://supabase.com/dashboard (Free plan). Choose a region near you
   (e.g. `me-central-1` / `eu-central-1`) and save the database password.
2. *Connect* → *Session pooler* connection string (port **5432**, not the transaction pooler on 6543: the
   app uses `SET LOCAL ROLE` and session settings for row-level security). Put it in `.env`:
   ```
   DATABASE_URL=postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres
   ```
3. Run `python -m app.db.migrate` (manual install) or remove the `db` service and its dependency from
   `docker-compose.yml` and run `docker compose up -d`.

The migrations enable row-level security on every tenant table and revoke access from Supabase's
`anon` and `authenticated` roles, so the Supabase REST/GraphQL APIs cannot read your data; only the
backend (with the database password) can.

**Auth.** The dashboard uses its own login (bcrypt + signed httpOnly cookie) stored in the same database,
so it works identically with local Postgres and Supabase and keeps the frontend free of database keys.

**Free plan limits to know** (check https://supabase.com/pricing for current terms): 500 MB database,
and projects are **paused after 7 days without activity**. Supabase decides what counts as activity; if
your project gets paused (for example after your computer was off for a week), restore it from the Supabase
dashboard. Data is kept while paused. Videos and images are stored on your disk, never in the database. Free projects
have no automatic backups you can download: use `scripts/backup.sh` (see [OPERATIONS.md](OPERATIONS.md)).
