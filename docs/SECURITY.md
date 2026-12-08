# Security model

- **Secrets stay on the server.** OAuth access/refresh tokens, platform app secrets and API keys are
  encrypted with Fernet (`TOKEN_ENCRYPTION_KEY`) before they are stored, are never returned by the API
  (only a masked hint) and never reach the browser. `.env` is git-ignored; `scripts/generate_env.py`
  creates random keys with file mode 600.
- **Authentication.** bcrypt password hashes; a signed JWT in an httpOnly, SameSite=Strict cookie
  (`COOKIE_SECURE=true` behind HTTPS). Every state-changing request must carry the `X-Factory-Client`
  header (CSRF protection). Login is rate-limited. Workspace roles: owner > admin > publisher > editor > analyst (publish, approve and schedule need publisher; team, settings and social accounts need admin). "Sign out everywhere" and password changes end older sessions. Invitations store only a hash of the link token and expire after 7 days. Account deletion removes workspaces where the person is the only member, revoking their social accounts first.
- **Tenant isolation.** Every request runs in a transaction that switches to the restricted `factory_app`
  database role and sets the organization id; Postgres row-level security policies then allow only that
  organization's rows, even if application code had a bug. Files are stored under `storage/orgs/<org>/`
  and served only to that organization.
- **OAuth.** `state` stored server-side and single-use (Google with PKCE). Tokens are refreshed
  automatically and revoked at the platform on disconnect where the platform supports it.
- **Publishing integrity.** Idempotency keys on every production task and publishing job; a job is marked
  published only on a platform confirmation (or a URL you paste for manual uploads). Retries are capped.
- **Money.** Zero-paid mode disables paid providers. With it off, Claude calls are checked against the
  monthly cap before each call. Nothing is purchased or subscribed automatically.
- **Audit log** of sign-ins, settings, provider, account, channel and video actions (System Settings).
- **Network exposure.** Docker binds ports to 127.0.0.1. If you expose the dashboard, use HTTPS, set
  `COOKIE_SECURE=true`, `ALLOW_REGISTRATION=false`, and a strong password.

Report of checks done during development: path traversal on file and music endpoints, cross-tenant access
over the API (tests), secrets absent from API responses (tests), paid provider blocked in zero-paid mode
(tests), task retry backoff (tests).
