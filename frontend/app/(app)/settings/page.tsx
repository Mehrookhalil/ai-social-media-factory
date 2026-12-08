"use client";
import { useEffect, useState } from "react";
import { CheckCircle2, Save, XCircle } from "lucide-react";
import { api, fmtBytes, fmtDate } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Badge, Card, Empty, ErrorBox, Field, PageHeader, Spinner, Toggle, useAction } from "@/components/ui";
import { useMe, useTz } from "@/components/me";
import { CountrySelect } from "@/components/auth";

const ZONES = ["Asia/Riyadh", "Asia/Dubai", "Asia/Karachi", "Asia/Kolkata", "Africa/Cairo", "Europe/London", "Europe/Istanbul", "America/New_York", "UTC"];

export default function SettingsPage() {
  const { data, error, loading, reload } = useApi<any>("/settings");
  const health = useApi<any>("/health");
  const tasks = useApi<any[]>("/tasks");
  const { run: taskRun } = useAction();
  const { me, refreshMe } = useMe();
  const isAdmin = me?.role === "owner" || me?.role === "admin";
  const audit = useApi<any[]>(isAdmin ? "/audit-logs" : null);
  const [s, setS] = useState<any | null>(null);
  const [pw, setPw] = useState({ current_password: "", new_password: "" });
  const { busy, run } = useAction();
  const tz = useTz();
  useEffect(() => { if (data) setS({ ...data }); }, [data]);

  const Ok = ({ ok }: { ok: boolean }) => ok ? <CheckCircle2 className="inline h-4 w-4 text-emerald-500" /> : <XCircle className="inline h-4 w-4 text-red-500" />;
  const h = health.data;
  return (
    <>
      <PageHeader title="System Settings" />
      <ErrorBox error={error} />
      <div className="grid gap-6 xl:grid-cols-2">
        <Card title="Organization">
          {loading || !s ? <Spinner /> : <div className="space-y-3">
            <Field label="Name"><input className="input" value={s.name} onChange={(e) => setS({ ...s, name: e.target.value })} /></Field>
            <Field label="Time zone (schedules, quotas and reports)"><input className="input" list="zones" value={s.timezone} onChange={(e) => setS({ ...s, timezone: e.target.value })} /><datalist id="zones">{ZONES.map((z) => <option key={z} value={z} />)}</datalist></Field>
            <Field label="Default LLM"><select className="input" value={s.default_llm} onChange={(e) => setS({ ...s, default_llm: e.target.value })}><option value="ollama">Ollama (local, free)</option><option value="claude">Claude (paid)</option></select></Field>
            <Field label="Daily production starts at" hint="The scheduler queues the day's quota from this time."><input type="time" className="input" value={s.production_start_time} onChange={(e) => setS({ ...s, production_start_time: e.target.value })} /></Field>
            <Field label="Analytics refresh interval (hours)"><input type="number" min={1} max={72} className="input" value={s.analytics_refresh_hours} onChange={(e) => setS({ ...s, analytics_refresh_hours: Number(e.target.value) })} /></Field>
            <Toggle checked={s.auto_publish} onChange={(v) => setS({ ...s, auto_publish: v })} label="Publish automatically (videos that fail safety, copyright or quality checks are always held)" />
            <div><button className="btn btn-primary" disabled={!isAdmin || busy === "s"} onClick={async () => {
              const body = { name: s.name, timezone: s.timezone, default_llm: s.default_llm, production_start_time: s.production_start_time, auto_publish: s.auto_publish, analytics_refresh_hours: s.analytics_refresh_hours };
              if (await run("s", () => api.put("/settings", body), "Settings saved")) { reload(); refreshMe(); }
            }}>{busy === "s" ? <Spinner /> : <Save className="h-4 w-4" />}Save</button></div>
          </div>}
        </Card>

        <Card title="System health" actions={<button className="btn btn-ghost" onClick={health.reload}>Re-check</button>}>
          {health.loading && !h ? <Spinner /> : h && <ul className="space-y-2 text-sm">
            <li><Ok ok={h.worker.online} /> Background worker {h.worker.online ? "running" : "offline"} {h.worker.last_seen && <span className="text-xs text-mute">(last seen {fmtDate(h.worker.last_seen, tz)})</span>}
              {!h.worker.online && <div className="text-xs text-mute">Start it with <code>python -m app.workers.run</code> (or <code>docker compose up -d worker</code>). Automation only runs while it and this computer are on.</div>}</li>
            <li><Ok ok={h.database} /> Database</li>
            <li><Ok ok={h.ffmpeg} /> FFmpeg</li>
            <li><Ok ok={h.espeak} /> eSpeak NG</li>
            <li><Ok ok={h.piper_voices.length > 0} /> Piper voices: {h.piper_voices.join(", ") || "none downloaded"}</li>
            <li><Ok ok={h.ollama.ok} /> Ollama {h.ollama.ok ? `(${h.ollama.models.join(", ") || "no models pulled"})` : <span className="text-xs text-red-500">{h.ollama.error}</span>}</li>
            <li><Ok ok={!h.kill_switch} /> Global kill switch {h.kill_switch ? "ON (GLOBAL_KILL_SWITCH in .env)" : "off"}</li>
            <li><Ok ok={!h.automation_paused} /> Automation {h.automation_paused ? "paused" : "active"}</li>
            {h.storage_dir && <li className="text-xs text-mute">Storage: {h.storage_dir} · {fmtBytes(h.disk_free_bytes)} free</li>}
          </ul>}
        </Card>

        <Card title="Change password">
          <div className="space-y-3">
            <Field label="Current password"><input type="password" className="input" value={pw.current_password} onChange={(e) => setPw({ ...pw, current_password: e.target.value })} /></Field>
            <Field label="New password (min 10 characters)"><input type="password" className="input" value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} /></Field>
            <button className="btn btn-primary" disabled={pw.new_password.length < 10 || busy === "pw"} onClick={async () => { if (await run("pw", () => api.post("/auth/password", pw), "Password changed")) setPw({ current_password: "", new_password: "" }); }}>Change password</button>
          </div>
        </Card>

        <AccountCards />

        <Card title="Background tasks" actions={<button className="btn btn-ghost" onClick={tasks.reload}>Refresh</button>}>
          <p className="mb-2 text-xs text-mute">Video renders and lighter jobs (analytics, research, account checks) run in separate lines, so a long render never blocks the rest. Higher plans and jobs you start yourself move forward in the line; everyone's waiting time counts too.</p>
          {!tasks.data?.length ? <Empty>No tasks yet.</Empty> : <div className="max-h-96 overflow-y-auto"><table className="tbl">
            <thead><tr><th>Created</th><th>Task</th><th>Status</th><th>Attempts</th><th>Details</th><th /></tr></thead>
            <tbody>{tasks.data.map((t) => <tr key={t.id}>
              <td className="whitespace-nowrap text-xs">{fmtDate(t.created_at, tz)}</td>
              <td>{t.label || t.kind}{t.priority > 0 && <div className="text-xs text-mute">started by you</div>}</td>
              <td><Badge>{t.status}</Badge></td>
              <td>{t.attempts}/{t.max_attempts}</td>
              <td className="max-w-xs text-xs">
                {t.status === "queued" && (t.waiting_until ? <span className="text-mute">retry {fmtDate(t.waiting_until, tz)}</span> : t.position ? <span className="text-mute">#{t.position} in the {t.lane === "heavy" ? "render" : "task"} line</span> : null)}
                {t.error && <div className="truncate text-red-500" title={t.last_error || ""}>{t.error}</div>}
              </td>
              <td className="whitespace-nowrap">
                {t.status === "queued" && <button className="btn btn-ghost" onClick={async () => (await taskRun("c" + t.id, () => api.post(`/tasks/${t.id}/cancel`), "Cancelled")) && tasks.reload()}>Cancel</button>}
                {["failed", "cancelled"].includes(t.status) && <button className="btn btn-ghost" onClick={async () => (await taskRun("r" + t.id, () => api.post(`/tasks/${t.id}/retry`), "Queued again")) && tasks.reload()}>Run again</button>}
              </td></tr>)}</tbody>
          </table></div>}
        </Card>
      </div>

      {isAdmin && <Card title="Audit log" className="mt-6">
        {audit.loading ? <Spinner /> : !audit.data?.length ? <Empty>No entries.</Empty> : <div className="max-h-96 overflow-y-auto"><table className="tbl">
          <thead><tr><th>Time</th><th>Action</th><th>Entity</th><th>Detail</th><th>IP</th></tr></thead>
          <tbody>{audit.data.map((a) => <tr key={a.id}><td className="whitespace-nowrap text-xs">{fmtDate(a.created_at, tz)}</td><td>{a.action}</td><td className="text-xs">{a.entity} {a.entity_id?.slice(0, 8)}</td><td className="max-w-md truncate text-xs"><code>{JSON.stringify(a.detail)}</code></td><td className="text-xs">{a.ip}</td></tr>)}</tbody>
        </table></div>}
      </Card>}
    </>
  );
}

/** The signed-in person's own account: profile, workspaces, sessions and deletion. */
function AccountCards() {
  const { me, refreshMe } = useMe();
  const ws = useApi<any[]>("/account/workspaces");
  const { busy, run } = useAction();
  const [p, setP] = useState<any | null>(null);
  const [del, setDel] = useState({ password: "", confirm: "" });
  useEffect(() => {
    if (me) setP({ first_name: me.first_name || "", last_name: me.last_name || "", company_name: me.company_name || "", country: me.country || "SA" });
  }, [me]);
  return (
    <>
      <Card title="Your profile">
        {!p ? <Spinner /> : <div className="space-y-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="First name"><input className="input" value={p.first_name} onChange={(e) => setP({ ...p, first_name: e.target.value })} /></Field>
            <Field label="Last name"><input className="input" value={p.last_name} onChange={(e) => setP({ ...p, last_name: e.target.value })} /></Field>
          </div>
          <Field label="Company (optional)"><input className="input" value={p.company_name} onChange={(e) => setP({ ...p, company_name: e.target.value })} /></Field>
          <Field label="Country"><CountrySelect value={p.country} onChange={(v) => setP({ ...p, country: v })} /></Field>
          <p className="text-xs text-mute">Email: {me?.email}</p>
          <button className="btn btn-primary" disabled={busy === "p" || !p.first_name || !p.last_name} onClick={async () => { if (await run("p", () => api.put("/account/profile", p), "Profile saved")) refreshMe(); }}>{busy === "p" ? <Spinner /> : <Save className="h-4 w-4" />}Save profile</button>
        </div>}
      </Card>

      <Card title="Workspaces and sessions">
        <div className="space-y-4">
          {(ws.data?.length || 0) > 1 && <Field label="Switch workspace">
            <select className="input" value={ws.data?.find((w) => w.current)?.id || ""} disabled={busy === "w"}
              onChange={async (e) => { if (await run("w", () => api.post("/account/switch-workspace", { org_id: e.target.value }), "Workspace switched")) window.location.href = "/"; }}>
              {ws.data?.map((w) => <option key={w.id} value={w.id}>{w.name} ({w.role})</option>)}
            </select></Field>}
          <div>
            <p className="mb-2 text-sm text-mute">Signs you out on every phone and computer, including this one. Use it if you think someone else has access to your account.</p>
            <button className="btn btn-ghost" disabled={busy === "lo"} onClick={async () => {
              if (!confirm("Sign out on all devices?")) return;
              if (await run("lo", () => api.post("/account/logout-all"))) window.location.href = "/login";
            }}>Sign out everywhere</button>
          </div>
        </div>
      </Card>

      {!me?.is_superadmin && <Card title="Delete account">
        <div className="space-y-3">
          <p className="text-sm text-mute">Permanently deletes your account. Workspaces where you are the only member are deleted too, with all their channels, videos, files and connected social accounts (their access is revoked). This cannot be undone.</p>
          <Field label="Your password"><input type="password" className="input" autoComplete="current-password" value={del.password} onChange={(e) => setDel({ ...del, password: e.target.value })} /></Field>
          <Field label="Type DELETE to confirm"><input className="input" value={del.confirm} onChange={(e) => setDel({ ...del, confirm: e.target.value })} /></Field>
          <button className="btn bg-red-600 text-white hover:bg-red-700" disabled={busy === "del" || del.confirm.trim().toUpperCase() !== "DELETE" || !del.password}
            onClick={async () => { if (await run("del", () => api.post("/account/delete", del))) window.location.href = "/signup"; }}>
            {busy === "del" ? <Spinner /> : null}Delete my account</button>
        </div>
      </Card>}
    </>
  );
}
