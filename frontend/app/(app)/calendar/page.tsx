"use client";
import { useMemo, useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useApi } from "@/lib/hooks";
import { Badge, Card, ErrorBox, PageHeader, Spinner } from "@/components/ui";
import { useTz } from "@/components/me";
import { dayKey, fromLocalInput, tzParts } from "@/lib/tz";

const PLAT_COLOR: Record<string, string> = { youtube: "bg-red-500", tiktok: "bg-slate-900 dark:bg-slate-200", facebook: "bg-blue-600", instagram: "bg-pink-500" };

export default function CalendarPage() {
  const tz = useTz();
  const today = tzParts(new Date(), tz);
  const [ym, setYm] = useState({ y: Number(today.y), m: Number(today.m) });
  const [view, setView] = useState<"month" | "week">("month");
  const [weekStart, setWeekStart] = useState(() => {
    const d = new Date(`${today.y}-${today.m}-${today.d}T00:00:00Z`);
    d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7));
    return d;
  });
  const [platform, setPlatform] = useState("");

  const days: Date[] = useMemo(() => {
    if (view === "week") return Array.from({ length: 7 }, (_, i) => new Date(weekStart.getTime() + i * 86400e3));
    const first = new Date(Date.UTC(ym.y, ym.m - 1, 1));
    const start = new Date(first.getTime() - ((first.getUTCDay() + 6) % 7) * 86400e3);
    return Array.from({ length: 42 }, (_, i) => new Date(start.getTime() + i * 86400e3));
  }, [view, ym, weekStart]);
  const k = (d: Date) => d.toISOString().slice(0, 10);
  const start = fromLocalInput(k(days[0]) + "T00:00", tz);
  const end = fromLocalInput(k(new Date(days[days.length - 1].getTime() + 86400e3)) + "T00:00", tz);
  const { data, loading, error } = useApi<any[]>(`/publishing/jobs?start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}&limit=1000${platform ? `&platform=${platform}` : ""}`);
  const byDay = useMemo(() => {
    const m: Record<string, any[]> = {};
    for (const j of data || []) if (j.status !== "cancelled") (m[dayKey(j.scheduled_at, tz)] ||= []).push(j);
    for (const v of Object.values(m)) v.sort((a, b) => a.scheduled_at.localeCompare(b.scheduled_at));
    return m;
  }, [data, tz]);
  const todayKey = `${today.y}-${today.m}-${today.d}`;
  const time = (iso: string) => { const p = tzParts(new Date(iso), tz); return `${p.h}:${p.min}`; };
  const move = (n: number) => view === "month"
    ? setYm(({ y, m }) => ({ y: m + n > 12 ? y + 1 : m + n < 1 ? y - 1 : y, m: ((m + n + 11) % 12) + 1 }))
    : setWeekStart((w) => new Date(w.getTime() + n * 7 * 86400e3));
  const label = view === "month" ? new Date(Date.UTC(ym.y, ym.m - 1, 1)).toLocaleString(undefined, { month: "long", year: "numeric", timeZone: "UTC" })
    : `${days[0].toLocaleDateString(undefined, { timeZone: "UTC", dateStyle: "medium" })} – ${days[6].toLocaleDateString(undefined, { timeZone: "UTC", dateStyle: "medium" })}`;

  return (
    <>
      <PageHeader title="Publishing Calendar" subtitle={`All times in ${tz}. Click a post to open its video.`}
        actions={<>
          <select className="input w-40" value={platform} onChange={(e) => setPlatform(e.target.value)}><option value="">All platforms</option>{["youtube", "tiktok", "facebook", "instagram"].map((p) => <option key={p}>{p}</option>)}</select>
          <button className={`btn ${view === "month" ? "btn-primary" : "btn-ghost"}`} onClick={() => setView("month")}>Month</button>
          <button className={`btn ${view === "week" ? "btn-primary" : "btn-ghost"}`} onClick={() => setView("week")}>Week</button>
        </>} />
      <ErrorBox error={error} />
      <Card title={<span className="flex items-center gap-2"><button className="btn btn-ghost" onClick={() => move(-1)}><ChevronLeft className="h-4 w-4" /></button>{label}<button className="btn btn-ghost" onClick={() => move(1)}><ChevronRight className="h-4 w-4" /></button>{loading && <Spinner />}</span>}>
        <div className="grid grid-cols-7 gap-px overflow-hidden rounded-lg border border-line bg-line text-xs">
          {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d) => <div key={d} className="bg-panel2 p-2 font-medium">{d}</div>)}
          {days.map((d) => {
            const key = k(d);
            const items = byDay[key] || [];
            const other = view === "month" && d.getUTCMonth() + 1 !== ym.m;
            return (
              <div key={key} className={`bg-panel p-1.5 ${view === "week" ? "min-h-[420px]" : "min-h-[110px]"} ${other ? "opacity-40" : ""}`}>
                <div className={`mb-1 font-semibold ${key === todayKey ? "text-brand" : ""}`}>{d.getUTCDate()}</div>
                <div className="space-y-1">
                  {items.slice(0, view === "week" ? 50 : 4).map((j) => (
                    <a key={j.id} href={`/studio?video=${j.video_id}`} className="flex items-center gap-1 truncate rounded px-1 py-0.5 hover:bg-panel2" title={`${j.platform} · ${j.status} · ${j.video_title}`}>
                      <span className={`h-2 w-2 shrink-0 rounded-full ${PLAT_COLOR[j.platform]}`} />
                      <span className="text-mute">{time(j.scheduled_at)}</span>
                      <span className={`truncate ${j.status === "published" ? "text-emerald-500" : j.status === "failed" ? "text-red-500" : ""}`}>{j.video_title || j.channel_name}</span>
                    </a>
                  ))}
                  {view === "month" && items.length > 4 && <div className="text-mute">+{items.length - 4} more</div>}
                </div>
              </div>
            );
          })}
        </div>
        <div className="mt-3 flex flex-wrap gap-3 text-xs text-mute">{Object.entries(PLAT_COLOR).map(([p, c]) => <span key={p} className="flex items-center gap-1"><span className={`h-2 w-2 rounded-full ${c}`} />{p}</span>)}
          <span>· <Badge>published</Badge> <Badge>failed</Badge> shown in color</span></div>
      </Card>
    </>
  );
}
