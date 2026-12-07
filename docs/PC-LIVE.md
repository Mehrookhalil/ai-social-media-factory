# Go live from your own PC with Cloudflare (free)

The factory keeps running on your Windows PC with Docker Desktop. A Cloudflare Tunnel gives it a public https
address without opening anything on your router. Cost: SAR 0.

Things to know:
- The site is only up while your PC is on, awake and Docker Desktop is running.
- Cloudflare only carries the dashboard. Rendering, AI and posting still use your PC.
- Sign-up is closed to strangers: only the accounts that already exist can sign in.

## Part 1: instant trial address (5 minutes)

In PowerShell:

```powershell
cd $HOME\ai-social-media-factory
git pull
python scripts/set_public_url.py --local
docker compose up -d
docker compose --profile quicktunnel up -d
docker compose logs quicktunnel
```

In the log, find the line with `https://<random-words>.trycloudflare.com` and open it on your phone.

Limits of the trial address: it changes every time Docker or the PC restarts, and Cloudflare does not
guarantee it stays up. Connect YouTube/Facebook/TikTok accounts from the PC (`http://localhost:3000`), not
from the trial address. Stop it with `docker compose stop quicktunnel`.

## Part 2: permanent address on a free domain

### 2.1 Free domain (DigitalPlat FreeDomain)
1. Go to https://dash.domain.digitalplat.org and create an account.
2. Register a name, e.g. `bodyscribe.dpdns.org`. Leave its nameservers for now.

### 2.2 Put the domain on Cloudflare (free plan)
1. Sign up at https://dash.cloudflare.com.
2. **Add a domain** > type `bodyscribe.dpdns.org` > choose the **Free** plan > continue.
3. Cloudflare shows two nameservers (like `xxx.ns.cloudflare.com`). Paste both into your domain's
   **Nameservers** on DigitalPlat and save.
4. Wait until Cloudflare marks the domain **Active** (usually minutes, at most 24 hours).

### 2.3 Create the tunnel
1. In Cloudflare: **Zero Trust** (or **Networking**) > **Tunnels** > **Create a tunnel** > **Cloudflared**.
   If asked to choose a Zero Trust plan, pick **Free** ($0).
2. Name it `factory` > Save. On the install screen choose **Docker** and copy the long token that comes after
   `--token` (only the token).
3. **Public hostname** (or "Route traffic"): leave Subdomain empty, Domain `bodyscribe.dpdns.org`,
   Service type **HTTP**, URL `web:3000`. Save.

### 2.4 Switch your PC to the permanent address

```powershell
cd $HOME\ai-social-media-factory
notepad .env
```
Find `CLOUDFLARE_TUNNEL_TOKEN=` (add it at the bottom if it is missing), paste the token after `=`, save, close.

```powershell
python scripts/set_public_url.py bodyscribe.dpdns.org
docker compose stop quicktunnel
docker compose up -d
docker compose --profile tunnel up -d
```
Open `https://bodyscribe.dpdns.org`. The tunnel shows **Healthy** in Cloudflare.

### 2.5 Point the logins at the new address
- **Google Cloud** > APIs & Services > Credentials > your OAuth client > Authorized redirect URIs > add
  `https://bodyscribe.dpdns.org/api/oauth/youtube/callback`. On the OAuth consent screen press **Publish app**
  (in Testing mode Google logs you out every 7 days).
- **Meta** app > Facebook Login for Business > Settings > Valid OAuth Redirect URIs > add
  `https://bodyscribe.dpdns.org/api/oauth/meta/callback`. App settings > Basic > App domains:
  `bodyscribe.dpdns.org`.
- **TikTok**: in your `bodyscribe` GitHub Pages repo, edit `tiktok/callback/index.html` and set
  `var LOCAL_CALLBACK = "https://bodyscribe.dpdns.org/api/oauth/tiktok/callback";`
- Then in the dashboard > **Social Accounts**, press Reconnect on each account.

## Keep it running
- Windows Settings > System > Power & battery > Screen and sleep: **When plugged in, put my device to sleep
  after: Never**.
- Docker Desktop > Settings > General: tick **Start Docker Desktop when you sign in to your computer**.
- The containers restart by themselves after a reboot once Docker Desktop is running.

## Go back to PC-only
```powershell
docker compose stop tunnel quicktunnel
python scripts/set_public_url.py --local
docker compose up -d
```
