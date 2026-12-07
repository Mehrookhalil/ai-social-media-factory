#!/usr/bin/env python3
"""Switch an existing .env between your own computer only and a public https address (Cloudflare Tunnel).

    python scripts/set_public_url.py bodyscribe.dpdns.org   # public: https links, secure cookie, sign-up closed
    python scripts/set_public_url.py --local                # back to http://localhost (sign-up stays closed)

Then apply it:  docker compose up -d
Your secrets and keys in .env are kept; a copy of the old file is saved as .env.bak.
"""
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
env = ROOT / ".env"
if not env.exists():
    sys.exit("No .env yet. Run  python scripts/generate_env.py  first.")
arg = (sys.argv[1] if len(sys.argv) > 1 else "").strip().lower()
if not arg:
    sys.exit(__doc__)

if arg == "--local":
    web, api, secure = "http://localhost:3000", "http://localhost:8000", "false"
else:
    domain = re.sub(r"^https?://", "", arg).strip("/")
    if not re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+", domain):
        sys.exit("Give the bare address, e.g.  python scripts/set_public_url.py bodyscribe.dpdns.org")
    # The tunnel sends everything to the dashboard, which passes /api/* on to the API: one address for both.
    web = api = f"https://{domain}"
    secure = "true"

wanted = {
    "PUBLIC_WEB_URL": web,
    "PUBLIC_API_URL": api,
    # localhost stays allowed so the dashboard on this PC keeps working too.
    "CORS_ORIGINS": ",".join(dict.fromkeys([web, "http://localhost:3000"])),
    "COOKIE_SECURE": secure,
    # Only the accounts that already exist can sign in. Set to true by hand if you want others to sign up.
    "ALLOW_REGISTRATION": "false",
}
lines, seen = [], set()
for line in env.read_text().splitlines():
    key = line.split("=", 1)[0].strip()
    if key in wanted and not line.lstrip().startswith("#"):
        line = f"{key}={wanted[key]}"
        seen.add(key)
    lines.append(line)
lines += [f"{k}={v}" for k, v in wanted.items() if k not in seen]
shutil.copy2(env, env.with_name(".env.bak"))
env.write_text("\n".join(lines) + "\n")
for k, v in wanted.items():
    print(f"{k}={v}")
print("\nSaved. Now run:  docker compose up -d")
if arg != "--local":
    print(f"Add these login return addresses in Google Cloud and Meta (docs/PC-LIVE.md):\n"
          f"  {api}/api/oauth/youtube/callback\n  {api}/api/oauth/meta/callback")
