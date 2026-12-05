"use client";
import { useEffect, useState } from "react";
import { Ban, CheckCircle2, Download, RotateCcw, Trash2 } from "lucide-react";
import { api, fileUrl, fmtBytes, fmtDate } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Badge, Card, Empty, ErrorBox, Field, PageHeader, Spinner, useAction, VoiceBadge } from "@/components/ui";
import { useTz } from "@/components/me";

const FILTERS = [["", "All"], ["queued,rendering", "In production"], ["held", "Held"], ["ready,scheduled", "Ready / scheduled"], ["published", "Published"], ["failed", "Failed"]];

export default function StudioPage() {
  const [filter, setFilter] = useState("");
  const [channel, setChannel] = useState("");
  const channels = useApi<any[]>("/channels").data || [];
  const qs = new URLSearchParams({ ...(filter && { status: filter }), ...(channel && { channel_id: channel }) }).toString();
  const list = useApi<any[]>(`/videos${qs ? "?" + qs : ""}`);
  const [sel, setSel] = useState<string | null>(null);
  const tz = useTz();
  // live refresh while anything renders
  useEffect(() => {
    if (!list.data?.some((v) => ["queued", "rendering"].includes(v.status))) return;
    const t = setInterval(list.reload, 5000);
    return () => clearInterval(t);
  }, [list.data, list.reload]);
  useEffect(() => {
    if (typeof window !== "undefined") { const v = new URLSearchParams(window.location.search).get("video"); if (v) setSel(v); }
  }, []);

  return (
    <>
      <PageHeader title="Video Production Studio" subtitle="Every rendered video, its quality report, metadata per platform and its publishing jobs."
        actions={<>
          <select className="input w-48" value={channel} onChange={(e) => setChannel(e.target.value)}><option value="">All channels</option>{channels.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
        </>} />
      <div className="mb-4 flex flex-wrap gap-2">{FILTERS.map(([k, l]) => <button key={k} className={`btn ${filter === k ? "btn-primary" : "btn-ghost"}`} onClick={() => setFilter(k)}>{l}</button>)}</div>
      <ErrorBox error={list.error} />
      <div className="grid gap-6 xl:grid-cols-[380px_1fr]">
        <Card className="max-h-[75vh] overflow-y-auto p-2">
          {list.loading && !list.data ? <Spinner /> : !list.data?.length ? <Empty>No videos here yet. Produce one from the AI Content Generator or the dashboard.</Empty> : (
            <ul className="space-y-1">
              {list.data.map((v) => {
                const th = v.thumbnails.find((t: any) => t.kind === (v.aspect_ratio === "16:9" ? "youtube" : "vertical")) || v.thumbnails[0];
                return (
                  <li key={v.id}>
                    <button onClick={() => setSel(v.id)} className={`flex w-full gap-3 rounded-lg p-2 text-left hover:bg-panel2 ${sel === v.id ? "bg-panel2" : ""}`}>
                      <div className="h-16 w-12 shrink-0 overflow-hidden rounded bg-panel2">{th && <img src={fileUrl(th.file_path)} alt="" className="h-full w-full object-cover" />}</div>
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-sm font-medium">{v.title || "(rendering…)"}</div>
                        <div className="truncate text-xs text-mute">{v.channel_name} · {v.aspect_ratio} · {v.duration_sec ? `${Math.round(v.duration_sec)}s` : "—"}</div>
                        <div className="mt-1 flex flex-wrap items-center gap-2"><Badge>{v.status}</Badge><VoiceBadge voice={v.voice} /><span className="text-xs text-mute">{fmtDate(v.created_at, tz)}</span></div>
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </Card>
        {sel ? <VideoDetail id={sel} onChange={list.reload} onDeleted={() => { setSel(null); list.reload(); }} /> : <Card><Empty>Select a video to see its details.</Empty></Card>}
      </div>
    </>
  );
}

function VideoDetail({ id, onChange, onDeleted }: { id: string; onChange: () => void; onDeleted: () => void }) {
  const { data: v, error, loading, reload } = useApi<any>(`/videos/${id}`);
  const { busy, run } = useAction();
  const tz = useTz();
  const [cap, setCap] = useState<any | null>(null);
  const act = async (key: string, fn: () => Promise<unknown>, msg: string) => { if (await run(key, fn, msg)) { reload(); onChange(); } };
  useEffect(() => {
    if (!v || !["queued", "rendering"].includes(v.status)) return;
    const t = setInterval(reload, 5000);
    return () => clearInterval(t);
  }, [v, reload]);
  if (loading && !v) return <Card><Spinner /></Card>;
  if (error) return <ErrorBox error={error} />;
  if (!v) return null;
  const qc = v.qc || {};
  return (
    <div className="space-y-4">
      <Card title={v.title || "Video"} actions={<>
        {["held", "ready"].includes(v.status) && v.file_path && qc.passed && <button className="btn btn-primary" onClick={() => act("ap", () => api.post(`/videos/${id}/approve`), "Approved and scheduled")}><CheckCircle2 className="h-4 w-4" />Approve & schedule</button>}
        {["held", "failed"].includes(v.status) && <button className="btn btn-ghost" onClick={() => act("re", () => api.post(`/videos/${id}/retry`), "Re-queued")}><RotateCcw className="h-4 w-4" />Re-render</button>}
        {!["published", "cancelled"].includes(v.status) && <button className="btn btn-ghost" onClick={() => confirm("Cancel this video and its pending jobs?") && act("ca", () => api.post(`/videos/${id}/cancel`), "Cancelled")}><Ban className="h-4 w-4" />Cancel</button>}
        <button className="btn btn-danger" onClick={async () => confirm("Delete this video and its files?") && (await run("de", () => api.del(`/videos/${id}`), "Deleted")) && onDeleted()}><Trash2 className="h-4 w-4" /></button>
      </>}>
        <div className="grid gap-4 lg:grid-cols-[auto_1fr]">
          <div className="flex justify-center">
            {v.file_path ? <video key={v.file_path} src={fileUrl(v.file_path)} controls className={`rounded-lg bg-black ${v.aspect_ratio === "16:9" ? "w-[480px]" : "h-[480px]"}`} /> :
              <div className="flex h-64 w-40 flex-col items-center justify-center gap-2 rounded-lg bg-panel2 text-sm text-mute">{["queued", "rendering"].includes(v.status) ? <><Spinner />{v.status}…</> : "No file"}</div>}
          </div>
          <div className="space-y-2 text-sm">
            <div className="flex flex-wrap gap-2"><Badge>{v.status}</Badge><Badge color="purple">{v.production_mode}</Badge><Badge color="gray">{v.aspect_ratio}</Badge><VoiceBadge voice={v.voice} /></div>
            {v.voice?.voice_id && <div className="text-xs text-mute">Voice: {v.voice.voice_id}{v.voice.fallback_reason && <span className="text-amber-500"> · {v.voice.fallback_reason}</span>}</div>}
            <div className="text-mute">{v.channel_name} · created {fmtDate(v.created_at, tz)}</div>
            {v.width && <div>{v.width}×{v.height} · {Number(v.duration_sec).toFixed(1)}s · {fmtBytes(v.file_size)} · rendered in {Math.round(v.render_seconds || 0)}s</div>}
            {v.error && <ErrorBox error={v.error} />}
            {v.hold_reasons?.length > 0 && <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-3"><div className="mb-1 font-medium">Held because:</div><ul className="list-disc pl-5">{v.hold_reasons.map((r: string, i: number) => <li key={i}>{r}</li>)}</ul></div>}
            {qc.duration !== undefined && <div>
              <div className="mb-1 font-medium">Quality checks {qc.passed ? <Badge color="green">passed</Badge> : <Badge color="red">failed</Badge>}</div>
              <div className="text-xs text-mute">Loudness {qc.loudness_lufs ?? "—"} LUFS · black frames {qc.black_seconds}s</div>
              {qc.errors?.length > 0 && <ul className="list-disc pl-5 text-xs text-red-500">{qc.errors.map((x: string, i: number) => <li key={i}>{x}</li>)}</ul>}
              {qc.warnings?.length > 0 && <ul className="list-disc pl-5 text-xs text-amber-500">{qc.warnings.map((x: string, i: number) => <li key={i}>{x}</li>)}</ul>}
              {qc.platforms && <div className="mt-2 text-xs">Eligible: {Object.entries(qc.platforms).map(([p, e]: [string, any]) => <span key={p} className="mr-3">{e.ok ? "✓" : "✗"} {p}{!e.ok && e.reasons?.length ? ` (${e.reasons.join("; ")})` : ""}</span>)}</div>}
            </div>}
            {v.attributions?.length > 0 && <div className="text-xs text-mute">Credits: {v.attributions.map((a: any, i: number) => <a key={i} href={a.page_url || undefined} target="_blank" rel="noreferrer" className="mr-2 underline">{a.author ? `${a.author} (${a.provider})` : a.provider}</a>)}</div>}
            {v.file_path && <div className="flex flex-wrap gap-2 pt-2">
              {["youtube", "tiktok", "facebook", "instagram"].map((p) => <a key={p} className="btn btn-ghost" href={`/api/videos/${id}/export?platform=${p}`}><Download className="h-4 w-4" />{p} package</a>)}
            </div>}
          </div>
        </div>
      </Card>

      {v.thumbnails?.length > 0 && <Card title="Thumbnails" actions={<a className="btn btn-ghost" href={`/thumbnails?video=${id}`}>Edit thumbnails</a>}>
        <div className="flex flex-wrap items-end gap-4">{v.thumbnails.map((t: any) => <div key={t.id} className="text-center text-xs text-mute"><img src={fileUrl(t.file_path)} alt="" className="mb-1 max-h-40 rounded" />{t.kind} · {t.template}</div>)}</div>
      </Card>}

      {v.captions?.length > 0 && <Card title="Platform metadata">
        <div className="grid gap-3 md:grid-cols-2">
          {v.captions.map((c: any) => (
            <div key={c.id} className="rounded-lg border border-line p-3 text-sm">
              <div className="mb-1 flex items-center justify-between"><span className="font-medium capitalize">{c.platform}</span><button className="text-xs text-brand" onClick={() => setCap({ ...c, _h: c.hashtags.join(" "), _t: c.tags.join(", ") })}>Edit</button></div>
              <div className="font-medium">{c.title}</div>
              <p className="mt-1 line-clamp-4 whitespace-pre-line text-xs text-mute">{c.description}</p>
              <div className="mt-1 text-xs text-brand">{c.hashtags.join(" ")}</div>
            </div>
          ))}
        </div>
        {cap && <div className="mt-4 space-y-3 rounded-lg border border-brand/50 p-3">
          <div className="font-medium capitalize">Edit {cap.platform}</div>
          <Field label="Title"><input className="input" value={cap.title} onChange={(e) => setCap({ ...cap, title: e.target.value })} /></Field>
          <Field label="Description / caption"><textarea className="input" rows={6} value={cap.description} onChange={(e) => setCap({ ...cap, description: e.target.value })} /></Field>
          <Field label="Hashtags (space separated)"><input className="input" value={cap._h} onChange={(e) => setCap({ ...cap, _h: e.target.value })} /></Field>
          <Field label="Tags / keywords (comma separated)"><input className="input" value={cap._t} onChange={(e) => setCap({ ...cap, _t: e.target.value })} /></Field>
          <div className="flex justify-end gap-2"><button className="btn btn-ghost" onClick={() => setCap(null)}>Cancel</button>
            <button className="btn btn-primary" onClick={async () => {
              const body = { title: cap.title, description: cap.description, hashtags: cap._h.split(/\s+/).filter(Boolean), tags: cap._t.split(",").map((x: string) => x.trim()).filter(Boolean), category: cap.category };
              if (await run("cap", () => api.put(`/videos/${id}/captions/${cap.platform}`, body), "Metadata saved")) { setCap(null); reload(); }
            }}>Save</button></div>
        </div>}
      </Card>}

      {v.jobs?.length > 0 && <Card title="Publishing" actions={<a className="btn btn-ghost" href="/queue">Open queue</a>}>
        <table className="tbl"><thead><tr><th>Platform</th><th>Scheduled</th><th>Status</th><th>Result</th></tr></thead><tbody>
          {v.jobs.map((j: any) => <tr key={j.id}><td className="capitalize">{j.platform}</td><td>{fmtDate(j.scheduled_at, tz)}</td><td><Badge>{j.status}</Badge></td>
            <td className="text-xs">{j.external_url ? <a className="text-brand underline" href={j.external_url} target="_blank" rel="noreferrer">{j.external_url}</a> : j.last_error || "—"}</td></tr>)}
        </tbody></table>
      </Card>}

      {v.script && <Card title="Script">
        <ol className="list-decimal space-y-1 pl-5 text-sm">{v.script.scenes.map((s: any, i: number) => <li key={i}>{s.narration} {s.on_screen_text && <span className="text-xs text-mute">[{s.on_screen_text}]</span>}</li>)}</ol>
      </Card>}
    </div>
  );
}
