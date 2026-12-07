"use client";
import { Suspense, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { AlertTriangle, CheckCircle2, ExternalLink, Lightbulb, RefreshCw, Search, TrendingUp, XCircle } from "lucide-react";
import { api, fmtDate, fmtNum } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Badge, Card, Empty, ErrorBox, Field, PageHeader, Spinner, Stat, useAction } from "@/components/ui";
import { useTz } from "@/components/me";

const PLATFORM: Record<string, string> = { youtube: "YouTube", facebook: "Facebook Page", tiktok: "TikTok" };

export default function ResearchPage() {
  return <Suspense fallback={<Spinner />}><Research /></Suspense>;
}

function Research() {
  const q = useSearchParams();
  const overview = useApi<any[]>("/insights/overview");
  const [accId, setAccId] = useState<string>("");
  const accounts = overview.data || [];
  useEffect(() => {
    if (!accId && accounts.length) setAccId(q.get("account") && accounts.some((a) => a.account.id === q.get("account")) ? q.get("account")! : accounts[0].account.id);
  }, [accounts, accId, q]);
  const current = accounts.find((a) => a.account.id === accId);
  const latestId = current?.latest?.id;
  const insight = useApi<any>(latestId ? `/insights/${latestId}` : null, [current?.latest?.status]);
  const reloadOverview = overview.reload;
  const running = current?.latest && ["queued", "running"].includes(current.latest.status);

  // While an analysis is running, refresh every 4 seconds so the steps show live.
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => { reloadOverview(); }, 4000);
    return () => clearInterval(t);
  }, [running, reloadOverview]);

  return (
    <>
      <PageHeader title="Channel Research"
        subtitle="When you connect a channel, the app first analyzes all of its videos, then checks what people search for in your niche, and only then suggests titles. Every number comes from the platform or a free public source." />
      <ErrorBox error={overview.error} />
      {overview.loading && !overview.data ? <Spinner /> : !accounts.length ? (
        <Empty>No YouTube, Facebook Page or TikTok account is connected yet. <Link className="text-brand underline" href="/accounts">Connect one in Social Accounts</Link> and the analysis starts automatically.</Empty>
      ) : (
        <>
          <div className="mb-6 flex flex-wrap gap-2">
            {accounts.map((a) => (
              <button key={a.account.id} onClick={() => setAccId(a.account.id)}
                className={`btn ${a.account.id === accId ? "btn-primary" : "btn-ghost"}`}>
                {a.account.name} <span className="text-xs opacity-75">· {PLATFORM[a.account.platform]}</span>
                {a.latest && <Badge>{a.latest.status}</Badge>}
              </button>
            ))}
          </div>
          {current && <RunBar key={current.account.id} entry={current} onQueued={() => overview.reload()} />}
          {!current?.latest ? <Empty>This account has not been analyzed yet. Press “Analyze channel”.</Empty>
            : running ? <Progress latest={current.latest} />
            : current.latest.status === "failed" ? <ErrorBox error={`The analysis stopped: ${current.latest.error}`} />
            : insight.loading && !insight.data ? <Spinner />
            : insight.data ? <Report ins={insight.data} linked={current.linked_channel} /> : null}
        </>
      )}
    </>
  );
}

function RunBar({ entry, onQueued }: { entry: any; onQueued: () => void }) {
  const { busy, run } = useAction();
  const [seeds, setSeeds] = useState<string>((entry.latest?.seeds || []).join(", "));
  const tz = useTz();
  return (
    <Card className="mb-6">
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-[260px] flex-1">
          <Field label="Niche keywords (optional, up to 3, comma separated)"
            hint={entry.linked_channel ? `Also uses the niche of your channel “${entry.linked_channel.name}”: ${entry.linked_channel.niche}` : "Tip: link this account to a channel in Channel Management so its niche is used automatically."}>
            <input className="input" placeholder="e.g. sleep health, stress, gut health" value={seeds} onChange={(e) => setSeeds(e.target.value)} />
          </Field>
        </div>
        <button className="btn btn-primary" disabled={busy === "run"} onClick={async () => {
          const list = seeds.split(",").map((s) => s.trim()).filter(Boolean).slice(0, 3);
          if (await run("run", () => api.post("/insights/run", { social_account_id: entry.account.id, seeds: list }), "Analysis started")) onQueued();
        }}>
          {busy === "run" ? <Spinner /> : <RefreshCw className="h-4 w-4" />}{entry.latest ? "Analyze again" : "Analyze channel"}
        </button>
      </div>
      {entry.latest && <p className="mt-2 text-xs text-mute">Last analysis: {fmtDate(entry.latest.created_at, tz)}. Each run uses about 300–400 of your 10,000 free daily YouTube API units.</p>}
    </Card>
  );
}

const STEPS = ["Reading your channel and every recent video", "Finding your top performers and patterns",
  "Checking what ranks in your niche on YouTube", "Collecting real YouTube search suggestions", "Checking Google Trends",
  "Writing title ideas with your AI writer"];

function Progress({ latest }: { latest: any }) {
  const idx = STEPS.indexOf(latest.step);
  return (
    <Card title="Analyzing your channel…">
      <ol className="space-y-2 text-sm">
        {STEPS.map((s, i) => (
          <li key={s} className="flex items-center gap-2">
            {i < idx ? <CheckCircle2 className="h-4 w-4 text-emerald-500" /> : i === idx ? <Spinner /> : <span className="h-4 w-4 rounded-full border border-line" />}
            <span className={i === idx ? "font-semibold" : i < idx ? "text-mute" : "text-mute/70"}>{s}</span>
          </li>
        ))}
      </ol>
      {idx < 0 && <p className="mt-3 text-sm text-mute">{latest.step || "Waiting for the worker"}… The worker picks this up within a minute.</p>}
      <p className="mt-3 text-xs text-mute">Writing titles with the local AI on the server can take a few minutes.</p>
    </Card>
  );
}

function Report({ ins, linked }: { ins: any; linked: any }) {
  const r = ins.report || {};
  const own = r.own || {};
  const ch = r.channel || {};
  const tz = useTz();
  return (
    <div className="space-y-6">
      <div className="text-xs text-mute">Analysis from {fmtDate(ins.finished_at || ins.created_at, tz)} · keywords used: {(r.seeds || []).join(", ") || "none"}</div>
      {[...(r.notes || []), ...(own.notes || [])].map((n: string) => (
        <div key={n} className="flex gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm"><AlertTriangle className="h-4 w-4 shrink-0 text-amber-500" />{n}</div>
      ))}

      <Card title="1. Your channel">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Stat label="Subscribers / followers" value={fmtNum(ch.subscribers)} />
          <Stat label="Videos analyzed" value={fmtNum(own.video_count)} hint={ch.video_count != null ? `${fmtNum(ch.video_count)} on the channel` : undefined} />
          <Stat label="Total views (analyzed)" value={fmtNum(own.total_views)} hint={own.median_views != null ? `Median ${fmtNum(own.median_views)} per video` : undefined} />
          <Stat label="Engagement" value={own.median_engagement_rate != null ? `${own.median_engagement_rate}%` : "—"} hint="Median (likes + comments) ÷ views" />
        </div>
        <div className="mt-4 grid gap-4 text-sm md:grid-cols-3">
          <div><div className="label">Upload rhythm</div>
            {own.cadence?.last_30_days ?? 0} in the last 30 days, {own.cadence?.last_90_days ?? 0} in 90 days
            {own.cadence?.median_days_between_uploads != null && <div className="text-mute">Typically every {own.cadence.median_days_between_uploads} days</div>}</div>
          <div><div className="label">Formats</div>
            {Object.keys(own.formats || {}).length ? Object.entries(own.formats).map(([k, v]: any) => (
              <div key={k}>{k === "short" ? "Short (≤3 min)" : "Long"}: {v.count} videos, median {fmtNum(v.median_views)} views</div>)) : "—"}</div>
          <div><div className="label">Best days to post</div>
            {own.weekdays?.length ? own.weekdays.slice(0, 3).map((d: any) => <div key={d.day}>{d.day}: {fmtNum(d.median_views_per_day)} views/day (median, {d.videos} videos)</div>)
              : <span className="text-mute">Needs at least 8 videos with views.</span>}</div>
        </div>
      </Card>

      <Card title="2. Top performers" actions={<span className="text-xs text-mute">Ranked by views per day since upload, so new and old videos compare fairly</span>}>
        {!own.top?.length ? <Empty>No videos to rank yet.</Empty> : <VideoTable rows={own.top} />}
        {own.weakest?.length > 0 && (<><div className="label mt-4">Weakest so far</div><VideoTable rows={own.weakest} /></>)}
        {own.title_patterns?.length > 0 && (
          <div className="mt-4"><div className="label">Title patterns on your channel</div>
            <table className="tbl"><thead><tr><th>Pattern</th><th>Videos with / without</th><th>Median views/day with</th><th>without</th></tr></thead>
              <tbody>{own.title_patterns.map((p: any) => <tr key={p.pattern}><td>{p.pattern}</td><td>{p.with} / {p.without}</td><td>{fmtNum(p.median_views_per_day_with)}</td><td>{fmtNum(p.median_views_per_day_without)}</td></tr>)}</tbody></table>
          </div>)}
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title={<span className="flex items-center gap-2"><Search className="h-4 w-4" />3. Keywords people search</span>}>
          {!r.keywords?.length ? <Empty>No keyword data. See “Data sources” below for the reason.</Empty> : (
            <table className="tbl"><thead><tr><th>Keyword</th><th>Signal</th><th>On your channel</th></tr></thead>
              <tbody>{r.keywords.slice(0, 25).map((k: any) => (
                <tr key={k.keyword}><td className="font-medium">{k.keyword}</td><td className="text-xs text-mute">{k.source}</td>
                  <td>{k.covered_by_you ? <Badge color="gray">covered</Badge> : <Badge color="green">gap</Badge>}</td></tr>))}</tbody></table>)}
        </Card>
        <Card title={<span className="flex items-center gap-2"><TrendingUp className="h-4 w-4" />Ranking in your niche (last 30 days)</span>}>
          {!r.niche?.videos?.length ? <Empty>No niche videos. See “Data sources” below.</Empty> : <VideoTable rows={r.niche.videos.slice(0, 10)} showChannel />}
          {r.trends?.length > 0 && (<div className="mt-4"><div className="label">Google Trends today (related to your niche)</div>
            {r.trends.map((t: any) => <div key={t.query} className="text-sm">{t.query} <span className="text-xs text-mute">{t.approx_traffic ? `· ${t.approx_traffic} searches` : ""}</span></div>)}</div>)}
        </Card>
      </div>

      {r.gaps?.length > 0 && (
        <Card title="4. Gaps: searched topics you have not covered">
          <div className="flex flex-wrap gap-2">{r.gaps.slice(0, 30).map((g: any) => (
            <span key={g.term} title={g.signal} className="rounded-full border border-line px-3 py-1 text-sm">{g.term}</span>))}</div>
        </Card>)}

      <Ideas ins={ins} linked={linked} />

      <Card title="Data sources for this analysis">
        <ul className="space-y-1 text-sm">{Object.entries(r.sources || {}).map(([k, s]: any) => (
          <li key={k} className="flex items-start gap-2">{s.ok ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-500" /> : <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-500" />}
            <span><span className="font-medium">{s.label}</span>{s.detail ? <span className="text-mute"> · {s.detail}</span> : null}{!s.ok && <span className="text-red-500"> · not available, nothing was filled in</span>}</span></li>))}</ul>
      </Card>
    </div>
  );
}

function VideoTable({ rows, showChannel = false }: { rows: any[]; showChannel?: boolean }) {
  return (
    <div className="overflow-x-auto"><table className="tbl">
      <thead><tr><th>Title</th>{showChannel && <th>Channel</th>}<th>Views</th><th>Views/day</th><th>Likes</th><th>Comments</th></tr></thead>
      <tbody>{rows.map((v) => (
        <tr key={v.id}><td className="max-w-md">{v.url ? <a className="hover:underline" href={v.url} target="_blank" rel="noreferrer">{v.title || "(no title)"}</a> : v.title}
          {v.format && <span className="ml-2"><Badge color="gray">{v.format}</Badge></span>}</td>
          {showChannel && <td className="text-xs">{v.channel}</td>}
          <td>{fmtNum(v.views)}</td><td>{fmtNum(v.views_per_day != null ? Math.round(v.views_per_day) : null)}</td><td>{fmtNum(v.likes)}</td><td>{fmtNum(v.comments)}</td></tr>))}</tbody>
    </table></div>
  );
}

function Ideas({ ins, linked }: { ins: any; linked: any }) {
  const ideas: any[] = ins.report?.ideas || [];
  const channels = useApi<any[]>("/channels");
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [cid, setCid] = useState<string>(linked?.id || ins.channel_id || "");
  const [done, setDone] = useState<{ added: number; skipped: number } | null>(null);
  const { busy, run } = useAction();
  useEffect(() => { if (!cid && channels.data?.length) setCid(channels.data[0].id); }, [channels.data, cid]);
  const all = useMemo(() => picked.size === ideas.length && ideas.length > 0, [picked, ideas]);
  const toggle = (i: number) => setPicked((p) => { const n = new Set(p); n.has(i) ? n.delete(i) : n.add(i); return n; });

  return (
    <Card title={<span className="flex items-center gap-2"><Lightbulb className="h-4 w-4" />5. Title ideas to rank your channel</span>}
      actions={ideas.length > 0 && <button className="btn btn-ghost" onClick={() => setPicked(all ? new Set() : new Set(ideas.map((_, i) => i)))}>{all ? "Clear" : "Select all"}</button>}>
      {ins.report?.ideas_error && <ErrorBox error={ins.report.ideas_error} />}
      {!ideas.length ? <Empty>No title ideas yet.</Empty> : (
        <>
          <p className="mb-3 text-xs text-mute">Written by your AI writer from the real data above. “Signals” show which search suggestion or ranking video each title is based on. No title is guaranteed to rank; titles with more signals have more proven demand.</p>
          <ul className="space-y-2">{ideas.map((it, i) => (
            <li key={i} className={`flex cursor-pointer gap-3 rounded-lg border p-3 ${picked.has(i) ? "border-brand bg-brand/5" : "border-line"}`} onClick={() => toggle(i)}>
              <input type="checkbox" readOnly checked={picked.has(i)} className="mt-1" />
              <div className="flex-1">
                <div className="font-medium">{it.title} {it.format && <Badge color="gray">{it.format}</Badge>}</div>
                <div className="text-xs text-mute">Target search: {it.keyword || "—"}{it.why ? ` · ${it.why}` : ""}</div>
                {it.evidence?.length ? <div className="mt-1 flex flex-wrap gap-1">{it.evidence.map((e: string) => <Badge key={e} color="green">{e}</Badge>)}</div>
                  : <div className="mt-1"><Badge color="amber">No direct search signal found</Badge></div>}
              </div>
            </li>))}</ul>
          <div className="mt-4 flex flex-wrap items-end gap-3">
            <Field label="Create videos on channel">
              <select className="input" value={cid} onChange={(e) => setCid(e.target.value)}>
                {(channels.data || []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </select>
            </Field>
            <button className="btn btn-primary" disabled={!picked.size || !cid || busy === "use"} onClick={async () => {
              const titles = [...picked].map((i) => ideas[i]);
              let res: any = null;
              if (await run("use", async () => { res = await api.post(`/insights/${ins.id}/use-titles`, { channel_id: cid, titles }); })) { setDone(res); setPicked(new Set()); }
            }}>{busy === "use" ? <Spinner /> : <CheckCircle2 className="h-4 w-4" />}Add {picked.size || ""} selected to my video list</button>
            {!channels.data?.length && <span className="text-sm text-mute">Create a channel in Channel Management first.</span>}
          </div>
          {done && (
            <div className="mt-3 rounded-lg border border-emerald-500/40 bg-emerald-500/10 p-3 text-sm">
              Added {done.added} title(s){done.skipped ? `, ${done.skipped} already in the list` : ""}. Next: open the
              <Link className="mx-1 inline-flex items-center gap-1 text-brand underline" href={`/generator?channel=${cid}`}>AI Content Generator <ExternalLink className="h-3 w-3" /></Link>
              and press “Write script” on a title to make the video.
            </div>)}
        </>
      )}
    </Card>
  );
}
