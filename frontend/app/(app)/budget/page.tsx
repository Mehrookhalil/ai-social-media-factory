"use client";
import { useEffect, useState } from "react";
import { Save, ShieldCheck } from "lucide-react";
import { api, fmtBytes, fmtNum } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Card, Empty, ErrorBox, Field, PageHeader, Spinner, Stat, Toggle, useAction } from "@/components/ui";

export default function BudgetPage() {
  const { data, error, loading, reload, setData } = useApi<any>("/budget");
  const [s, setS] = useState<any | null>(null);
  const { busy, run } = useAction();
  useEffect(() => { if (data) setS({ ...data.settings }); }, [data]);
  if (loading && !data) return <Spinner />;
  if (!data || !s) return <ErrorBox error={error} />;
  const save = async () => {
    if (!s.zero_paid_mode && data.settings.zero_paid_mode && !confirm("Turning off zero-paid mode allows paid providers you enable to spend money, up to your monthly budget cap. Continue?")) return;
    const body = Object.fromEntries(Object.entries(s).map(([k, v]) => [k, k === "zero_paid_mode" ? v : Number(v)]));
    await run("s", async () => setData(await api.put("/budget", body)), "Budget settings saved");
  };
  const pct = data.budget_used_pct;
  return (
    <>
      <PageHeader title="Budget Management" subtitle="The factory runs at SAR 0 by default. Nothing is ever purchased automatically." />
      <ErrorBox error={error} />
      <div className="mb-6 grid gap-4 md:grid-cols-4">
        <Stat label="Paid spend this month" value={`$${data.month_spend_usd.toFixed(2)}`} hint={pct !== null ? `${pct.toFixed(0)}% of $${data.settings.monthly_budget_usd} cap` : "No paid budget set"} />
        <Stat label="Videos today" value={`${data.videos_today} / ${data.settings.daily_video_limit}`} />
        <Stat label="Videos this month" value={`${data.videos_month} / ${data.settings.monthly_video_limit}`} />
        <Stat label="Storage used" value={fmtBytes(data.storage_bytes)} hint={`${fmtBytes(data.disk_free_bytes)} free on disk · limit ${data.settings.storage_limit_gb} GB`} />
      </div>
      <div className="grid gap-6 xl:grid-cols-2">
        <Card title="Limits">
          <div className="space-y-4">
            <div className="rounded-lg border border-line p-3">
              <Toggle checked={s.zero_paid_mode} onChange={(v) => setS({ ...s, zero_paid_mode: v })} label="Zero-paid mode (recommended)" />
              <p className="mt-1 text-xs text-mute">When on, every paid provider is disabled and cannot be enabled. Currently enabled paid providers: {data.paid_providers_enabled.length ? data.paid_providers_enabled.join(", ") : "none"}.</p>
            </div>
            <div className="grid gap-3 md:grid-cols-2">
              <Field label="Daily video limit (organization)"><input type="number" className="input" value={s.daily_video_limit} onChange={(e) => setS({ ...s, daily_video_limit: e.target.value })} /></Field>
              <Field label="Monthly video limit"><input type="number" className="input" value={s.monthly_video_limit} onChange={(e) => setS({ ...s, monthly_video_limit: e.target.value })} /></Field>
              <Field label="Monthly paid budget cap (USD)" hint="0 = no paid spend allowed even if zero-paid mode is off."><input type="number" step="0.01" className="input" value={s.monthly_budget_usd} onChange={(e) => setS({ ...s, monthly_budget_usd: e.target.value })} /></Field>
              <Field label="Warn at % of budget"><input type="number" className="input" value={s.budget_warning_pct} onChange={(e) => setS({ ...s, budget_warning_pct: e.target.value })} /></Field>
              <Field label="Max render minutes per day"><input type="number" className="input" value={s.max_render_minutes_per_day} onChange={(e) => setS({ ...s, max_render_minutes_per_day: e.target.value })} /></Field>
              <Field label="Storage limit (GB)"><input type="number" className="input" value={s.storage_limit_gb} onChange={(e) => setS({ ...s, storage_limit_gb: e.target.value })} /></Field>
            </div>
            <button className="btn btn-primary" disabled={busy === "s"} onClick={save}>{busy === "s" ? <Spinner /> : <Save className="h-4 w-4" />}Save</button>
          </div>
        </Card>
        <Card title="Usage this month">
          {!data.usage.length ? <Empty>No API usage recorded this month.</Empty> : (
            <div className="overflow-x-auto"><table className="tbl">
              <thead><tr><th>Provider</th><th>Kind</th><th>Calls</th><th>Tokens in/out</th><th>Seconds</th><th>Cost</th></tr></thead>
              <tbody>{data.usage.map((u: any, i: number) => (
                <tr key={i}><td>{u.provider}</td><td>{u.kind}</td><td>{fmtNum(u.calls)}</td><td>{u.tokens_in ? `${fmtNum(u.tokens_in)} / ${fmtNum(u.tokens_out)}` : "—"}</td><td>{u.seconds ? Math.round(u.seconds) : "—"}</td><td>{u.cost_usd ? `$${u.cost_usd.toFixed(4)}` : "free"}</td></tr>
              ))}</tbody>
            </table></div>
          )}
          <div className="mt-4 flex gap-2 rounded-lg bg-emerald-500/10 p-3 text-xs"><ShieldCheck className="h-4 w-4 shrink-0 text-emerald-500" />Free tiers in use: Ollama and Piper run locally; Pexels/Pixabay and the YouTube, Meta and TikTok APIs have no charge within their rate limits.</div>
        </Card>
      </div>
    </>
  );
}
