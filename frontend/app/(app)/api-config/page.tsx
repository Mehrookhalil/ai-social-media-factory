"use client";
import { useState } from "react";
import { Copy, Mail, Save, Send, Trash2 } from "lucide-react";
import { useMe } from "@/components/me";
import { api } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Badge, Card, ErrorBox, Field, PageHeader, Spinner, useAction, useToast } from "@/components/ui";

const GUIDE: Record<string, { title: string; idLabel: string; secretLabel: string; steps: string[]; links: [string, string][] }> = {
  youtube: {
    title: "YouTube (Google Cloud)", idLabel: "OAuth Client ID", secretLabel: "OAuth Client secret",
    steps: ["Create a project in Google Cloud Console and enable “YouTube Data API v3”.",
      "OAuth consent screen: External, add scopes youtube.upload and youtube.readonly, add yourself as a test user.",
      "Credentials → Create OAuth client ID → Web application → add the redirect URI shown below.",
      "Free quota: 10,000 units/day plus a separate bucket of about 100 uploads/day. Thumbnails need a verified YouTube channel (phone verification).",
      "While the consent screen is in Testing, refresh tokens expire after 7 days; publish the app (Google verification) for permanent access."],
    links: [["Google Cloud Console", "https://console.cloud.google.com/apis/library/youtube.googleapis.com"], ["Quota docs", "https://developers.google.com/youtube/v3/determine_quota_cost"]],
  },
  meta: {
    title: "Facebook Pages + Instagram (Meta)", idLabel: "App ID", secretLabel: "App secret",
    steps: ["Create a Business app at developers.facebook.com and add the use case “Manage everything on your Page”.",
      "In Facebook Login for Business settings, add the redirect URI below to Valid OAuth Redirect URIs.",
      "Facebook permissions (in that use case): pages_show_list, pages_read_engagement, pages_manage_posts, business_management.",
      "Instagram (optional): also add the Instagram use case with instagram_basic, instagram_content_publish, instagram_manage_insights. Your Instagram account must be Professional (Business or Creator) and linked to a Facebook Page. Then use Connect Instagram.",
      "In Development mode it works for accounts with a role on the app. For other accounts, submit App Review and complete Business Verification (both free)."],
    links: [["Meta for Developers", "https://developers.facebook.com/apps/"], ["Reels publishing", "https://developers.facebook.com/docs/video-api/guides/reels-publishing"]],
  },
  tiktok: {
    title: "TikTok", idLabel: "Client key", secretLabel: "Client secret",
    steps: ["Create an app at developers.tiktok.com, add Login Kit and Content Posting API with Direct Post enabled.",
      "Scopes: user.info.basic, user.info.stats, video.publish, video.upload, video.list.",
      "TikTok requires an HTTPS redirect URI. Free option: host the bridge page from docs/tiktok-bridge on GitHub Pages and set TIKTOK_REDIRECT_URI in .env to its address (or use a tunnel and set PUBLIC_API_URL).",
      "Until your app passes TikTok's audit, every post is private (SELF_ONLY) and limited to a few creators. Apply for the audit in the developer portal (free).",
      "Each post needs your privacy choice and consent; the queue shows a Confirm dialog for that."],
    links: [["TikTok for Developers", "https://developers.tiktok.com/apps/"], ["Content Posting API", "https://developers.tiktok.com/doc/content-posting-api-get-started"]],
  },
};

export default function ApiConfigPage() {
  const { data, error, loading, reload } = useApi<Record<string, any>>("/platform-config");
  const editable = Object.values(data || {}).some((c: any) => c?.editable);
  return (
    <>
      <PageHeader title="API Configuration" subtitle={editable ? "Platform-wide developer apps. Every workspace on this platform connects its own accounts through these apps; secrets are encrypted on the server." : "Publishing apps are set up by the platform administrator. You connect your own accounts on the Social Accounts page."} />
      <ErrorBox error={error} />
      <EmailCard />
      {loading && !data ? <Spinner /> : <div className="grid gap-6 xl:grid-cols-3">{Object.entries(GUIDE).map(([k, g]) => data?.[k] && <PlatformCard key={k} name={k} g={g} c={data[k]} onSaved={reload} />)}</div>}
    </>
  );
}

function PlatformCard({ name, g, c, onSaved }: { name: string; g: (typeof GUIDE)[string]; c: any; onSaved: () => void }) {
  const [id, setId] = useState(c.client_id);
  const [secret, setSecret] = useState("");
  const { busy, run } = useAction();
  const toast = useToast();
  const configured = c.configured;
  const badge = configured ? <Badge color="green">ready</Badge> : <Badge color="amber">not set up yet</Badge>;
  if (!c.editable) {
    return (
      <Card title={<span className="flex items-center gap-2">{g.title}{badge}</span>}>
        <p className="text-sm text-mute">{configured ? "You can connect your accounts for this platform on the Social Accounts page." : "The platform administrator has not set up this platform yet, so accounts cannot be connected for now."}</p>
      </Card>
    );
  }
  return (
    <Card title={<span className="flex items-center gap-2">{g.title}{badge}</span>}>
      <ol className="mb-4 list-decimal space-y-1 pl-5 text-sm text-mute">{g.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
      <div className="mb-4 flex flex-wrap gap-3 text-sm">{g.links.map(([l, u]) => <a key={u} href={u} target="_blank" rel="noreferrer" className="text-brand underline">{l}</a>)}</div>
      <div className="space-y-3">
        <Field label="Redirect URI (copy into the developer portal)">
          <div className="flex gap-2"><input readOnly className="input font-mono text-xs" value={c.redirect_uri} />
            <button className="btn btn-ghost" onClick={() => { navigator.clipboard.writeText(c.redirect_uri); toast("Copied"); }}><Copy className="h-4 w-4" /></button></div>
        </Field>
        {c.from_env && <p className="text-xs text-mute">Credentials are also set in the server .env file; values saved here take priority once both fields are filled.</p>}
        <Field label={g.idLabel}><input className="input" value={id} onChange={(e) => setId(e.target.value)} /></Field>
        <Field label={g.secretLabel} hint={c.has_secret ? "Stored encrypted. Leave blank to keep." : undefined}><input type="password" autoComplete="off" className="input" value={secret} onChange={(e) => setSecret(e.target.value)} /></Field>
        <button className="btn btn-primary" disabled={busy === "s"} onClick={async () => { if (await run("s", () => api.put(`/platform-config/${name}`, { client_id: id, ...(secret && { client_secret: secret }) }), "Saved")) { setSecret(""); onSaved(); } }}>
          {busy === "s" ? <Spinner /> : <Save className="h-4 w-4" />}Save</button>
      </div>
    </Card>
  );
}

const GMAIL_STEPS = [
  "Open myaccount.google.com with the Gmail account that should send the emails, go to Security, and turn on 2-Step Verification.",
  "Open myaccount.google.com/apppasswords, type a name such as “AI Factory” and click Create.",
  "Google shows a 16-letter password (like abcd efgh ijkl mnop). Copy it into “App password” below. You only see it once.",
  "Enter the same Gmail address as “Gmail address”, click Save, then Send test email and check that inbox.",
  "Free Gmail can send about 500 emails a day, which is plenty for sign-up codes and password resets.",
];

/** Install-wide outgoing email (only the installation administrator sees this). */
function EmailCard() {
  const { me } = useMe();
  const { data, reload } = useApi<any>(me?.is_superadmin ? "/auth/email-config" : null, [me?.is_superadmin]);
  const [f, setF] = useState<any>(null);
  const [pw, setPw] = useState("");
  const [advanced, setAdvanced] = useState(false);
  const { busy, run } = useAction();
  if (!me?.is_superadmin || !data) return null;
  const v = f || data;
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...v, [k]: e.target.value });
  const active = data.active_source !== "none";
  return (
    <Card className="mb-6" title={<span className="flex items-center gap-2"><Mail className="h-4 w-4" />Email for sign-up codes and password reset (Gmail, free)
      {active ? <Badge color="green">{`working: ${data.active_from}`}</Badge> : <Badge color="amber">not set up</Badge>}</span>}>
      <div className="grid gap-6 lg:grid-cols-2">
        <div>
          <p className="mb-2 text-sm text-mute">New accounts must confirm their email with a 6-digit code before they can sign in. Until this is set up, nobody new can sign up.</p>
          <ol className="list-decimal space-y-1 pl-5 text-sm text-mute">{GMAIL_STEPS.map((x, i) => <li key={i}>{x}</li>)}</ol>
          <div className="mt-3 flex flex-wrap gap-3 text-sm">
            <a className="text-brand underline" href="https://myaccount.google.com/signinoptions/twosv" target="_blank" rel="noreferrer">Turn on 2-Step Verification</a>
            <a className="text-brand underline" href="https://myaccount.google.com/apppasswords" target="_blank" rel="noreferrer">Create an App Password</a>
          </div>
          {data.active_source === "env" && <p className="mt-3 text-xs text-mute">Currently using SMTP settings from the server .env file. Values saved here take priority.</p>}
        </div>
        <div className="space-y-3">
          <Field label="Gmail address (sends the emails)"><input className="input" type="email" value={v.username} onChange={set("username")} placeholder="yourname@gmail.com" /></Field>
          <Field label="App password" hint={data.has_password ? "Stored encrypted. Leave blank to keep it." : "16 letters from Google, spaces are fine"}>
            <input className="input font-mono" type="password" autoComplete="off" value={pw} onChange={(e) => setPw(e.target.value)} /></Field>
          <Field label="Sender name shown in the inbox"><input className="input" value={v.from_name} onChange={set("from_name")} /></Field>
          <button type="button" className="text-xs text-mute underline" onClick={() => setAdvanced(!advanced)}>{advanced ? "Hide" : "Show"} advanced (other email providers)</button>
          {advanced && (
            <div className="grid grid-cols-3 gap-3">
              <Field label="SMTP server"><input className="input" value={v.host} onChange={set("host")} /></Field>
              <Field label="Port"><input className="input" type="number" value={v.port} onChange={set("port")} /></Field>
              <Field label="Security"><select className="input" value={v.security} onChange={set("security")}>
                <option value="starttls">STARTTLS</option><option value="ssl">SSL/TLS</option><option value="none">None</option></select></Field>
              <div className="col-span-3"><Field label="From address (if different from the login)"><input className="input" type="email" value={v.from_email} onChange={set("from_email")} /></Field></div>
            </div>
          )}
          <div className="flex flex-wrap gap-2 pt-1">
            <button className="btn btn-primary" disabled={busy === "save" || !v.username} onClick={async () => {
              if (await run("save", () => api.put("/auth/email-config", { host: v.host, port: Number(v.port), security: v.security, username: v.username,
                from_email: v.from_email || null, from_name: v.from_name, ...(pw && { password: pw }) }), "Email settings saved")) { setPw(""); setF(null); reload(); }
            }}>{busy === "save" ? <Spinner /> : <Save className="h-4 w-4" />}Save</button>
            <button className="btn btn-ghost" disabled={busy === "test" || !active} onClick={() => run("test", () => api.post("/auth/email-config/test", {}), `Test email sent to ${me.email}`)}>
              {busy === "test" ? <Spinner /> : <Send className="h-4 w-4" />}Send test email</button>
            {data.active_source === "dashboard" && <button className="btn btn-ghost" disabled={busy === "del"} onClick={async () => {
              if (confirm("Remove the saved email settings?") && await run("del", () => api.del("/auth/email-config"), "Removed")) { setF(null); reload(); }
            }}><Trash2 className="h-4 w-4" />Remove</button>}
          </div>
        </div>
      </div>
    </Card>
  );
}
