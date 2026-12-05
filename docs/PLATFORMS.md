# Connecting YouTube, Facebook, Instagram and TikTok

All four use **your own free developer app** and the platforms' official APIs. Enter each app's
credentials in the dashboard under **API Configuration** (or in `.env`), copy the redirect URI shown
there into the platform's console, then press **Connect** under **Social Accounts**.

Redirect URIs are `PUBLIC_API_URL` + `/api/oauth/<youtube|meta|tiktok>/callback`
(default `http://localhost:8000/...`).

Until a platform is connected, its jobs become **Manual upload** jobs: download the package (video,
thumbnail, caption, subtitles) from the queue, post it yourself, then paste the live URL to mark it
published.

---

## YouTube (Google Cloud): what you need to provide

**Provide:** OAuth Client ID and Client secret.

1. https://console.cloud.google.com → create a project → *APIs & Services* → *Library* → enable
   **YouTube Data API v3**.
2. *OAuth consent screen*: User type **External**; app name, support email; scopes
   `.../auth/youtube.upload` and `.../auth/youtube.readonly`; add your Google account as a **test user**.
3. *Credentials* → *Create credentials* → *OAuth client ID* → **Web application** → Authorized redirect URI:
   `http://localhost:8000/api/oauth/youtube/callback`.
4. Paste the ID/secret into API Configuration → Social Accounts → Connect YouTube → pick the channel.

**Limits and approvals.** Default quota 10,000 units/day; uploads draw from a separate bucket of about
100 uploads/day per project; setting a thumbnail costs 50 units and needs a phone-verified channel.
While the consent screen is in *Testing*, Google expires refresh tokens after **7 days** (you will be asked
to reconnect). To avoid that, *Publish app*; Google may then require verification of the sensitive
`youtube.upload` scope (free; needs a privacy policy URL and a short demo video). If YouTube ever
restricts uploads from your unaudited project to private, request an audit through the
[API Services audit form](https://support.google.com/youtube/contact/yt_api_form).
The factory marks uploads as *altered or synthetic content* (`containsSyntheticMedia`).

## Facebook Pages + Instagram (Meta): what you need to provide

**Provide:** App ID and App secret. **You need:** a Facebook Page you manage and, for Instagram, an
Instagram **Professional** (Business or Creator) account linked to that Page.

1. https://developers.facebook.com/apps → *Create app* → type **Business**, and add the use case
   **Manage everything on your Page**.
2. In *Facebook Login for Business* settings add the redirect URI
   `http://localhost:8000/api/oauth/meta/callback`.
3. **Facebook** (Connect "Facebook Pages") requests only: `pages_show_list`, `pages_read_engagement`,
   `pages_manage_posts`, `business_management`.
4. **Instagram** (optional, Connect "Instagram") additionally requests `instagram_basic`,
   `instagram_content_publish`, `instagram_manage_insights`. Add the Instagram use case to the app first,
   or Facebook shows "Invalid Scopes".
5. Paste the App ID/secret into API Configuration, then connect. Each Page (and, for Instagram, each
   linked Instagram account) appears as its own account.
6. To change the requested permissions, set `META_FACEBOOK_SCOPES` / `META_INSTAGRAM_SCOPES`
   (comma-separated) in `.env` and restart.

**Approvals.** In *Development* mode the app works for people who have a role on the app (you). That is
enough to run your own Pages. To use it with accounts of people who are not app admins/testers, submit
**App Review** for the permissions above and complete **Business Verification** (both free). Page tokens
obtained this way do not expire unless you change your password or remove the app.

**Limits.** Facebook Reels: 3 to 90 seconds, 9:16, up to 30 Reels per Page per 24 h. Instagram: up to 50
published posts per 24 h; Reels up to 15 minutes. The factory checks eligibility before publishing.

## TikTok: what you need to provide

**Provide:** Client key and Client secret, and an **https** redirect URI.

1. https://developers.tiktok.com → *Manage apps* → create an app. Add **Login Kit** and
   **Content Posting API** and turn on **Direct Post**.
2. Scopes: `user.info.basic`, `user.info.stats`, `video.publish`, `video.upload`, `video.list`.
3. TikTok does not accept `http://localhost` redirect URIs. Two free options:
   - **Bridge page (no tunnel, fixed address).** Host `docs/tiktok-bridge/callback/index.html` on any free
     https static host (for example GitHub Pages at `https://<you>.github.io/<repo>/tiktok/callback/`), register
     that address as the redirect URI in TikTok, and set `TIKTOK_REDIRECT_URI` in `.env` to exactly the same
     address. After you approve on TikTok, the page forwards `code` and `state` to
     `http://localhost:8000/api/oauth/tiktok/callback` in your own browser. Edit `LOCAL_CALLBACK` in the page if
     your backend is not on `localhost:8000`.
   - **Tunnel.** [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/do-more-with-tunnels/trycloudflare/)
     (`cloudflared tunnel --url http://localhost:8000`), set `PUBLIC_API_URL` to the https URL, restart, and
     register `https://<tunnel>/api/oauth/tiktok/callback`. A quick tunnel URL changes on every start.
4. Submit the app for review in the portal, then Connect TikTok in Social Accounts.

**Audit.** Until TikTok audits your app for Direct Post, **all posts are private (SELF_ONLY)** and only a
limited number of accounts can post. After passing the audit, tick *My TikTok app has passed the audit* in
the account settings. TikTok's guidelines require the user to choose privacy and agree to the Music Usage
Confirmation **for each post**, so TikTok jobs wait in the queue as *Needs confirmation* until you press
Confirm. Posts are labelled AI-generated.

**Limits.** About 6 upload initialisations per minute per user, and a daily cap on posts per creator set by
TikTok; the dialog shows the account's max video length.

---

## Optional services

| Service | Cost | What to provide |
|---|---|---|
| Pexels | Free (200 req/h, 20k/month) | API key from https://www.pexels.com/api/ |
| Pixabay | Free (100 req/min) | API key from https://pixabay.com/api/docs/ |
| Claude (Anthropic) | **Paid**, per token | API key from https://console.anthropic.com. Turn off zero-paid mode and set a monthly cap first |
| Local Stable Diffusion | Free, needs a GPU | AUTOMATIC1111 WebUI started with `--api` |
