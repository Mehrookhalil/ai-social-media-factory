#!/usr/bin/env python3
"""Create .env with fresh random secrets (run once). Never commit .env.

    python scripts/generate_env.py            # writes ./.env from .env.example (your own computer)
    python scripts/generate_env.py --domain factory.example.org
                                              # live server: https URLs, secure cookies, bundled Ollama,
                                              # sign-up closed after the first (owner) account
    python scripts/generate_env.py --force    # overwrite an existing .env (old secrets are lost:
                                              # stored OAuth tokens/API keys become unreadable)
"""
import base64
import os
import re
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
example, target = ROOT / ".env.example", ROOT / ".env"
if target.exists() and "--force" not in sys.argv:
    sys.exit(f"{target} already exists. Use --force to overwrite (this invalidates stored tokens).")

domain = ""
if "--domain" in sys.argv:
    i = sys.argv.index("--domain")
    domain = (sys.argv[i + 1] if i + 1 < len(sys.argv) else "").strip().lower()
    domain = re.sub(r"^https?://", "", domain).strip("/")
    if not re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+", domain):
        sys.exit("Give the bare domain, e.g.  --domain bodyscribe.duckdns.org")

values = {
    "SECRET_KEY": secrets.token_urlsafe(64),
    "TOKEN_ENCRYPTION_KEY": base64.urlsafe_b64encode(os.urandom(32)).decode(),  # Fernet key format
    "POSTGRES_PASSWORD": secrets.token_urlsafe(24),
}
# Values replaced on a live server (only when --domain is given).
server = {
    "DOMAIN": domain,
    "PUBLIC_API_URL": f"https://{domain}",
    "PUBLIC_WEB_URL": f"https://{domain}",
    "CORS_ORIGINS": f"https://{domain}",
    "COOKIE_SECURE": "true",
    # The first account can always sign up; everyone after that is refused unless you set this to true.
    "ALLOW_REGISTRATION": "false",
    "OLLAMA_URL": "http://ollama:11434",
    "OLLAMA_MODEL": "llama3.2:latest",
} if domain else {}

out, seen = [], set()
for line in example.read_text().splitlines():
    key = line.split("=", 1)[0].strip()
    if key in values and line.strip().endswith("="):
        line = f"{key}={values[key]}"
    elif key in server and not line.lstrip().startswith("#"):
        line = f"{key}={server[key]}"
        seen.add(key)
    out.append(line)
for key in server:
    if key not in seen:
        out.append(f"{key}={server[key]}")
text = "\n".join(out) + "\n"
text = text.replace("${POSTGRES_PASSWORD}", values["POSTGRES_PASSWORD"])
target.write_text(text)
try:
    os.chmod(target, 0o600)
except OSError:
    pass
print(f"Wrote {target}. Keep it private and back it up: losing TOKEN_ENCRYPTION_KEY means reconnecting accounts.")
if domain:
    print(f"Server settings written for https://{domain}")
