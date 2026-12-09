"use client";
import { ReactNode, useEffect, useState } from "react";
import { Ban, CalendarClock, CheckCircle2, Download, PenLine, RotateCcw, Send, Trash2 } from "lucide-react";
import { BrandIcon, BrandTile, type Brand } from "@/components/auth";
import { api, fileUrl, fmtBytes, fmtDate } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Badge, Card, Empty, ErrorBox, Field, PageHeader, Spinner, useAction, VoiceBadge } from "@/components/ui";
import { useTz } from "@/components/me";
import { explainError, MiniProgress, RenderProgress } from "@/components/render-progress";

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
    const t = setInterval(list.reload, 3000);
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
      <div className="grid gap-6 xl:grid-cols-[340px_1fr]">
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
                        <div className="truncate text-sm font-medium">{v.title || (v.status === "failed" ? "(untitled, failed before the script was written)" : "(new video…)")}</div>
                        <div className="truncate text-xs text-mute">{v.channel_name} · {v.aspect_ratio} · {v.duration_sec ? `${Math.round(v.duration_sec)}s` : "—"}</div>
                        <div className="mt-1 flex flex-wrap items-center gap-2"><Badge>{v.status}</Badge><VoiceBadge voice={v.voice} /><span className="text-xs text-mute">{fmtDate(v.created_at, tz)}</span></div>
                        {["queued", "rendering"].includes(v.status) && <MiniProgress v={v} />}
                        {v.status === "failed" && v.error && <div className="mt-1 line-clamp-2 text-xs text-red-500" title={v.error}>{explainError(v.error) || v.error.split("\n")[0]}</div>}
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
    const t = setInterval(reload, 3000);
    return () => clearInterval(t);
  }, [v, reload]);
  if (loading && !v) return <Card><Spinner /></Card>;
  if (error) return <ErrorBox error={error} />;
  if (!v) return null;
  const qc = v.qc || {};
  const canPublish = !!v.file_path && ["held", "ready", "scheduled", "published"].includes(v.status);
  const vertical = v.width ? v.height > v.width : v.aspect_ratio !== "16:9";
  return (
    <div className="space-y-4">
      <Card>
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 className="text-lg font-semibold leading-snug">{v.title || "Video"}</h2>
            <div className="mt-1 text-sm text-mute">{v.channel_name} · created {fmtDate(v.created_at, tz)}</div>
          </div>
          <div className="flex flex-wrap gap-2">
            {["held", "ready"].includes(v.status) && v.file_path && (qc.passed || onlyFormatIssue(qc)) &&
              <button className="btn btn-primary" onClick={() => act("ap", async () => { const r: any = await api.post(`/videos/${id}/approve`); if (r?.note) alert(r.note); return r; }, "Approved")}><CheckCircle2 className="h-4 w-4" />Approve & schedule</button>}
            {["held", "failed", "ready"].includes(v.status) && <button className="btn btn-ghost" onClick={() => act("re", () => api.post(`/videos/${id}/retry`), "Re-queued")}><RotateCcw className="h-4 w-4" />Re-render</button>}
            {!["published", "cancelled"].includes(v.status) && <button className="btn btn-ghost" onClick={() => confirm("Cancel this video and its pending jobs?") && act("ca", () => api.post(`/videos/${id}/cancel`), "Cancelled")}><Ban className="h-4 w-4" />Cancel</button>}
            <button className="btn btn-danger" title="Delete" onClick={async () => confirm("Delete this video and its files?") && (await run("de", () => api.del(`/videos/${id}`), "Deleted")) && onDeleted()}><Trash2 className="h-4 w-4" /></button>
          </div>
        </div>

        <div className="flex justify-center rounded-xl bg-black/90 p-2">
          {v.file_path ? <video key={v.file_path} src={fileUrl(v.file_path)} controls className={`rounded-lg ${vertical ? "h-[560px] max-w-full" : "aspect-video w-full max-w-4xl"}`} /> :
            <div className="flex min-h-64 w-full flex-col items-center justify-center gap-2 text-sm text-white/70">{["queued", "rendering"].includes(v.status) ? <RenderProgress v={v} /> : v.status === "failed" ? "This video failed before it was finished. See why below." : "No file yet"}</div>}
        </div>

        {v.hold_reasons?.length > 0 && <div className="mt-4 rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 text-sm">
          <div className="mb-1 font-semibold">Why it is held</div>
          <ul className="list-disc space-y-1 pl-5">{v.hold_reasons.map((r: string, i: number) => <li key={i}>{explainHold(r)}</li>)}</ul>
        </div>}
        {v.error && <div className="mt-4 space-y-2">
          {explainError(v.error) && <div className="rounded-xl border border-red-500/40 bg-red-500/10 p-4 text-sm"><div className="mb-1 font-semibold">Why it failed</div>{explainError(v.error)}</div>}
          <details open={!explainError(v.error)}><summary className="cursor-pointer text-xs text-mute">Technical error</summary><div className="mt-2"><ErrorBox error={v.error} /></div></details>
        </div>}
        {v.production_mode && !["doodle", "fitness3d"].includes(v.production_mode) && <SketchBanner v={v} onDone={onChange} />}

        <div className="mt-4 grid gap-3 md:grid-cols-3">
          <Info label="Status">
            <div className="flex flex-wrap gap-2"><Badge>{v.status}</Badge><Badge color="purple">{STYLE_NAME[v.production_mode] || v.production_mode}</Badge><Badge color="gray">{v.aspect_ratio}</Badge></div>
            <div className="mt-2"><VoiceBadge voice={v.voice} /></div>
            {v.voice?.voice_id && <div className="mt-1 text-xs text-mute">{v.voice.voice_id.replace("kokoro:", "Kokoro · ")}{v.voice.fallback_reason && <span className="text-amber-500"> · {v.voice.fallback_reason}</span>}</div>}
          </Info>
          <Info label="File">
            {v.width ? <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
              <dt className="text-mute">Size</dt><dd>{v.width}×{v.height}</dd>
              <dt className="text-mute">Length</dt><dd>{fmtLen(Number(v.duration_sec))}</dd>
              <dt className="text-mute">File</dt><dd>{fmtBytes(v.file_size)}</dd>
              <dt className="text-mute">Rendered in</dt><dd>{Math.round(v.render_seconds || 0)}s</dd>
            </dl> : <span className="text-mute">Not rendered yet</span>}
          </Info>
          <Info label="Quality check">
            {qc.duration === undefined ? <span className="text-mute">Not checked yet</span> : <>
              <div className="flex items-center gap-2">{qc.passed ? <Badge color="green">passed</Badge> : <Badge color="red">failed</Badge>}<span className="text-xs text-mute">{qc.loudness_lufs ?? "—"} LUFS</span></div>
              {qc.errors?.length > 0 && <ul className="mt-1 list-disc pl-5 text-xs text-red-500">{qc.errors.map((x: string, i: number) => <li key={i}>{x}</li>)}</ul>}
              {qc.warnings?.length > 0 && <ul className="mt-1 list-disc pl-5 text-xs text-amber-500">{qc.warnings.map((x: string, i: number) => <li key={i}>{x}</li>)}</ul>}
              {qc.platforms && <div className="mt-2 flex flex-wrap gap-2">{Object.entries(qc.platforms).map(([p, e]: [string, any]) =>
                <span key={p} title={!e.ok ? (e.reasons || []).join("; ") : "Eligible"} className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs ${e.ok ? "bg-emerald-500/15 text-emerald-600" : "bg-red-500/15 text-red-500 line-through"}`}><BrandIcon brand={p as Brand} className="h-3.5 w-3.5" />{p}</span>)}</div>}
            </>}
          </Info>
        </div>
        {v.attributions?.length > 0 && <div className="mt-3 text-xs text-mute">Credits: {v.attributions.map((a: any, i: number) => <a key={i} href={a.page_url || undefined} target="_blank" rel="noreferrer" className="mr-2 underline">{a.author ? `${a.author} (${a.provider})` : a.provider}</a>)}</div>}
      </Card>

      {canPublish && <PublishCard id={id} v={v} onDone={() => { reload(); onChange(); }} />}

      {v.thumbnails?.length > 0 && <Card title="Thumbnails" actions={<a className="btn btn-ghost" href={`/thumbnails?video=${id}`}>Edit thumbnails</a>}>
        <div className="flex flex-wrap items-end gap-4">{v.thumbnails.map((t: any) => <div key={t.id} className="text-center text-xs text-mute"><img src={`${fileUrl(t.file_path)}?v=${encodeURIComponent(t.file_path)}`} alt="" className="mb-1 max-h-40 rounded" />{t.kind === "youtube" ? "YouTube (main)" : t.kind} · {t.template}</div>)}</div>
        {v.meta?.thumbnail_variants?.length > 0 && <div className="mt-4 border-t border-line pt-4">
          <div className="mb-1 text-xs font-semibold uppercase tracking-wide text-mute">More YouTube thumbnails</div>
          <p className="mb-3 text-xs text-mute">Upload these in YouTube Studio under "Test &amp; Compare" to let YouTube pick the one that gets the most views, or make one the main thumbnail here.</p>
          <div className="flex flex-wrap items-end gap-4">{v.meta.thumbnail_variants.map((t: any) => <div key={t.name} className="text-center text-xs">
            <img src={`${fileUrl(t.file_path)}?v=${encodeURIComponent(t.file_path)}`} alt="" className="mb-2 max-h-40 rounded" />
            <div className="flex justify-center gap-2">
              <button className="btn btn-ghost" onClick={() => act("tv" + t.name, () => api.post(`/videos/${id}/thumbnails/use-variant`, { name: t.name }), "Main thumbnail changed")}>Use as main</button>
              <a className="btn btn-ghost" href={fileUrl(t.file_path)} download><Download className="h-4 w-4" /></a>
            </div></div>)}</div>
        </div>}
      </Card>}

      {v.meta?.title_ideas?.length > 1 && <Card title="Title ideas">
        <ul className="divide-y divide-line">{v.meta.title_ideas.map((t: string, i: number) => {
          const yt = (v.captions || []).find((c: any) => c.platform === "youtube");
          const current = yt?.title === t;
          return <li key={i} className="flex items-center gap-3 py-2 text-sm"><span className="flex-1">{t}</span>
            {current ? <Badge color="green">in use</Badge> : yt && <button className="btn btn-ghost" onClick={() => act("ti" + i, async () => {
              for (const c of (v.captions || []).filter((c: any) => ["youtube", "facebook"].includes(c.platform)))
                await api.put(`/videos/${id}/captions/${c.platform}`, { title: t, description: c.description, hashtags: c.hashtags, tags: c.tags, category: c.category });
            }, "Title updated for YouTube and Facebook")}>Use this title</button>}</li>;
        })}</ul>
      </Card>}

      {v.captions?.length > 0 && <Card title="Title, description & tags (edit before posting)">
        <div className="grid gap-3 md:grid-cols-2">
          {v.captions.map((c: any) => (
            <div key={c.id} className="rounded-lg border border-line p-3 text-sm">
              <div className="mb-1 flex items-center justify-between"><span className="font-medium capitalize">{c.platform}</span><button className="text-xs text-brand" onClick={() => setCap({ ...c, _h: c.hashtags.join(" "), _t: c.tags.join(", ") })}>Edit</button></div>
              <div className="font-medium">{c.title}</div>
              <p className="mt-1 max-h-56 overflow-y-auto whitespace-pre-line text-xs text-mute">{c.description}</p>
              {c.tags?.length > 0 && <div className="mt-2 text-xs text-mute"><span className="font-medium">Tags:</span> {c.tags.join(", ")}</div>}
              <div className="mt-1 text-xs text-brand">{c.hashtags.join(" ")}</div>
            </div>
          ))}
        </div>
        {cap && <div className="mt-4 space-y-3 rounded-lg border border-brand/50 p-3">
          <div className="font-medium capitalize">Edit {cap.platform}</div>
          <Field label="Title"><input className="input" value={cap.title} onChange={(e) => setCap({ ...cap, title: e.target.value })} /></Field>
          <Field label="Description / caption"><textarea className="input" rows={16} value={cap.description} onChange={(e) => setCap({ ...cap, description: e.target.value })} /></Field>
          <Field label="Hashtags (space separated)"><input className="input" value={cap._h} onChange={(e) => setCap({ ...cap, _h: e.target.value })} /></Field>
          <Field label="Tags / keywords (comma separated)"><input className="input" value={cap._t} onChange={(e) => setCap({ ...cap, _t: e.target.value })} /></Field>
          <div className="flex justify-end gap-2"><button className="btn btn-ghost" onClick={() => setCap(null)}>Cancel</button>
            <button className="btn btn-primary" onClick={async () => {
              const body = { title: cap.title, description: cap.description, hashtags: cap._h.split(/\s+/).filter(Boolean), tags: cap._t.split(",").map((x: string) => x.trim()).filter(Boolean), category: cap.category };
              if (await run("cap", () => api.put(`/videos/${id}/captions/${cap.platform}`, body), "Metadata saved")) { setCap(null); reload(); }
            }}>Save</button></div>
        </div>}
      </Card>}

      {v.jobs?.length > 0 && <Card title="Publishing jobs">
        <table className="tbl"><thead><tr><th>Platform</th><th>Scheduled</th><th>Status</th><th>Result</th></tr></thead><tbody>
          {v.jobs.map((j: any) => <tr key={j.id}><td><span className="inline-flex items-center gap-2 capitalize"><BrandIcon brand={j.platform} className="h-4 w-4" />{j.platform}</span></td><td>{fmtDate(j.scheduled_at, tz)}</td><td><Badge>{j.status}</Badge></td>
            <td className="text-xs">{j.external_url ? <a className="text-brand underline" href={j.external_url} target="_blank" rel="noreferrer">{j.external_url}</a> : j.last_error || "—"}</td></tr>)}
        </tbody></table>
      </Card>}

      {v.script && <Card title="Script">
        <ol className="list-decimal space-y-1 pl-5 text-sm">{v.script.scenes.map((s: any, i: number) => <li key={i}>{s.narration} {s.on_screen_text && <span className="text-xs text-mute">[{s.on_screen_text}]</span>}</li>)}</ol>
      </Card>}
    </div>
  );
}

const STYLE_NAME: Record<string, string> = { fitness3d: "3D fitness", doodle: "whiteboard", faceless: "stock footage", animated: "animated", realistic: "AI visuals" };
const PLATFORMS: Brand[] = ["youtube", "facebook", "instagram", "tiktok"];

function fmtLen(sec: number) {
  if (!sec) return "—";
  const m = Math.floor(sec / 60), s = Math.round(sec % 60);
  return m ? `${m}:${String(s).padStart(2, "0")} min` : `${s}s`;
}

function onlyFormatIssue(qc: any) {
  return (qc?.errors || []).length > 0 && qc.errors.every((e: string) => e.startsWith("Resolution"));
}

function explainHold(r: string) {
  if (r.includes("Resolution") && r.includes("does not match"))
    return "The video was made in a different size than this video was tagged with (the channel format changed after it was queued). Approve or Post now fixes the tag automatically.";
  return r;
}

function Info({ label, children }: { label: string; children: ReactNode }) {
  return <div className="rounded-xl border border-line bg-panel2/40 p-3 text-sm"><div className="mb-2 text-xs font-semibold uppercase tracking-wide text-mute">{label}</div>{children}</div>;
}

function PublishCard({ id, v, onDone }: { id: string; v: any; onDone: () => void }) {
  const targets = useApi<any[]>(`/videos/${id}/targets`);
  const { busy, run } = useAction();
  const tz = useTz();
  const accounts = targets.data || [];
  const [opts, setOpts] = useState<PostOptions>({ youtube_privacy: "", tiktok_mode: "" });
  const post = async (ids: string[], key: string) => {
    if (!confirm("Publish this video now? It uploads within about a minute.")) return;
    if (await run(key, () => api.post(`/videos/${id}/post-now`, { account_ids: ids, ...cleanOptions(opts) }), "Publishing started")) { targets.reload(); onDone(); }
  };
  const jobFor = (accId: string) => (v.jobs || []).find((j: any) => j.social_account_id === accId && j.status !== "cancelled");
  return (
    <Card title="Publish" actions={<a className="btn btn-ghost" href="/queue">Open queue</a>}>
      <ErrorBox error={targets.error} />
      {targets.loading && !targets.data ? <Spinner /> : accounts.length === 0 ?
        <Empty>No connected accounts yet. Connect YouTube, Facebook, Instagram or TikTok in <a className="text-brand underline" href="/accounts">Social Accounts</a>, then come back to post.</Empty> :
        <ul className="divide-y divide-line">
          {accounts.map((a) => {
            const job = jobFor(a.id);
            const done = job && ["processing", "published", "awaiting_user"].includes(job.status);
            return (
              <li key={a.id} className="flex flex-wrap items-center gap-3 py-3">
                <BrandTile brand={a.platform} size="sm" />
                <div className="min-w-0 flex-1">
                  <div className="font-medium">{a.name}{a.handle && <span className="ml-1 text-xs text-mute">@{a.handle}</span>}</div>
                  <div className="text-xs text-mute">
                    {a.status !== "connected" ? <span className="text-amber-500">needs reconnecting</span> : !a.eligible ? <span className="text-red-500">not eligible: {a.reasons.join("; ")}</span> : a.linked ? "linked to this channel" : "connected (not linked to this channel)"}
                    {job?.status === "awaiting_user" && <div className="text-amber-600">{job.last_error || "Open the app to finish posting."}</div>}
                    {job && <> · <Badge>{job.status}</Badge> {job.status === "scheduled" && fmtDate(job.scheduled_at, tz)}{job.external_url && <a className="ml-1 text-brand underline" href={job.external_url} target="_blank" rel="noreferrer">view</a>}</>}
                  </div>
                </div>
                <button className="btn btn-primary" disabled={!!done || a.status !== "connected" || !a.eligible || busy === a.id} onClick={() => post([a.id], a.id)}>
                  {busy === a.id ? <Spinner /> : <Send className="h-4 w-4" />}{done ? (job.status === "published" ? "Posted" : job.status === "awaiting_user" ? "Finish in TikTok" : "Posting…") : "Post now"}
                </button>
              </li>
            );
          })}
        </ul>}
      {accounts.length > 0 && <PostOptionsRow accounts={accounts} opts={opts} setOpts={setOpts} />}
      {accounts.length > 0 && <ScheduleBox id={id} accounts={accounts} opts={opts} onDone={() => { targets.reload(); onDone(); }} />}
      {v.file_path && <div className="mt-4 border-t border-line pt-4">
        <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-mute">Download for manual upload</div>
        <div className="flex flex-wrap gap-2">{PLATFORMS.map((p) => <a key={p} className="btn btn-ghost" href={`/api/videos/${id}/export?platform=${p}`}><BrandIcon brand={p} className="h-4 w-4" /><Download className="h-3.5 w-3.5" />{p}</a>)}</div>
      </div>}
    </Card>
  );
}

type PostOptions = { youtube_privacy: string; tiktok_mode: string };
const cleanOptions = (o: PostOptions) => Object.fromEntries(Object.entries(o).filter(([, v]) => v));

/** Per-post choices. Empty = the account's default from Social Accounts settings. */
function PostOptionsRow({ accounts, opts, setOpts }: { accounts: any[]; opts: PostOptions; setOpts: (o: PostOptions) => void }) {
  const has = (p: string) => accounts.some((a) => a.platform === p && a.status === "connected");
  if (!has("youtube") && !has("tiktok")) return null;
  return (
    <div className="mt-3 flex flex-wrap gap-3">
      {has("youtube") && <Field label="YouTube visibility for this post">
        <select className="input w-56" value={opts.youtube_privacy} onChange={(e) => setOpts({ ...opts, youtube_privacy: e.target.value })}>
          <option value="">Account default</option><option value="public">Public</option><option value="unlisted">Unlisted</option><option value="private">Private</option>
        </select>
      </Field>}
      {has("tiktok") && <Field label="TikTok" hint="A draft goes to your TikTok inbox; you add sounds and post it from the TikTok app.">
        <select className="input w-56" value={opts.tiktok_mode} onChange={(e) => setOpts({ ...opts, tiktok_mode: e.target.value })}>
          <option value="">Account default</option><option value="direct">Post directly</option><option value="inbox">Send as draft to TikTok app</option>
        </select>
      </Field>}
    </div>
  );
}

function localInput(d: Date) {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** One click: pick a time, the server posts it to YouTube and Facebook by itself at that time. */
function ScheduleBox({ id, accounts, opts, onDone }: { id: string; accounts: any[]; opts: PostOptions; onDone: () => void }) {
  const usable = accounts.filter((a) => a.status === "connected" && a.eligible);
  const preferred = usable.filter((a) => ["youtube", "facebook"].includes(a.platform) && true);
  const [picked, setPicked] = useState<string[]>(preferred.map((a) => a.id));
  const tomorrow = new Date(Date.now() + 24 * 3600e3); tomorrow.setHours(18, 0, 0, 0);
  const [when, setWhen] = useState(localInput(tomorrow));
  const { busy, run } = useAction();
  if (!usable.length) return null;
  const toggle = (aid: string) => setPicked((p) => p.includes(aid) ? p.filter((x) => x !== aid) : [...p, aid]);
  const schedule = async () => {
    const at = new Date(when);
    if (isNaN(at.getTime())) return alert("Pick a date and time");
    if (at.getTime() < Date.now()) return alert("That time has passed. Pick a time in the future, or use Post now.");
    if (await run("sched", () => api.post(`/videos/${id}/schedule`, { account_ids: picked, scheduled_at: at.toISOString(), ...cleanOptions(opts) }), `Scheduled for ${at.toLocaleString()}`)) onDone();
  };
  return (
    <div className="mt-4 rounded-xl border border-brand/30 bg-brand/5 p-4">
      <div className="mb-1 flex items-center gap-2 font-semibold"><CalendarClock className="h-4 w-4 text-brand" />Schedule</div>
      <p className="mb-3 text-xs text-mute">The server posts it by itself at this time. Your computer and this website can be closed.</p>
      <div className="mb-3 flex flex-wrap gap-2">{usable.map((a) => (
        <label key={a.id} className={`inline-flex cursor-pointer items-center gap-2 rounded-full border px-3 py-1 text-sm ${picked.includes(a.id) ? "border-brand bg-brand/10" : "border-line"}`}>
          <input type="checkbox" className="accent-[rgb(var(--brand))]" checked={picked.includes(a.id)} onChange={() => toggle(a.id)} />
          <BrandIcon brand={a.platform} className="h-4 w-4" />{a.name}
        </label>))}</div>
      <div className="flex flex-wrap items-center gap-2">
        <input type="datetime-local" className="input w-60" value={when} min={localInput(new Date())} onChange={(e) => setWhen(e.target.value)} />
        <button className="btn btn-primary" disabled={!picked.length || busy === "sched"} onClick={schedule}>
          {busy === "sched" ? <Spinner /> : <CalendarClock className="h-4 w-4" />}Schedule on {picked.length} {picked.length === 1 ? "account" : "accounts"}
        </button>
      </div>
    </div>
  );
}

/** Offer the Bodyscribe look when a video was made in another style. */
function SketchBanner({ v, onDone }: { v: any; onDone: () => void }) {
  const { busy, run } = useAction();
  const go = async () => {
    if (!confirm(`Switch "${v.channel_name}" to the pencil-sketch style (16:9, 3-5 minutes, Michael's voice) and make a new video now?`)) return;
    const ok = await run("sk", async () => {
      await api.put(`/channels/${v.channel_id}/preset`, { preset: "pencil_sketch" });
      return api.post(`/videos`, { channel_id: v.channel_id });
    }, "Pencil-sketch video started. Watch its progress at the top of the list.");
    if (ok) onDone();
  };
  return (
    <div className="mt-4 flex flex-wrap items-center gap-3 rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 text-sm">
      <PenLine className="h-5 w-5 text-amber-500" />
      <div className="min-w-0 flex-1"><div className="font-semibold">This video is in the {STYLE_NAME[v.production_mode] || v.production_mode} style, not your pencil sketch.</div>
        <div className="text-xs text-mute">One click switches the channel to hand-drawn pencil sketches, 16:9, 3 to 5 minutes with chapters, and the same narrator voice.</div></div>
      <button className="btn btn-primary" disabled={busy === "sk"} onClick={go}>{busy === "sk" ? <Spinner /> : <PenLine className="h-4 w-4" />}Switch to pencil sketch</button>
    </div>
  );
}
