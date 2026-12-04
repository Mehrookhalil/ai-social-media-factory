#!/usr/bin/env python3
"""Create .env with fresh random secrets (run once). Never commit .env.

    python scripts/generate_env.py            # writes ./.env from .env.example
    python scripts/generate_env.py --force    # overwrite an existing .env (old secrets are lost:
                                              # stored OAuth tokens/API keys become unreadable)
"""
import base64
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
example, target = ROOT / ".env.example", ROOT / ".env"
if target.exists() and "--force" not in sys.argv:
    sys.exit(f"{target} already exists. Use --force to overwrite (this invalidates stored tokens).")
values = {
    "SECRET_KEY": secrets.token_urlsafe(64),
    "TOKEN_ENCRYPTION_KEY": base64.urlsafe_b64encode(os.urandom(32)).decode(),  # Fernet key format
    "POSTGRES_PASSWORD": secrets.token_urlsafe(24),
}
out = []
for line in example.read_text().splitlines():
    key = line.split("=", 1)[0].strip()
    if key in values and line.strip().endswith("="):
        line = f"{key}={values[key]}"
    out.append(line)
text = "\n".join(out) + "\n"
text = text.replace("${POSTGRES_PASSWORD}", values["POSTGRES_PASSWORD"])
target.write_text(text)
try:
    os.chmod(target, 0o600)
except OSError:
    pass
print(f"Wrote {target}. Keep it private and back it up: losing TOKEN_ENCRYPTION_KEY means reconnecting accounts.")
