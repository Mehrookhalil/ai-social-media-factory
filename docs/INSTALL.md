# Installation

Minimum: 4 CPU cores, 8 GB RAM (16 GB recommended for an 8B LLM), 20 GB free disk. A GPU is optional
(faster Ollama; needed only for local Stable Diffusion). Windows, macOS and Linux all work.

## Option A: Docker (recommended)

1. Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) (free for personal use and
   small businesses) and [Python 3](https://www.python.org/downloads/) (only for the env script).
2. In this folder:
   ```bash
   python scripts/generate_env.py
   docker compose up -d --build
   ```
   This starts Postgres, runs the migrations, and starts the API (port 8000), the worker and the dashboard
   (port 3000). Ports are bound to 127.0.0.1 only.
3. Install Ollama on the host: https://ollama.com/download, then `ollama pull llama3.1:8b`.
   The containers reach it at `host.docker.internal:11434`.
   Prefer Ollama in Docker? `docker compose --profile ollama up -d`, set `OLLAMA_URL=http://ollama:11434`
   in `.env`, then `docker compose exec ollama ollama pull llama3.1:8b`.
4. Open http://localhost:3000 and create the administrator account. Then set up free Gmail sending in
   API Configuration > Email ([EMAIL.md](EMAIL.md)) so others can sign up and verify their email. To stop
   anyone else signing up, set `ALLOW_REGISTRATION=false` in `.env` and run `docker compose up -d`.

Update later: `git pull && docker compose up -d --build` (migrations run automatically).

## Option B: Manual install

### 1. Database
Install PostgreSQL 15+ (https://www.postgresql.org/download/) and create a database:
```sql
create user factory with password 'choose-a-password';
create database factory owner factory;
```
(The migration creates a `factory_app` role, so the user needs `CREATEROLE`, or run the first migration
as a superuser.) Or use Supabase Free: see [SUPABASE.md](SUPABASE.md).

### 2. FFmpeg, eSpeak NG and fonts
- **Ubuntu/Debian**: `sudo apt install ffmpeg espeak-ng fonts-noto-core libraqm0`
- **macOS** (Homebrew): `brew install ffmpeg espeak-ng libraqm` and install the Noto Sans, Noto Sans Arabic and
  Noto Nastaliq Urdu fonts from https://fonts.google.com/noto
- **Windows**: `winget install Gyan.FFmpeg` and the eSpeak NG installer from
  https://github.com/espeak-ng/espeak-ng/releases; install the Noto fonts above. If the tools are not on
  PATH, set `FFMPEG_BIN`, `FFPROBE_BIN`, `ESPEAK_BIN` in `.env`.

### 3. Backend (Python 3.12+)
```bash
python scripts/generate_env.py         # then edit DATABASE_URL in .env
cd backend
python -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m app.db.migrate               # creates tables, indexes, row-level security
uvicorn app.main:app --port 8000       # API (interactive docs at /api/docs)
python -m app.workers.run              # in a second terminal: scheduler + rendering + publishing
```

### 4. Frontend (Node.js 20+)
```bash
cd frontend
npm ci
npm run build && npm start             # http://localhost:3000   (npm run dev for development)
```
The dashboard proxies `/api/*` to `BACKEND_URL` (default `http://localhost:8000`), so the session cookie
stays first-party.

### 5. Ollama
Install from https://ollama.com/download and run `ollama pull llama3.1:8b`. Smaller machines:
`qwen2.5:3b` or `llama3.2:3b` (set the model under AI Provider Settings). Arabic/Urdu scripts are better
with `qwen2.5:7b`.

## First-time admin setup (in the dashboard)

1. **AI Provider Settings**: press *Test* on Ollama. Click *Download Kokoro voices* (natural English voices,
   about 350 MB once; they also download automatically the first time a video needs them). Optionally download a Piper voice
   (`en_GB-northern_english_male-medium` or `en_US-ljspeech-medium` are licence-safe). Arabic and Urdu use
   eSpeak NG out of the box. Voices marked *verify* need you to read their licence and tick *licence checked*.
2. Optional, free: add a [Pexels](https://www.pexels.com/api/) and/or [Pixabay](https://pixabay.com/api/docs/)
   key for real stock footage. Without keys, videos use animated branded backgrounds.
3. Optional: upload background music you are licensed to use (otherwise a synthesized pad is used).
4. **Budget Management**: keep *zero-paid mode* on unless you decide to use Claude.
5. **System Settings**: confirm time zone (Asia/Riyadh), daily production start time, health checks.
6. **Channel Management**: create channels, set schedules, link accounts.
7. **API Configuration** and **Social Accounts**: see [PLATFORMS.md](PLATFORMS.md).

## Running the tests
```bash
cd backend && pip install -r requirements-dev.txt
pytest -q          # needs Postgres on localhost (creates a factory_test database)
```

## Why not Remotion?
Remotion requires a paid company licence for organisations with more than 3 people, so rendering uses
FFmpeg + Pillow (both free for commercial use) instead.
