"use client";
import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { ExternalLink, RefreshCw, Settings2, Unplug } from "lucide-react";
import { api, fmtDate } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Badge, Card, Empty, ErrorBox, Field, Modal, PageHeader, Spinner, Toggle, useAction } from "@/components/ui";
import { useMe, useTz } from "@/components/me";

const CONNECT = [
  { key: "youtube", label: "YouTube", note: "Google OAuth · YouTube Data API v3" },
  { key: "facebook", label: "Facebook Pages", note: "Meta Login · needs the “Manage everything on your Page” use case" },
  { key: "instagram", label: "Instagram", note: "Meta Login · needs the Instagram use case and a Professional account linked to a Page" },
  { key: "tiktok", label: "TikTok", note: "Login Kit · Content Posting API (direct post or draft to the TikTok app)" },
];
const LABEL: Record<string, string> = { youtube: "YouTube", facebook: "Facebook", instagram: "Instagram", tiktok: "TikTok" };

/** What works right now on each platform, and what to do about anything that doesn't. */
function IntegrationStatus({ onConnect }: { onConnect: (p: string) => void }) {
  const { data, error } = useApi<any>("/integrations");
  if (error) return <ErrorBox error={error} />;
  if (!data) return null;
  return (
    <Card title="Integration status" className="mb-6">
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        {data.platforms.map((p: any) => (
          <div key={p.platform} className="rounded-xl border border-line p-3 text-sm">
            <div className="mb-1 flex items-center justify-between font-semibold">{LABEL[p.platform]}
              {!p.app_configured ? <Badge color="gray">not set up</Badge> : p.needs_attention ? <Badge color="amber">{p.needs_attention} need attention</Badge> : p.accounts.length ? <Badge color="green">working</Badge> : <Badge color="gray">no accounts</Badge>}
            </div>
            {!p.app_configured && <p className="text-xs text-mute">The platform administrator has not added the {LABEL[p.platform]} app keys yet, so connecting is not possible.</p>}
            {p.app_configured && !p.approval.approved && <p className="text-xs text-amber-600">{p.approval.without}</p>}
            <ul className="mt-2 space-y-2">
              {p.accounts.map((a: any) => (
                <li key={a.id} className="text-xs">
                  <div className="flex items-center gap-2"><span className="font-medium">{a.name}</span><Badge>{a.state}</Badge></div>
                  {a.message && <div className="text-mute">{a.message}</div>}
                  {a.awaiting_you > 0 && <div className="text-amber-600">{a.awaiting_you} post(s) waiting for you to finish in the app</div>}
                  {a.failed_last_7_days > 0 && <div className="text-red-500">{a.failed_last_7_days} failed post(s) this week, see <a className="underline" href="/queue">Queue</a></div>}
                  {["reconnect", "connect"].includes(a.action) && <button className="mt-1 text-brand underline" onClick={() => onConnect(p.platform)}>Reconnect</button>}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </Card>
  );
}

/** Platform administrator: record which platform approvals the app has, so customers see accurate limits. */
function AdminApprovals() {
  const { data, reload } = useApi<any>("/admin/integrations/approvals");
  const { run } = useAction();
  if (!data) return null;
  return (
    <Card title="Platform approvals (administrator)" className="mt-6">
      <p className="mb-3 text-xs text-mute">Tick each one only after the platform has approved it. Customers see the limits that apply until then. Full steps are in docs/PLATFORMS.md.</p>
      <div className="space-y-4">
        {Object.entries(data.approvals).map(([k, a]: [string, any]) => (
          <div key={k}>
            <Toggle checked={!!data.values[a.flag]} label={a.label}
              onChange={async (v) => (await run(a.flag, () => api.put("/admin/integrations/approvals", { [a.flag]: v }), "Saved")) && reload()} />
            <p className="ml-12 text-xs text-mute">{a.how}</p>
          </div>
        ))}
      </div>
    </Card>
  );
}

function Banner() {
  const q = useSearchParams();
  const ok = q.get("connected"), err = q.get("error");
  if (ok) return <div className="mb-4 rounded-lg border border-emerald-500/40 bg-emerald-500/10 p-3 text-sm">Connected {ok}: {q.get("count") || 0} account(s) added or updated.
    {ok !== "instagram" && <> The app is now analyzing the channel first. <a className="font-semibold text-brand underline" href="/research">Open Channel Research</a> to watch it and get title ideas.</>}</div>;
  if (err) return <ErrorBox error={`Connection failed: ${err}`} />;
  return null;
}

export default function AccountsPage() {
  const { data, error, loading, reload } = useApi<any[]>("/accounts");
  const { busy, run } = useAction();
  const tz = useTz();
  const { me } = useMe();
  const [cfg, setCfg] = useState<any | null>(null);

  const connect = async (p: string) => {
    try {
      const r = await api.post<{ url: string }>(`/accounts/connect/${p}`);
      window.location.href = r.url;
    } catch (e) {
      alert((e as Error).message);
    }
  };
  const expiring = (iso?: string) => iso && new Date(iso).getTime() - Date.now() < 7 * 86400e3;

  return (
    <>
      <PageHeader title="Social Accounts" subtitle="Accounts are authorized with each platform's official OAuth. Tokens are encrypted on the server and never sent to the browser." />
      <Suspense><Banner /></Suspense>
      <ErrorBox error={error} />
      <IntegrationStatus onConnect={connect} />
      <div className="mb-6 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        {CONNECT.map((c) => (
          <Card key={c.key}>
            <div className="font-semibold">{c.label}</div>
            <div className="mb-3 text-xs text-mute">{c.note}</div>
            <button className="btn btn-primary" disabled={!["owner", "admin"].includes(me?.role || "")} onClick={() => connect(c.key)}>
              <ExternalLink className="h-4 w-4" />Connect
            </button>
          </Card>
        ))}
      </div>
      <p className="mb-4 text-xs text-mute">Connect needs the app credentials from API Configuration first. If a platform is not configured you will see the exact missing setting.</p>
      <Card title="Connected accounts">
        {loading && !data ? <Spinner /> : !data?.length ? <Empty>No accounts connected yet.</Empty> : (
          <div className="overflow-x-auto">
            <table className="tbl">
              <thead><tr><th>Account</th><th>Platform</th><th>Status</th><th>Authorization</th><th>Permissions</th><th>Last publish</th><th>Token expiry</th><th /></tr></thead>
              <tbody>
                {data.map((a) => (
                  <tr key={a.id}>
                    <td><div className="font-medium">{a.name}</div>{a.handle && <div className="text-xs text-mute">@{a.handle}</div>}{a.last_error && <div className="max-w-xs text-xs text-red-500">{a.last_error}</div>}</td>
                    <td className="capitalize">{a.platform}</td>
                    <td><Badge>{a.status}</Badge></td>
                    <td className="text-xs">
                      {a.status === "connected" ? "Authorized" : a.status === "expired" ? "Re-authorization needed" : "Not authorized"}
                      {a.platform === "tiktok" && <div className="text-mute">{a.meta?.audited ? "App audited (public posts)" : "Unaudited app: private posts only"}</div>}
                    </td>
                    <td className="text-xs">{(a.permissions || []).map((p: string) => <div key={p}>{p}</div>)}</td>
                    <td className="whitespace-nowrap text-xs">{fmtDate(a.last_published_at, tz)}</td>
                    <td className={`whitespace-nowrap text-xs ${expiring(a.token_expires_at) ? "text-amber-500" : ""}`}>{a.token_expires_at ? fmtDate(a.token_expires_at, tz) : "Long-lived / auto refresh"}</td>
                    <td className="whitespace-nowrap space-x-1">
                      <button className="btn btn-ghost" title="Refresh token" disabled={busy === "r" + a.id} onClick={async () => (await run("r" + a.id, () => api.post(`/accounts/${a.id}/refresh`), "Token checked")) && reload()}>{busy === "r" + a.id ? <Spinner /> : <RefreshCw className="h-4 w-4" />}</button>
                      <button className="btn btn-ghost" title="Reconnect" onClick={() => connect(a.platform)}><ExternalLink className="h-4 w-4" /></button>
                      <button className="btn btn-ghost" title="Settings" onClick={() => setCfg({ ...a })}><Settings2 className="h-4 w-4" /></button>
                      <button className="btn btn-danger" title="Disconnect" onClick={async () => confirm(`Disconnect ${a.name}? Tokens are revoked and deleted.`) && (await run("d" + a.id, () => api.del(`/accounts/${a.id}`), "Disconnected")) && reload()}><Unplug className="h-4 w-4" /></button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {me?.is_superadmin && <AdminApprovals />}
      {cfg && (
        <Modal open onClose={() => setCfg(null)} title={`Settings · ${cfg.name}`}>
          <div className="space-y-4">
            {cfg.platform === "youtube" && (
              <Field label="Upload privacy">
                <select className="input" value={cfg.meta?.privacy || "public"} onChange={(e) => setCfg({ ...cfg, meta: { ...cfg.meta, privacy: e.target.value } })}>
                  <option value="public">Public</option><option value="unlisted">Unlisted</option><option value="private">Private</option>
                </select>
              </Field>
            )}
            {cfg.platform === "tiktok" && (<>
              <Field label="Default privacy" hint="TikTok requires you to choose per post; this pre-fills the confirmation dialog.">
                <select className="input" value={cfg.meta?.privacy_level || "SELF_ONLY"} onChange={(e) => setCfg({ ...cfg, meta: { ...cfg.meta, privacy_level: e.target.value } })}>
                  {["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR", "SELF_ONLY"].map((p) => <option key={p}>{p}</option>)}
                </select>
              </Field>
              <Field label="How to post" hint="A draft lands in your TikTok inbox: you pick sounds and privacy and post from the TikTok app. Works before the app passes TikTok's audit.">
                <select className="input" value={cfg.meta?.post_mode || "direct"} onChange={(e) => setCfg({ ...cfg, meta: { ...cfg.meta, post_mode: e.target.value } })}>
                  <option value="direct">Post directly</option><option value="inbox">Send as draft to the TikTok app</option>
                </select>
              </Field>
              <Toggle checked={cfg.meta?.require_confirmation !== false} onChange={(v) => setCfg({ ...cfg, meta: { ...cfg.meta, require_confirmation: v } })} label="Ask me to confirm privacy for each post (required by TikTok's guidelines for public apps)" />
              <Toggle checked={!!cfg.meta?.audited} onChange={(v) => setCfg({ ...cfg, meta: { ...cfg.meta, audited: v } })} label="My TikTok app has passed the Content Posting audit" />
            </>)}
            {(cfg.platform === "facebook" || cfg.platform === "instagram") && <p className="text-sm text-mute">Reels are published publicly. Meta has no per-post privacy option for Reels via the API.</p>}
            <div className="flex justify-end gap-2">
              <button className="btn btn-ghost" onClick={() => setCfg(null)}>Cancel</button>
              <button className="btn btn-primary" onClick={async () => {
                const m = cfg.meta || {};
                const body = cfg.platform === "youtube" ? { privacy: m.privacy || "public" } : cfg.platform === "tiktok"
                  ? { privacy_level: m.privacy_level || "SELF_ONLY", require_confirmation: m.require_confirmation !== false, audited: !!m.audited, post_mode: m.post_mode || "direct" } : {};
                if (await run("cfg", () => api.put(`/accounts/${cfg.id}/settings`, body), "Saved")) { setCfg(null); reload(); }
              }}>Save</button>
            </div>
          </div>
        </Modal>
      )}
    </>
  );
}
