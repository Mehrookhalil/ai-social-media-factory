"use client";
import Link from "next/link";
import { AlertTriangle, CheckCircle2, Clock, Cpu, Eye, Film, HardDrive, Heart, MessageCircle, Share2, Tv, Users, Wallet, XCircle } from "lucide-react";
import { api, fmtBytes, fmtNum } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { AreaSeries } from "@/components/charts";
import { Card, Empty, ErrorBox, PageHeader, Spinner, Stat, useAction } from "@/components/ui";

export default function Dashboard() {
  const { data: d, error, reload } = useApi("/dashboard");
  const { data: an } = useApi("/analytics");
  const { busy, run } = useAction();
  if (error) return <ErrorBox error={error} />;
  if (!d) return <Spinner />;
  const m = d.metrics;
  return (
    <>
      <PageHeader title="Dashboard" subtitle="Live status of your factory. Metrics appear only after platforms report them."
        actions={<button className="btn-primary" disabled={busy === "run" || d.organization.automation_paused}
          onClick={() => run("run", async () => { const r = await api.post("/automation/run-now", {}); await reload(); return r; }, "Today's remaining quota was queued")}>
          {busy === "run" && <Spinner />}<Film className="h-4 w-4" />Produce today&apos;s quota now</button>} />
      {!d.worker.online && (
        <div className="mb-4 flex items-start gap-3 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
          <AlertTriangle className="mt-0.5 h-4 w-4 text-amber-500" />
          <div><b>Worker is not running.</b> Videos are produced and published only while the worker process runs on this computer
            (<code>python -m app.workers.run</code> or <code>docker compose up</code>). Last seen: {d.worker.last_seen ? new Date(d.worker.last_seen).toLocaleString() : "never"}.</div>
        </div>
      )}
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Stat label="Channels" value={d.channels} hint={`${d.active_channels} active · target ${d.daily_target}/day (limit ${d.daily_limit})`} icon={<Tv className="h-5 w-5" />} />
        <Stat label="Connected accounts" value={d.connected_accounts} icon={<Share2 className="h-5 w-5" />} />
        <Stat label="Generated today" value={d.videos_generated_today} hint={`${d.production_queue} in production queue`} icon={<Film className="h-5 w-5" />} />
        <Stat label="Published today" value={d.videos_published_today} icon={<CheckCircle2 className="h-5 w-5" />} />
        <Stat label="Waiting in queue" value={d.queue_waiting} hint={<Link className="underline" href="/queue">open queue</Link>} icon={<Clock className="h-5 w-5" />} />
        <Stat label="Failed jobs" value={d.failed_jobs} hint={`${d.held_videos} videos held for review`} icon={<XCircle className="h-5 w-5" />} />
        <Stat label="AI calls (month)" value={fmtNum(d.ai_calls_month)} icon={<Cpu className="h-5 w-5" />} />
        <Stat label="Storage used" value={fmtBytes(d.storage_bytes)} hint={`Paid spend this month: $${d.paid_spend_month_usd.toFixed(2)}`} icon={<HardDrive className="h-5 w-5" />} />
      </div>
      <div className="mt-4 grid grid-cols-2 gap-4 md:grid-cols-5">
        <Stat label="Total views" value={fmtNum(m.views)} hint={m.posts_with_data ? `${m.posts_with_data} posts reporting` : "no data yet"} icon={<Eye className="h-5 w-5" />} />
        <Stat label="Likes" value={fmtNum(m.likes)} icon={<Heart className="h-5 w-5" />} />
        <Stat label="Comments" value={fmtNum(m.comments)} icon={<MessageCircle className="h-5 w-5" />} />
        <Stat label="Subscribers / followers" value={fmtNum(m.followers)} hint={m.accounts_with_data ? `${m.accounts_with_data} accounts` : "no data yet"} icon={<Users className="h-5 w-5" />} />
        <Stat label="Operating cost" value={`$${d.paid_spend_month_usd.toFixed(2)}`} hint="Local tools cost $0" icon={<Wallet className="h-5 w-5" />} />
      </div>
      <Card title="Daily views (last 30 days)" className="mt-4">
        {an?.has_data ? <AreaSeries data={an.series} x="date" y="views" /> :
          <Empty>No analytics yet. After videos are published, the worker collects real metrics from each platform every few hours.</Empty>}
      </Card>
    </>
  );
}
