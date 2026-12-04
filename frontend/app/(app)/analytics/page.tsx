"use client";
import { useMemo, useState } from "react";
import { Lightbulb, RefreshCw } from "lucide-react";
import { api, fmtDate, fmtNum } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { AreaSeries, Bars } from "@/components/charts";
import { Card, Empty, ErrorBox, Field, PageHeader, Spinner, Stat, useAction } from "@/components/ui";
import { useTz } from "@/components/me";

const iso = (d: Date) => d.toISOString().slice(0, 10);

/** ISO week (Mon) or month bucket for a YYYY-MM-DD string. */
function bucket(day: string, mode: "daily" | "weekly" | "monthly") {
  if (mode === "daily") return day;
  if (mode === "monthly") return day.slice(0, 7);
  const d = new Date(day + "T00:00:00Z");
  d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7));
  return "wk " + iso(d);
}

export default function AnalyticsPage() {
  const tz = useTz();
  const channels = useApi<any[]>("/channels").data || [];
  const niches = useApi<string[]>("/channels/niches").data || [];
  const [f, setF] = useState(() => ({ platform: "", channel_id: "", niche: "", start: iso(new Date(Date.now() - 30 * 86400e3)), end: iso(new Date()) }));
  const [mode, setMode] = useState<"daily" | "weekly" | "monthly">("daily");
  const qs = new URLSearchParams(Object.entries(f).filter(([, v]) => v) as [string, string][]).toString();
  const { data, error, loading, reload } = useApi<any>(`/analytics?${qs}`);
  const rec = useApi<any>("/analytics/recommendations");
  const { busy, run } = useAction();

  // Platforms report cumulative totals; gains per bucket = sum of daily gains.
  const series = useMemo(() => {
    const m: Record<string, { period: string; views_gain: number }> = {};
    for (const d of data?.series || []) {
      if (d.views_gain === null) continue;
      const k = bucket(d.date, mode);
      (m[k] ||= { period: k, views_gain: 0 }).views_gain += d.views_gain;
    }
    return Object.values(m);
  }, [data, mode]);
  const last = data?.series?.[data.series.length - 1];

  return (
    <>
      <PageHeader title="Analytics" subtitle="Numbers come only from the platforms' analytics APIs. Metrics a platform does not return stay blank."
        actions={<button className="btn btn-primary" disabled={busy === "r"} onClick={async () => (await run("r", () => api.post("/analytics/refresh"), "Collection queued; the worker fetches fresh numbers in a moment.")) && setTimeout(reload, 8000)}>
          {busy === "r" ? <Spinner /> : <RefreshCw className="h-4 w-4" />}Refresh from platforms</button>} />
      <Card className="mb-6">
        <div className="grid gap-3 md:grid-cols-5">
          <Field label="Platform"><select className="input" value={f.platform} onChange={(e) => setF({ ...f, platform: e.target.value })}><option value="">All</option>{["youtube", "tiktok", "facebook", "instagram"].map((p) => <option key={p}>{p}</option>)}</select></Field>
          <Field label="Channel"><select className="input" value={f.channel_id} onChange={(e) => setF({ ...f, channel_id: e.target.value })}><option value="">All</option>{channels.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></Field>
          <Field label="Niche"><select className="input" value={f.niche} onChange={(e) => setF({ ...f, niche: e.target.value })}><option value="">All</option>{niches.map((n) => <option key={n}>{n}</option>)}</select></Field>
          <Field label="From"><input type="date" className="input" value={f.start} onChange={(e) => setF({ ...f, start: e.target.value })} /></Field>
          <Field label="To"><input type="date" className="input" value={f.end} onChange={(e) => setF({ ...f, end: e.target.value })} /></Field>
        </div>
      </Card>
      <ErrorBox error={error} />
      {loading && !data ? <Spinner /> : !data?.has_data ? (
        <Empty>No analytics collected for this filter yet. Numbers appear after videos are published through a connected account and the worker collects stats (every few hours, or press Refresh).</Empty>
      ) : (<>
        <div className="mb-6 grid gap-4 md:grid-cols-4">
          <Stat label="Views (latest total)" value={fmtNum(last?.views)} />
          <Stat label="Likes" value={fmtNum(last?.likes)} />
          <Stat label="Comments" value={fmtNum(last?.comments)} />
          <Stat label="Shares" value={fmtNum(last?.shares)} hint="YouTube's Data API does not return shares" />
        </div>
        <div className="grid gap-6 xl:grid-cols-2">
          <Card title="New views" actions={<>{(["daily", "weekly", "monthly"] as const).map((m) => <button key={m} className={`btn ${mode === m ? "btn-primary" : "btn-ghost"}`} onClick={() => setMode(m)}>{m}</button>)}</>}>
            {series.length ? <AreaSeries data={series} x="period" y="views_gain" /> : <Empty>Need at least two days of snapshots to show growth.</Empty>}
          </Card>
          <Card title="Best channels (views)">
            {data.channels.length ? <Bars data={data.channels} x="channel" y="views" /> : <Empty>No data</Empty>}
          </Card>
        </div>
        <Card title="Best videos" className="mt-6">
          <div className="overflow-x-auto"><table className="tbl">
            <thead><tr><th>Video</th><th>Channel</th><th>Platform</th><th>Published</th><th>Views</th><th>Likes</th><th>Comments</th><th>Shares</th></tr></thead>
            <tbody>{data.top_videos.map((v: any) => (
              <tr key={v.job_id}><td>{v.url ? <a className="text-brand hover:underline" href={v.url} target="_blank" rel="noreferrer">{v.title}</a> : v.title}</td><td>{v.channel}</td><td className="capitalize">{v.platform}</td>
                <td className="whitespace-nowrap">{fmtDate(v.published_at, tz)}</td><td>{fmtNum(v.views)}</td><td>{fmtNum(v.likes)}</td><td>{fmtNum(v.comments)}</td><td>{fmtNum(v.shares)}</td></tr>
            ))}</tbody>
          </table></div>
        </Card>
      </>)}
      <Card title={<span className="flex items-center gap-2"><Lightbulb className="h-4 w-4" />Optimization recommendations</span>} className="mt-6">
        {rec.loading ? <Spinner /> : !rec.data?.enough_data ? (
          <Empty>Recommendations need real performance data from at least {rec.data?.needed ?? 5} posts (have {rec.data?.samples ?? 0}). Nothing is guessed.</Empty>
        ) : (<>
          {!rec.data.items.length ? <Empty>No clear pattern yet across {rec.data.samples} posts.</Empty> : (
            <ul className="space-y-3">{rec.data.items.map((r: any, i: number) => (
              <li key={i} className="rounded-lg border border-line p-3"><div className="text-xs font-medium uppercase text-mute">{r.area}</div><div className="font-medium">{r.recommendation}</div><div className="text-xs text-mute">{r.evidence}</div></li>
            ))}</ul>
          )}
          <p className="mt-3 text-xs text-mute">{rec.data.note}</p>
        </>)}
      </Card>
    </>
  );
}
