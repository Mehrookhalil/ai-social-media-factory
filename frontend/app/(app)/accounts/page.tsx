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
  { key: "tiktok", label: "TikTok", note: "Login Kit · Content Posting API (Direct Post)" },
];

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
      <div className="mb-6 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        {CONNECT.map((c) => (
          <Card key={c.key}>
            <div className="font-semibold">{c.label}</div>
            <div className="mb-3 text-xs text-mute">{c.note}</div>
            <button className="btn btn-primary" disabled={me?.role === "editor" || me?.role === "viewer"} onClick={() => connect(c.key)}>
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
              <Toggle checked={cfg.meta?.require_confirmation !== false} onChange={(v) => setCfg({ ...cfg, meta: { ...cfg.meta, require_confirmation: v } })} label="Ask me to confirm privacy for each post (required by TikTok's guidelines for public apps)" />
              <Toggle checked={!!cfg.meta?.audited} onChange={(v) => setCfg({ ...cfg, meta: { ...cfg.meta, audited: v } })} label="My TikTok app has passed the Content Posting audit" />
            </>)}
            {(cfg.platform === "facebook" || cfg.platform === "instagram") && <p className="text-sm text-mute">Reels are published publicly. Meta has no per-post privacy option for Reels via the API.</p>}
            <div className="flex justify-end gap-2">
              <button className="btn btn-ghost" onClick={() => setCfg(null)}>Cancel</button>
              <button className="btn btn-primary" onClick={async () => {
                const m = cfg.meta || {};
                const body = cfg.platform === "youtube" ? { privacy: m.privacy || "public" } : cfg.platform === "tiktok"
                  ? { privacy_level: m.privacy_level || "SELF_ONLY", require_confirmation: m.require_confirmation !== false, audited: !!m.audited } : {};
                if (await run("cfg", () => api.put(`/accounts/${cfg.id}/settings`, body), "Saved")) { setCfg(null); reload(); }
              }}>Save</button>
            </div>
          </div>
        </Modal>
      )}
    </>
  );
}
