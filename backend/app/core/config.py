"""Application settings, loaded from environment variables / .env."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(REPO_DIR / ".env", BACKEND_DIR / ".env"), extra="ignore")

    app_name: str = "AI Social Media Factory"
    environment: str = "development"

    # Database: local Postgres or Supabase connection string (postgresql://...)
    database_url: str = "postgresql://postgres:postgres@localhost:5432/factory"

    # Security
    secret_key: str = Field(default="", description="JWT signing key (random 64+ chars)")
    token_encryption_key: str = Field(default="", description="Fernet key for OAuth tokens / API keys")
    access_token_minutes: int = 60 * 12
    cookie_secure: bool = False
    allow_registration: bool = True          # first user always allowed; disable after setup
    # Sign-up: new accounts must confirm their email (6-digit code or link) before they can sign in.
    require_email_verification: bool = True
    email_code_minutes: int = 30              # lifetime of verification / reset codes and links
    # Outgoing email (SMTP). Can also be set in the dashboard > API Configuration (that takes priority).
    # Gmail: host smtp.gmail.com, port 587, username = your Gmail address, password = a Gmail App Password.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_security: str = "starttls"           # starttls (port 587) | ssl (port 465) | none
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from_email: str = ""                 # defaults to smtp_username
    smtp_from_name: str = "AI Social Media Factory"
    cors_origins: str = "http://localhost:3000"

    # Public URLs (OAuth redirect URIs are built from this)
    public_api_url: str = "http://localhost:8000"
    public_web_url: str = "http://localhost:3000"

    # Storage
    storage_dir: Path = REPO_DIR / "storage"

    # Local AI
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1:8b"

    # Media tools
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"
    espeak_bin: str = "espeak-ng"
    # Kokoro model file: kokoro-v1.0.onnx (best quality, ~325 MB, ~750 MB RAM while speaking)
    # or kokoro-v1.0.int8.onnx (~90 MB, ~575 MB RAM, slightly less natural)
    kokoro_model_file: str = "kokoro-v1.0.onnx"
    tts_auto_download: bool = True            # download a channel's voice automatically on first use
    # Hold a video for review instead of publishing it with the robotic eSpeak voice when a natural
    # voice exists for its language
    hold_on_robotic_voice: bool = True
    render_preset: str = "veryfast"
    render_threads: int = 0

    # Workers
    worker_poll_seconds: float = 5.0
    scheduler_tick_seconds: float = 60.0
    global_kill_switch: bool = False          # hard stop for every org (env-level emergency stop)
    worker_heavy_threads: int = 1             # parallel video renders per worker (2 OCPU server: keep 1)
    worker_light_threads: int = 1             # analytics, research, account checks, script batches
    renders_per_workspace: int = 1            # one workspace cannot occupy every render slot
    task_lease_minutes: float = 10.0          # a running task whose lease is older than this is re-queued

    # Billing (Moyasar). Can also be set by the platform administrator on the Billing page (that takes priority).
    moyasar_secret_key: str = ""              # sk_test_... (sandbox) or sk_live_...
    moyasar_webhook_secret: str = ""          # the "Secret Token" of the webhook in the Moyasar dashboard

    # Platform app credentials (operator's own developer apps). Empty = integration inactive.
    google_client_id: str = ""
    google_client_secret: str = ""
    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_graph_version: str = "v25.0"
    # Optional comma-separated overrides of the permissions requested when connecting (blank = defaults).
    meta_facebook_scopes: str = ""
    meta_instagram_scopes: str = ""
    tiktok_client_key: str = ""
    tiktok_client_secret: str = ""
    # Optional fixed https redirect for TikTok (it rejects http://localhost). Point it at a free static
    # "bridge" page (e.g. GitHub Pages) that forwards ?code=&state= to PUBLIC_API_URL/api/oauth/tiktok/callback.
    tiktok_redirect_uri: str = ""

    @property
    def voices_dir(self) -> Path:
        return self.storage_dir / "voices"


@lru_cache
def get_settings() -> Settings:
    return Settings()
