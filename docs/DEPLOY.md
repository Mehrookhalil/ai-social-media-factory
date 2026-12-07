# Go live: your factory on a public https address, free

This puts the whole factory (dashboard, API, worker, database, free Ollama AI) on an always-on cloud server
with its own https address, so it keeps posting on schedule when your computer is off and Meta, Google and
TikTok can send logins back to it.

| Piece | What we use | Cost |
|---|---|---|
| Server | Oracle Cloud **Always Free** Ampere A1 VM, 2 OCPU / 12 GB RAM, Ubuntu 24.04 | Free (card needed to sign up, not charged) |
| Address | Free **DuckDNS** subdomain, e.g. `bodyscribe.duckdns.org` | Free |
| https certificate | Caddy + Let's Encrypt, renewed automatically | Free |

Keep the Oracle account on the **Free Tier**. Do not click "Upgrade to Pay As You Go": that is the only way
it can ever charge you. Always Free limits (since June 2026): 2 OCPU and 12 GB RAM in total, 200 GB disk.
Rendering on 2 Arm cores is slower than a desktop PC (expect a few minutes per video) but it runs unattended.

## 1. Create the server (Oracle Cloud, about 15 minutes)

1. Sign up at https://signup.cloud.oracle.com. Pick a **home region** near you (e.g. Saudi Arabia West
   (Jeddah) or UAE East (Dubai)). It cannot be changed later.
2. Menu > Compute > Instances > **Create instance**.
   - Image: **Canonical Ubuntu 24.04**.
   - Shape: Change shape > Ampere > **VM.Standard.A1.Flex**, 2 OCPUs, 12 GB memory (shows "Always Free-eligible").
   - Networking: keep "Assign a public IPv4 address".
   - SSH keys: **Generate a key pair for me** and press **Save private key** (keep this file safe).
   - Boot volume: tick "Specify a custom boot volume size", **100 GB**.
   - Create. "Out of capacity"? Try another availability domain or try again later in the day.
3. Copy the instance's **Public IP address** from its page.
4. Open the web ports: on the instance page click the **Subnet** link > **Security Lists** > Default Security
   List > **Add Ingress Rules**: Source CIDR `0.0.0.0/0`, IP protocol TCP, Destination port range `80,443`. Save.

## 2. Get the free address (DuckDNS, 2 minutes)

1. Sign in at https://www.duckdns.org (with Google or GitHub).
2. Type a name (e.g. `bodyscribe`) and press **add domain**.
3. Paste your server's Public IP into **current ip** and press **update ip**.

## 3. Install the factory (one paste, 20 to 30 minutes of waiting)

Connect to the server from Windows PowerShell (replace the key file name and IP):

```powershell
ssh -i $HOME\Downloads\ssh-key-2026-12-07.key ubuntu@<PUBLIC-IP>
```

If Windows complains the key is "too open", run this once and try again:
`icacls $HOME\Downloads\ssh-key-2026-12-07.key /inheritance:r /grant:r "$($env:USERNAME):R"`

Then paste these lines on the server one at a time (the second one shows a code: open
https://github.com/login/device on your PC, type the code, approve):

```bash
sudo apt-get update && sudo apt-get install -y git gh
gh auth login --hostname github.com --git-protocol https --web
gh repo clone Mehrookhalil/ai-social-media-factory && cd ai-social-media-factory
bash scripts/server_setup.sh bodyscribe.duckdns.org
```

`server_setup.sh` installs Docker, opens ports 80/443 in the server's own firewall, adds swap, writes `.env`
with fresh secrets and the https settings (`--domain`), builds and starts everything with Caddy in front,
and downloads the `llama3.2:latest` model into the bundled Ollama.

## 4. First sign-in

1. Open `https://bodyscribe.duckdns.org` **straight away** and create your account. The first account is the
   owner. Sign-up is then closed to everyone else (`ALLOW_REGISTRATION=false`); set it to `true` in `.env`
   only if you want other people to make accounts.
2. The first-run screen asks for the Gmail App Password that sends sign-up codes (see `docs/EMAIL.md`).
3. In **API Configuration > AI providers**, Ollama's Server URL is `http://ollama:11434` (not
   `host.docker.internal` any more) and the model `llama3.2:latest`.
4. Copy `.env` off the server and keep it private (it holds the key that decrypts connected accounts):
   `scp -i <key> ubuntu@<PUBLIC-IP>:ai-social-media-factory/.env .`

## 5. Point the platform apps at the live address

The dashboard shows the exact addresses under **Social Accounts** (redirect URIs). With the example domain:

- **Google Cloud** (YouTube): OAuth client > Authorized redirect URIs > add
  `https://bodyscribe.duckdns.org/api/oauth/youtube/callback`. While the OAuth consent screen is in
  **Testing**, Google expires the login after 7 days; press **Publish app** (you can use it unverified for
  your own channels; Google shows an "unverified app" warning you can click through).
- **Meta**: App > Facebook Login for Business > Settings > Valid OAuth Redirect URIs > add
  `https://bodyscribe.duckdns.org/api/oauth/meta/callback`. App Settings > Basic > App Domains:
  `bodyscribe.duckdns.org`; Privacy Policy URL: `https://mehrookhalil.github.io/bodyscribe/privacy/`.
  Switch the app to **Live** so posts are visible to everyone (posting to Pages you admin needs no App Review).
- **TikTok**: keep the registered bridge redirect (no new review needed). In your `bodyscribe` GitHub Pages
  repo, edit `tiktok/callback/index.html` and change the `LOCAL_CALLBACK` line to
  `var LOCAL_CALLBACK = "https://bodyscribe.duckdns.org/api/oauth/tiktok/callback";`

Then reconnect each account on **Social Accounts** (tokens from your PC install do not move over).

## Everyday

- Update to the newest code: `cd ~/ai-social-media-factory && bash scripts/server_update.sh`
- See what is running: `sudo docker compose -f docker-compose.yml -f docker-compose.prod.yml ps`
- Logs: `sudo docker compose -f docker-compose.yml -f docker-compose.prod.yml logs -f --tail=100 worker`
- Backup database + videos: `sudo bash scripts/backup.sh docker` (writes `backups/<time>/`; copy it off with `scp`)
- Emergency stop of all rendering and posting: `GLOBAL_KILL_SWITCH=true` in `.env`, then `server_update.sh`

## Not working?

- **Browser says the site can't be reached**: check step 1.4 (Security List) and that DuckDNS shows the
  server's current IP. `server_setup.sh` prints a warning if the address does not match.
- **Certificate error**: Caddy retries by itself once the domain points at the server and ports are open;
  to retry at once: `sudo docker restart factory-caddy-1`. Logs:
  `sudo docker compose -f docker-compose.yml -f docker-compose.prod.yml logs caddy`.
- **Change the address later** (e.g. a new DuckDNS name): in `~/ai-social-media-factory` run
  `sed -i "s/old\.duckdns\.org/new.duckdns.org/g" .env`, then
  `sudo docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d`, and update the redirect URIs
  in step 5. Secrets and data are kept. Always pass both `-f` files: the prod file alone is incomplete.
- **Server stopped by itself**: Oracle may stop Always Free VMs that stay nearly idle for 7 days. Nothing is
  deleted: press **Start** on the instance page and everything comes back on its own.
