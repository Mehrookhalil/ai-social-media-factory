# AI Social Media Factory

Create faceless, animated or AI-visual short videos with a local LLM and free voices, render them on your
own computer with FFmpeg, make thumbnails and per-platform metadata, and publish them to **YouTube,
TikTok, Facebook Pages and Instagram** through the platforms' official APIs, all from one dashboard.

**Operating cost: SAR 0.** Everything required is free or open source and runs on your machine. Paid
services (Claude API) are optional, off by default, and blocked while *zero-paid mode* is on.

## What it does

| Area | How |
|---|---|
| Channels | Unlimited channels (tested with 20+), each with niche, language (EN/AR/UR), brand colors and logo, voice, style, duration, format, daily quota, publishing schedule and linked accounts |
| Research and scripts | Ollama (local LLM) writes topics, hooks, scripts, CTAs, titles, descriptions, hashtags. Optional RSS sources; figures not found in sources are flagged and held. Duplicate checker, safety checks, finance disclaimers. Manual topics and scripts supported |
| Voices | Kokoro-82M natural, human-like English voices (Apache-2.0, offline, default), Piper neural voices and eSpeak NG (Arabic, Urdu, last-resort fallback). Each voice shows its licence; non-commercial voices are blocked. Every video shows which engine narrated it, and a robotic fallback is held for review |
| Video | FFmpeg + Pillow: stock footage (Pexels/Pixabay, free keys), Ken Burns images, kinetic text, animated charts, optional local Stable Diffusion; burned-in subtitles (RTL-correct), logo, music with ducking, loudness to -14 LUFS. 9:16, 16:9, 1:1; 15 s to 10 min |
| Whiteboard style | "Whiteboard cartoon explainer" video style: a pencil hand draws cartoon doodles stroke by stroke (5,500 icons from Tabler Icons, MIT), handwritten titles, bullets that pop in exactly when the voice says them, recap and subscribe end card, plus an auto-made cartoon thumbnail (bold outlined title, sunburst, good-vs-bad labels, two characters). The AI writer plans hook, sections, recap and thumbnail idea; with Ollama it uses JSON schemas so small local models keep the format |
| Quality control | Resolution, codec, black frames, loudness, silence, duration and per-platform eligibility. Failing videos are held, never published |
| Thumbnails | 4 templates × 3 sizes, branded, editable in the dashboard |
| Publishing | YouTube Data API v3 resumable upload, TikTok Content Posting API (Direct Post), Meta Graph API Reels for Pages and Instagram. A job is marked **published only after the platform confirms it**. Retries with backoff, idempotency, emergency stop. No account connected → a ready-to-upload export package, and you confirm with the live URL |
| Scheduling | Per-platform times and days in your time zone (default Asia/Riyadh), daily/monthly limits, no duplicate jobs |
| Analytics | Real numbers from the platform APIs only; blank when a platform does not report a metric. Recommendations appear only after 5+ posts with data and never change settings automatically |
| Security | Login with httpOnly cookie, CSRF header, rate-limited login, Postgres row-level security per organization, OAuth tokens and API keys encrypted (Fernet), audit log |

## Quick start (Docker)

```bash
python scripts/generate_env.py        # creates .env with random secrets
docker compose up -d --build          # Postgres, API, worker, dashboard
```

Open http://localhost:3000 and create your account (sign-up with email verification: see [docs/EMAIL.md](docs/EMAIL.md) to set up free Gmail sending). Then:

1. Install [Ollama](https://ollama.com/download) and run `ollama pull llama3.1:8b` (or set the dashboard to another model).
2. **AI Provider Settings**: click *Download Kokoro voices* (one time, about 350 MB), then pick a voice per channel in Channel Management; optionally add free Pexels/Pixabay keys.
3. **Channel Management**: create channels.
4. **API Configuration** + **Social Accounts**: connect YouTube, Meta and TikTok (see [docs/PLATFORMS.md](docs/PLATFORMS.md)).

Without Docker, see [docs/INSTALL.md](docs/INSTALL.md).

> Automation runs only while the worker (and your computer) is running. See [docs/OPERATIONS.md](docs/OPERATIONS.md).
> To run it 24/7 on a free cloud server with its own https address, see [docs/DEPLOY.md](docs/DEPLOY.md).

## Documentation

- [docs/PC-LIVE.md](docs/PC-LIVE.md): go live from your own PC with a free Cloudflare Tunnel
- [docs/DEPLOY.md](docs/DEPLOY.md): go live for free (Oracle Cloud Always Free + DuckDNS + automatic https)
- [docs/INSTALL.md](docs/INSTALL.md): Docker and manual installation (backend, frontend, database, Ollama, FFmpeg, voices), admin setup
- [docs/SUPABASE.md](docs/SUPABASE.md): using Supabase Free as the database
- [docs/PLATFORMS.md](docs/PLATFORMS.md): what to create on Google, Meta and TikTok, approvals, quotas
- [docs/OPERATIONS.md](docs/OPERATIONS.md): daily operation, backups and recovery, free-hosting limits
- [docs/SECURITY.md](docs/SECURITY.md): security model
- [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)

## Project layout

```
backend/            FastAPI API, background worker, video pipeline, publishers (Python)
  app/api/          REST endpoints (/api/docs for interactive docs)
  app/pipeline/     TTS → visuals → FFmpeg render → QC → thumbnails
  app/providers/    LLM (Ollama, Claude), TTS (Kokoro, Piper, eSpeak), stock/AI visuals, platform publishers
  app/services/     content, scheduling, publishing, OAuth, analytics
  app/workers/run.py  scheduler + production + publishing loops
  tests/            pytest suite (needs a local Postgres)
frontend/           Next.js 15 + React 19 + Tailwind dashboard (15 sections, dark/light)
supabase/migrations SQL schema, indexes and row-level security
scripts/            generate_env.py, backup.sh
```

You own all code and data. Licence: your choice (no third-party code is copied into this repository;
dependencies keep their own open-source licences).
