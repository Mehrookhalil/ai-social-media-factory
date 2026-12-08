"use client";
import { useEffect, useRef, useState } from "react";
import { Download, Music, Play, PlugZap, Save, Trash2, Upload } from "lucide-react";
import { useMe } from "@/components/me";
import { api, fmtBytes } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Badge, Card, Empty, ErrorBox, Field, PageHeader, Spinner, Toggle, useAction, useToast } from "@/components/ui";

const INFO: Record<string, { title: string; desc: string; fields: [string, string][]; secret?: string; link?: string }> = {
  ollama: { title: "Ollama (local LLM)", desc: "Free, runs on your computer. Writes topics, scripts and metadata.", fields: [["url", "Server URL"], ["model", "Model (e.g. llama3.1:8b, qwen2.5:7b)"]], link: "https://ollama.com/download" },
  claude: { title: "Claude (optional, paid)", desc: "Anthropic API. Billed per token to your own API account. Blocked while zero-paid mode is on.", fields: [["model", "Model"], ["max_tokens", "Max output tokens"]], secret: "Anthropic API key", link: "https://console.anthropic.com/" },
  kokoro: { title: "Kokoro (natural voices)", desc: "Free, offline, human-like English voices. Apache-2.0 licence: commercial use allowed. Download once in the Voices section below.", fields: [], link: "https://huggingface.co/hexgrad/Kokoro-82M" },
  piper: { title: "Piper TTS", desc: "Free, offline neural voices. Download voices below.", fields: [] },
  espeak: { title: "eSpeak NG", desc: "Free, offline. Covers Urdu and is the always-available fallback.", fields: [] },
  pexels: { title: "Pexels (free stock)", desc: "Free API key. 200 requests/hour, 20,000/month. Attribution is added to descriptions.", fields: [], secret: "Pexels API key", link: "https://www.pexels.com/api/" },
  pixabay: { title: "Pixabay (free stock)", desc: "Free API key. 100 requests/60s. Media is downloaded and cached, never hotlinked.", fields: [], secret: "Pixabay API key", link: "https://pixabay.com/api/docs/" },
  local_sd: { title: "Local Stable Diffusion", desc: "Optional. AUTOMATIC1111 WebUI started with --api, for 'realistic' channels. Needs a capable GPU.", fields: [["url", "WebUI URL"], ["steps", "Steps"]], link: "https://github.com/AUTOMATIC1111/stable-diffusion-webui" },
};
const KIND: Record<string, string> = { llm: "Language models", tts: "Voice engines", stock: "Stock footage", image: "AI images" };

export default function ProvidersPage() {
  const provs = useApi<any[]>("/providers");
  const voices = useApi<any[]>("/voices");
  const music = useApi<any[]>("/music");
  const pricing = useApi<any>("/providers/claude/pricing").data;
  const { busy, run } = useAction();
  const groups = Object.keys(KIND).map((k) => [k, (provs.data || []).filter((p) => p.kind === k)] as const);

  return (
    <>
      <PageHeader title="AI Provider Settings" subtitle="Free and local providers are used first. Paid providers stay off unless you enable them and turn off zero-paid mode." />
      <ErrorBox error={provs.error} />
      {provs.loading && !provs.data ? <Spinner /> : groups.map(([k, list]) => list.length > 0 && (
        <div key={k} className="mb-6">
          <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-mute">{KIND[k]}</h2>
          <div className="grid gap-4 lg:grid-cols-2">{list.map((p) => <ProviderCard key={p.id} p={p} pricing={p.name === "claude" ? pricing : null} onSaved={provs.reload} />)}</div>
        </div>
      ))}

      <Card title="Voices" className="mb-6">
        <ErrorBox error={voices.error} />
        <KokoroPanel onInstalled={voices.reload} />
        <p className="mb-3 text-xs text-mute">Every voice shows its licence. "ok" = commercial use verified; "verify" = you must check and acknowledge the licence before it is used; "no" = non-commercial, always blocked.</p>
        {voices.loading && !voices.data ? <Spinner /> : (
          <div className="overflow-x-auto"><table className="tbl">
            <thead><tr><th>Voice</th><th>Lang</th><th>Gender</th><th>Engine</th><th>Licence</th><th>Status</th><th /></tr></thead>
            <tbody>{voices.data?.map((v) => <VoiceRow key={v.id} v={v} onChange={voices.reload} />)}</tbody>
          </table></div>
        )}
      </Card>

      <Card title={<span className="flex items-center gap-2"><Music className="h-4 w-4" />Background music library</span>}
        actions={<label className="btn btn-primary cursor-pointer">{busy === "mu" ? <Spinner /> : <Upload className="h-4 w-4" />}Upload track
          <input type="file" accept=".mp3,.wav,.m4a,.ogg" className="hidden" onChange={async (e) => {
            const f = e.target.files?.[0]; if (!f) return; const fd = new FormData(); fd.append("file", f);
            if (await run("mu", () => api.upload("/music", fd), "Track added")) music.reload(); e.target.value = "";
          }} /></label>}>
        <p className="mb-3 text-xs text-mute">Only upload music you have the rights to use commercially (e.g. YouTube Audio Library tracks marked "no attribution required", or your own). Without tracks, a soft synthesized pad is generated so videos never use unlicensed music.</p>
        {!music.data?.length ? <Empty>No tracks uploaded. The synthesized pad is used.</Empty> : (
          <ul className="divide-y divide-line">{music.data.map((m) => (
            <li key={m.name} className="flex items-center justify-between py-2 text-sm"><span>{m.name} <span className="text-xs text-mute">{fmtBytes(m.bytes)}</span></span>
              <button className="btn btn-danger" onClick={async () => confirm(`Remove ${m.name}?`) && (await run("md", () => api.del(`/music/${encodeURIComponent(m.name)}`), "Removed")) && music.reload()}><Trash2 className="h-4 w-4" /></button></li>
          ))}</ul>
        )}
      </Card>
    </>
  );
}

function ProviderCard({ p, pricing, onSaved }: { p: any; pricing: any; onSaved: () => void }) {
  const info = INFO[p.name] || { title: p.name, desc: "", fields: [] };
  const [enabled, setEnabled] = useState(p.enabled);
  const [cfg, setCfg] = useState<Record<string, any>>({ ...p.config });
  const [secret, setSecret] = useState("");
  const [test, setTest] = useState<any>(null);
  const { busy, run } = useAction();
  const save = async () => {
    const config: Record<string, any> = { ...cfg };
    for (const k of ["max_tokens", "steps"]) if (config[k] !== undefined && config[k] !== "") config[k] = Number(config[k]);
    if (await run("s", () => api.put(`/providers/${p.id}`, { enabled, config, ...(secret && { secret }) }), "Saved")) { setSecret(""); onSaved(); }
  };
  return (
    <Card title={<span className="flex items-center gap-2">{info.title}{p.is_paid ? <Badge color="amber">paid</Badge> : <Badge color="green">free</Badge>}</span>}
      actions={<Toggle checked={enabled} onChange={setEnabled} label={enabled ? "Enabled" : "Disabled"} />}>
      <p className="mb-3 text-sm text-mute">{info.desc} {info.link && <a href={info.link} target="_blank" rel="noreferrer" className="text-brand underline">Get it</a>}</p>
      <div className="space-y-3">
        {p.server_managed && info.fields.some(([k]) => k === "url") && <p className="text-xs text-mute">The server address is managed by the platform administrator.</p>}
        {info.fields.filter(([k]) => !(p.server_managed && k === "url")).map(([k, l]) => <Field key={k} label={l}><input className="input" value={cfg[k] ?? ""} onChange={(e) => setCfg({ ...cfg, [k]: e.target.value })} /></Field>)}
        {p.name === "claude" && pricing && <div className="text-xs text-mute">Prices per million tokens (input/output): {Object.entries(pricing).map(([m, v]: [string, any]) => `${m} $${v.input_per_mtok}/$${v.output_per_mtok}`).join(" · ")}. Spend counts toward your monthly budget cap.</div>}
        {info.secret && <Field label={info.secret} hint={p.has_secret ? `Stored encrypted (${p.secret_hint}). Leave blank to keep.` : "Stored encrypted on the server; never shown again."}>
          <input type="password" autoComplete="off" className="input" value={secret} onChange={(e) => setSecret(e.target.value)} /></Field>}
        {test && <div className={`rounded-lg p-2 text-xs ${test.ok ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" : "bg-red-500/10 text-red-500"}`}>{test.message}{test.models && <div>Models: {test.models.join(", ") || "none"}</div>}</div>}
        <div className="flex gap-2">
          <button className="btn btn-primary" disabled={busy === "s"} onClick={save}>{busy === "s" ? <Spinner /> : <Save className="h-4 w-4" />}Save</button>
          <button className="btn btn-ghost" disabled={busy === "t"} onClick={() => run("t", async () => setTest(await api.post(`/providers/${p.id}/test`)))}>{busy === "t" ? <Spinner /> : <PlugZap className="h-4 w-4" />}Test</button>
          {p.has_secret && <button className="btn btn-ghost" onClick={async () => (await run("c", () => api.put(`/providers/${p.id}`, { enabled: false, config: {}, clear_secret: true }), "Key removed")) && onSaved()}>Remove key</button>}
        </div>
      </div>
    </Card>
  );
}

function VoiceRow({ v, onChange }: { v: any; onChange: () => void }) {
  const { busy, run } = useAction();
  const owner = !!useMe().me?.is_superadmin;
  const toast = useToast();
  const audio = useRef<HTMLAudioElement | null>(null);
  const preview = async () => {
    const sample: Record<string, string> = { en: "Small habits compound. Start today.", ar: "العادات الصغيرة تصنع فرقاً كبيراً.", ur: "چھوٹی عادتیں بڑا فرق پیدا کرتی ہیں۔" };
    await run("p", async () => {
      const blob = await api.post<Blob>("/voices/preview", { voice_id: v.id, text: sample[v.lang] || "Hello, this is a voice preview.", speed: 1 });
      audio.current?.pause();
      audio.current = new Audio(URL.createObjectURL(blob));
      await audio.current.play();
    });
  };
  const color = v.commercial === "ok" ? "green" : v.commercial === "verify" ? "amber" : "red";
  return (
    <tr>
      <td className="text-xs"><div className="font-mono">{v.id}</div>{v.label && <div className="text-mute">{v.label}{v.recommended ? " ★" : ""}</div>}</td><td>{v.lang}</td><td>{v.gender}</td><td>{v.engine}</td>
      <td className="max-w-xs text-xs"><Badge color={color}>{v.commercial}</Badge> {v.license}</td>
      <td>{v.installed ? <Badge color="green">installed</Badge> : <Badge color="gray">not downloaded</Badge>}</td>
      <td className="whitespace-nowrap space-x-1">
        {owner && !v.installed && v.engine === "piper" && v.commercial !== "no" && <button className="btn btn-ghost" disabled={busy === "d"} onClick={async () => (await run("d", () => api.post(`/voices/${encodeURIComponent(v.id)}/download`), "Voice downloaded")) && onChange()}>{busy === "d" ? <Spinner /> : <Download className="h-4 w-4" />}Download</button>}
        {v.installed && v.commercial !== "no" && <button className="btn btn-ghost" disabled={busy === "p"} onClick={preview}>{busy === "p" ? <Spinner /> : <Play className="h-4 w-4" />}</button>}
        {v.commercial === "verify" && <label className="inline-flex items-center gap-1 text-xs"><input type="checkbox" checked={v.acknowledged} onChange={async (e) => {
          if (e.target.checked && !confirm(`Confirm you have checked the licence and may use this voice commercially:\n\n${v.license}`)) return;
          if (await run("a", () => api.post(`/voices/${encodeURIComponent(v.id)}/acknowledge`, { acknowledged: e.target.checked }))) { toast("Saved"); onChange(); }
        }} />licence checked</label>}
      </td>
    </tr>
  );
}

function KokoroPanel({ onInstalled }: { onInstalled: () => void }) {
  const st = useApi<any>("/voices/engines/kokoro");
  const owner = !!useMe().me?.is_superadmin;
  const { busy, run } = useAction();
  const state = st.data?.state;
  useEffect(() => {
    if (state !== "downloading") return;
    const t = setInterval(st.reload, 2000);
    return () => clearInterval(t);
  }, [state, st.reload]);
  useEffect(() => { if (state === "installed") onInstalled(); }, [state, onInstalled]);
  if (!st.data) return null;
  const pct = st.data.total ? Math.round((100 * st.data.done) / st.data.total) : 0;
  return (
    <div className={`mb-4 rounded-lg border p-3 text-sm ${state === "installed" ? "border-emerald-500/40 bg-emerald-500/10" : "border-amber-500/40 bg-amber-500/10"}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="font-medium">Kokoro natural voices {state === "installed" ? <Badge color="green">ready</Badge> : state === "downloading" ? <Badge color="blue">downloading</Badge> : <Badge color="amber">not downloaded</Badge>}</div>
          <div className="text-xs text-mute">The most human-sounding free voices (English, US and UK accents). Licence Apache-2.0: you may use them in monetized videos. One-time download of about 350 MB; after that they work offline.</div>
          {state === "downloading" && <div className="mt-2 h-2 w-64 overflow-hidden rounded bg-panel2"><div className="h-full bg-brand" style={{ width: `${pct}%` }} /></div>}
          {state === "downloading" && <div className="text-xs text-mute">{pct}% ({fmtBytes(st.data.done || 0)} of {st.data.total ? fmtBytes(st.data.total) : "…"})</div>}
          {state === "failed" && <div className="text-xs text-red-500">Download failed: {st.data.error}</div>}
        </div>
        {owner && state !== "installed" && state !== "downloading" && <button className="btn btn-primary" disabled={busy === "k"} onClick={async () => { if (await run("k", () => api.post("/voices/engines/kokoro/download"), "Download started")) st.reload(); }}>
          {busy === "k" ? <Spinner /> : <Download className="h-4 w-4" />}Download Kokoro voices</button>}
      </div>
    </div>
  );
}
