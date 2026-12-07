"use client";
import { useEffect, useState } from "react";
import { Check, Clapperboard, Plus, Sparkles, Trash2, X } from "lucide-react";
import { api, fmtDate } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Badge, Card, Empty, ErrorBox, Field, Modal, PageHeader, Spinner, useAction } from "@/components/ui";
import { useTz } from "@/components/me";

const STYLES: [string, string][] = [
  ["doodle", "✏️ Whiteboard / pencil sketch (cartoon)"],
  ["faceless", "Faceless (stock footage)"],
  ["animated", "Animated (kinetic text, charts)"],
  ["realistic", "Realistic AI visuals"],
];

export default function GeneratorPage() {
  const channelsApi = useApi<any[]>("/channels");
  const channels = channelsApi.data || [];
  const [cid, setCid] = useState("");
  useEffect(() => {
    if (cid || !channels.length) return;
    const want = new URLSearchParams(window.location.search).get("channel");  // from Channel Research
    setCid(want && channels.some((c) => c.id === want) ? want : channels[0].id);
  }, [channels, cid]);
  const topics = useApi<any[]>(cid ? `/topics?channel_id=${cid}` : null);
  const scripts = useApi<any[]>(cid ? `/scripts?channel_id=${cid}` : null);
  const { busy, run } = useAction();
  const tz = useTz();
  const [count, setCount] = useState(5);
  const [manualTopic, setManualTopic] = useState({ title: "", angle: "" });
  const [manualScript, setManualScript] = useState<{ title: string; text: string } | null>(null);
  const [editing, setEditing] = useState<any | null>(null);

  const reloadAll = () => { topics.reload(); scripts.reload(); };
  const channel = channels.find((c) => c.id === cid);

  if (!channels.length) return (<><PageHeader title="AI Content Generator" /><Empty>Create a channel first.</Empty></>);

  return (
    <>
      <PageHeader title="AI Content Generator" subtitle="Research topics, write scripts with the local LLM (or your own text), and send approved scripts to production."
        actions={<div className="flex flex-wrap items-center gap-2">
          <select className="input w-64" value={cid} onChange={(e) => setCid(e.target.value)}>{channels.map((c) => <option key={c.id} value={c.id}>{c.name} · {c.niche}</option>)}</select>
          <select className="input w-72" title="Video style for this channel" value={channel?.video_style || "faceless"} onChange={async (e) => {
            const style = e.target.value;
            if (await run("style", () => api.put(`/channels/${cid}/style`, { video_style: style }), "Video style saved")) channelsApi.reload();
          }}>
            {STYLES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select></div>} />
      <div className="grid gap-6 xl:grid-cols-2">
        <Card title="Topics" actions={<>
          <input type="number" min={1} max={15} className="input w-20" value={count} onChange={(e) => setCount(Number(e.target.value))} />
          <button className="btn btn-primary" disabled={busy === "gen"} onClick={async () => (await run("gen", () => api.post("/topics/generate", { channel_id: cid, count }), "Topics generated")) && topics.reload()}>
            {busy === "gen" ? <Spinner /> : <Sparkles className="h-4 w-4" />}Research topics
          </button></>}>
          <div className="mb-4 flex gap-2">
            <input className="input" placeholder="Add your own topic" value={manualTopic.title} onChange={(e) => setManualTopic({ ...manualTopic, title: e.target.value })} />
            <input className="input" placeholder="Angle (optional)" value={manualTopic.angle} onChange={(e) => setManualTopic({ ...manualTopic, angle: e.target.value })} />
            <button className="btn btn-ghost" disabled={manualTopic.title.length < 3} onClick={async () => {
              if (await run("mt", () => api.post("/topics", { channel_id: cid, ...manualTopic }), "Topic added")) { setManualTopic({ title: "", angle: "" }); topics.reload(); }
            }}><Plus className="h-4 w-4" /></button>
          </div>
          <ErrorBox error={topics.error} />
          {topics.loading && !topics.data ? <Spinner /> : !topics.data?.length ? <Empty>No topics yet. Research topics with the LLM or add one yourself.</Empty> : (
            <ul className="divide-y divide-line">
              {topics.data.map((t) => (
                <li key={t.id} className="flex items-start gap-3 py-3">
                  <div className="min-w-0 flex-1">
                    <div className="font-medium">{t.title}{t.source === "research" && <span className="ml-2"><Badge color="blue">from channel research</Badge></span>}</div>
                    {t.angle && <div className="text-xs text-mute">{t.angle}</div>}
                    {t.sources?.length > 0 && <div className="mt-1 text-xs text-mute">Sources: {t.sources.map((s: any, i: number) => <a key={i} href={s.url || s.link} target="_blank" rel="noreferrer" className="mr-2 underline">{s.title?.slice(0, 40) || "link"}</a>)}</div>}
                  </div>
                  <Badge>{t.status}</Badge>
                  {t.status === "new" && <>
                    <button className="btn btn-primary" disabled={busy === "s" + t.id} onClick={async () => (await run("s" + t.id, () => api.post("/scripts/generate", { topic_id: t.id }), "Script written")) && reloadAll()}>
                      {busy === "s" + t.id ? <Spinner /> : <Sparkles className="h-4 w-4" />}Write script</button>
                    <button className="btn btn-ghost" title="Reject" onClick={async () => (await run("r" + t.id, () => api.patch(`/topics/${t.id}`, { status: "rejected" }))) && topics.reload()}><X className="h-4 w-4" /></button>
                  </>}
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card title="Scripts" actions={<button className="btn btn-ghost" onClick={() => setManualScript({ title: "", text: "" })}><Plus className="h-4 w-4" />Write my own</button>}>
          <ErrorBox error={scripts.error} />
          {scripts.loading && !scripts.data ? <Spinner /> : !scripts.data?.length ? <Empty>No scripts yet.</Empty> : (
            <ul className="divide-y divide-line">
              {scripts.data.map((s) => (
                <li key={s.id} className="py-3">
                  <div className="flex items-start gap-2">
                    <div className="min-w-0 flex-1">
                      <div className="font-medium">{s.title}</div>
                      <div className="text-xs text-mute">{s.provider}{s.model ? ` · ${s.model}` : ""} · {s.scenes?.length || 0} scenes · {fmtDate(s.created_at, tz)}</div>
                    </div>
                    <Badge>{s.status}</Badge>
                  </div>
                  <p className="mt-2 line-clamp-3 text-sm text-mute">{s.full_text}</p>
                  <Checks checks={s.checks} />
                  <div className="mt-2 flex flex-wrap gap-2">
                    {s.status !== "used" && <button className="btn btn-ghost" onClick={() => setEditing(JSON.parse(JSON.stringify(s)))}>Edit</button>}
                    {s.status === "needs_review" && <button className="btn btn-ghost" onClick={async () => confirm("Approve this script despite the flagged issues? You take responsibility for the flagged claims.") && (await run("a" + s.id, () => api.post(`/scripts/${s.id}/review`, { action: "approve" }), "Approved")) && scripts.reload()}><Check className="h-4 w-4" />Approve</button>}
                    {["needs_review", "approved", "draft"].includes(s.status) && <button className="btn btn-ghost" onClick={async () => (await run("x" + s.id, () => api.post(`/scripts/${s.id}/review`, { action: "reject" }), "Rejected")) && scripts.reload()}><Trash2 className="h-4 w-4" />Reject</button>}
                    {s.status === "approved" && <button className="btn btn-primary" disabled={busy === "p" + s.id} onClick={async () => (await run("p" + s.id, () => api.post("/videos", { channel_id: cid, script_id: s.id }), "Queued for production. Watch it in Video Production Studio.")) && scripts.reload()}>
                      {busy === "p" + s.id ? <Spinner /> : <Clapperboard className="h-4 w-4" />}Produce video</button>}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <Modal open={!!manualScript} onClose={() => setManualScript(null)} title="Write your own script" wide>
        {manualScript && <div className="space-y-4">
          <Field label="Title"><input className="input" value={manualScript.title} onChange={(e) => setManualScript({ ...manualScript, title: e.target.value })} /></Field>
          <Field label="Narration" hint="Split into scenes automatically by sentence. Safety and duplicate checks still run."><textarea className="input" rows={10} value={manualScript.text} onChange={(e) => setManualScript({ ...manualScript, text: e.target.value })} /></Field>
          <div className="flex justify-end gap-2">
            <button className="btn btn-ghost" onClick={() => setManualScript(null)}>Cancel</button>
            <button className="btn btn-primary" disabled={busy === "ms" || !manualScript.title || manualScript.text.length < 10} onClick={async () => {
              if (await run("ms", () => api.post("/scripts", { channel_id: cid, ...manualScript }), "Script saved")) { setManualScript(null); scripts.reload(); }
            }}>Save script</button>
          </div>
        </div>}
      </Modal>

      <Modal open={!!editing} onClose={() => setEditing(null)} title="Edit script" wide>
        {editing && <div className="space-y-3">
          <Field label="Title"><input className="input" value={editing.title} onChange={(e) => setEditing({ ...editing, title: e.target.value })} /></Field>
          {editing.scenes.map((sc: any, i: number) => (
            <div key={i} className="rounded-lg border border-line p-3">
              <div className="mb-2 flex items-center justify-between text-xs text-mute">Scene {i + 1}
                <button className="text-red-500" onClick={() => setEditing({ ...editing, scenes: editing.scenes.filter((_: any, j: number) => j !== i) })}>remove</button></div>
              <textarea className="input mb-2" rows={2} value={sc.narration} onChange={(e) => { const s = [...editing.scenes]; s[i] = { ...sc, narration: e.target.value }; setEditing({ ...editing, scenes: s }); }} />
              <div className="grid gap-2 md:grid-cols-2">
                <input className="input" placeholder="Visual search query (stock footage)" value={sc.visual_query || ""} onChange={(e) => { const s = [...editing.scenes]; s[i] = { ...sc, visual_query: e.target.value }; setEditing({ ...editing, scenes: s }); }} />
                <input className="input" placeholder="On-screen text" value={sc.on_screen_text || ""} onChange={(e) => { const s = [...editing.scenes]; s[i] = { ...sc, on_screen_text: e.target.value }; setEditing({ ...editing, scenes: s }); }} />
              </div>
            </div>
          ))}
          <button className="btn btn-ghost" onClick={() => setEditing({ ...editing, scenes: [...editing.scenes, { narration: "", visual_query: "", on_screen_text: "" }] })}><Plus className="h-4 w-4" />Add scene</button>
          <div className="flex justify-end gap-2">
            <button className="btn btn-ghost" onClick={() => setEditing(null)}>Cancel</button>
            <button className="btn btn-primary" onClick={async () => {
              const scenes = editing.scenes.filter((s: any) => s.narration.trim()).map((s: any) => ({ narration: s.narration, visual_query: s.visual_query || "", on_screen_text: (s.on_screen_text || "").slice(0, 80), chart: s.chart || null }));
              if (await run("ed", () => api.put(`/scripts/${editing.id}`, { title: editing.title, scenes }), "Saved and re-checked")) { setEditing(null); scripts.reload(); }
            }}>Save</button>
          </div>
        </div>}
      </Modal>
    </>
  );
}

function Checks({ checks }: { checks: any }) {
  if (!checks) return null;
  const issues = [...(checks.hold_reasons || [])];
  if (!issues.length) return null;
  return <ul className="mt-2 list-disc pl-5 text-xs text-amber-600 dark:text-amber-400">{issues.map((x: string, i: number) => <li key={i}>{x}</li>)}</ul>;
}
