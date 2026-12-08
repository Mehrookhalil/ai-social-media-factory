"use client";
import { useEffect, useRef, useState } from "react";
import { Dumbbell, Film, History, Pencil, PenLine, Play, Plus, Settings2, Trash2, Upload, Link2 } from "lucide-react";
import { api, fileUrl, fmtDate } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Badge, Card, Empty, ErrorBox, Field, Modal, PageHeader, Spinner, Toggle, useAction } from "@/components/ui";
import { useTz } from "@/components/me";

const PLATFORMS = ["youtube", "tiktok", "facebook", "instagram"] as const;
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const LANGS = [["en", "English"], ["ar", "Arabic"], ["ur", "Urdu"]];
const ENGINE_GROUPS = [["kokoro", "Natural, human-like (Kokoro)"], ["piper", "Neural (Piper)"], ["espeak", "Robotic (eSpeak)"]];

type Channel = any;

const blank = () => ({
  name: "", niche: "Motivation", sub_niche: "", country: "", tone: "", description: "", target_audience: "", language: "en",
  brand: { primary_color: "#6D28D9", secondary_color: "#0F172A", accent_color: "#FACC15", tagline: "" },
  default_voice: { voice_id: "", speed: 1.0 }, video_style: "faceless", content_strategy: "", daily_target: 1, is_active: true,
});

export default function ChannelsPage() {
  const { data, error, loading, reload } = useApi<Channel[]>("/channels");
  const optionsApi = useApi<any>("/content/options");
  const options = optionsApi.data;
  const niches: string[] = (options?.niches || []).map((n: any) => n.name);
  const langs: string[][] = options?.languages?.map((l: any) => [l.code, l.name]) || LANGS;
  const voices = useApi<any[]>("/voices").data || [];
  const accounts = useApi<any[]>("/accounts").data || [];
  const [edit, setEdit] = useState<any | null>(null);
  const [settingsFor, setSettingsFor] = useState<Channel | null>(null);
  const [linkFor, setLinkFor] = useState<Channel | null>(null);
  const [historyFor, setHistoryFor] = useState<Channel | null>(null);
  const [templateFor, setTemplateFor] = useState<Channel | null>(null);
  const templates = useApi<any[]>("/channels/templates/list").data || [];
  const { busy, run } = useAction();

  const save = async () => {
    const body = { ...edit };
    const id = body.id;
    const payload = {
      name: body.name, niche: body.niche, sub_niche: body.sub_niche || "", country: (body.country || "").toUpperCase(),
      tone: body.tone || "", description: body.description || "", target_audience: body.target_audience || "",
      language: body.language, brand: { primary_color: body.brand.primary_color, secondary_color: body.brand.secondary_color,
        accent_color: body.brand.accent_color, tagline: body.brand.tagline || "" },
      default_voice: { voice_id: body.default_voice?.voice_id || null, speed: Number(body.default_voice?.speed || 1) },
      video_style: body.video_style, content_strategy: body.content_strategy || "", daily_target: Number(body.daily_target),
      is_active: body.is_active,
    };
    const ok = await run("save", () => (id ? api.put(`/channels/${id}`, payload) : api.post("/channels", payload)), id ? "Channel updated" : "Channel created");
    if (ok) { setEdit(null); reload(); }
  };

  const del = async (c: Channel) => {
    if (!confirm(`Delete channel "${c.name}" and all of its scripts, videos and jobs? This cannot be undone.`)) return;
    if (await run("del" + c.id, () => api.del(`/channels/${c.id}`), "Channel deleted")) reload();
  };

  const uploadLogo = async (c: Channel, f: File) => {
    const fd = new FormData();
    fd.append("file", f);
    if (await run("logo" + c.id, () => api.upload(`/channels/${c.id}/logo`, fd), "Logo uploaded")) reload();
  };

  const langVoices = (lang: string) => voices.filter((v) => v.lang === lang);

  return (
    <>
      <PageHeader title="Channel Management" subtitle="Each channel has its own niche, brand, voice, quota and publishing schedule."
        actions={<button className="btn btn-primary" onClick={() => setEdit(blank())}><Plus className="h-4 w-4" />New channel</button>} />
      <ErrorBox error={error} />
      {loading && !data ? <Spinner /> : !data?.length ? (
        <Empty>No channels yet. Create your first channel to start producing videos.</Empty>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {data.map((c) => (
            <Card key={c.id}>
              <div className="flex items-start gap-3">
                <div className="flex h-12 w-12 shrink-0 items-center justify-center overflow-hidden rounded-lg" style={{ background: c.brand?.primary_color }}>
                  {c.brand?.logo_path ? <img src={fileUrl(c.brand.logo_path)} alt="" className="h-full w-full object-contain" /> :
                    <span className="text-lg font-bold text-white">{c.name.slice(0, 1)}</span>}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <h3 className="truncate font-semibold">{c.name}</h3>
                    {!c.is_active && <Badge color="gray">paused</Badge>}
                  </div>
                  <div className="text-xs text-mute">{c.niche} · {c.language.toUpperCase()} · {c.video_style} · {c.daily_target}/day</div>
                  <div className="truncate text-xs text-mute">Voice: {voiceName(voices, c.default_voice?.voice_id)}</div>
                  {c.video_template && <div className="truncate text-xs text-mute">Template: {templates.find((t) => t.key === c.video_template)?.label || c.video_template}</div>}
                </div>
              </div>
              {c.description && <p className="mt-3 line-clamp-2 text-sm text-mute">{c.description}</p>}
              <div className="mt-3 flex flex-wrap gap-1">
                {c.accounts.length ? c.accounts.map((a: any) => (
                  <Badge key={a.id} color={a.status === "connected" ? "green" : "red"}>{`${a.platform}: ${a.name}`}</Badge>
                )) : <span className="text-xs text-mute">No accounts linked (videos go to manual export)</span>}
              </div>
              <div className="mt-3 flex flex-wrap gap-2 text-xs text-mute">
                {Object.entries(c.video_counts || {}).map(([k, v]) => <span key={k}>{k}: {String(v)}</span>)}
              </div>
              <div className="mt-4 flex flex-wrap gap-2">
                <button className="btn btn-ghost" onClick={() => setEdit(JSON.parse(JSON.stringify(c)))}><Pencil className="h-4 w-4" />Edit</button>
                <button className="btn btn-ghost" onClick={() => setSettingsFor(c)}><Settings2 className="h-4 w-4" />Settings</button>
                <button className="btn btn-ghost" onClick={() => setLinkFor(c)}><Link2 className="h-4 w-4" />Accounts</button>
                <button className="btn btn-ghost" onClick={() => setHistoryFor(c)}><History className="h-4 w-4" />History</button>
                <button className="btn btn-ghost" onClick={() => setTemplateFor(c)}><Film className="h-4 w-4" />Video template</button>
                {!(c.video_style === "doodle" && c.settings?.aspect_ratio === "16:9" && (c.settings?.duration_min_sec || 0) >= 180) &&
                  <button className="btn btn-ghost" title="Hand-drawn pencil sketches, 16:9, 3-5 minutes with chapters, Michael's voice" disabled={busy === "ps" + c.id}
                    onClick={async () => { if (await run("ps" + c.id, () => api.put(`/channels/${c.id}/preset`, { preset: "pencil_sketch" }), "Pencil-sketch style on: 16:9, 3-5 min, Michael's voice")) reload(); }}>
                    <PenLine className="h-4 w-4" />Pencil-sketch style</button>}
                {c.video_style !== "fitness3d" &&
                  <button className="btn btn-ghost" title="3D training mannequin doing each exercise, glowing muscles, pop-up captions. 9:16 Shorts, 30-60 s, Michael's voice" disabled={busy === "f3" + c.id}
                    onClick={async () => { if (await run("f3" + c.id, () => api.put(`/channels/${c.id}/preset`, { preset: "fitness_3d" }), "3D fitness style on: 9:16 Shorts, 30-60 s. For long YouTube workouts pick the \"3D fitness workout (long)\" video template.")) reload(); }}>
                    <Dumbbell className="h-4 w-4" />3D fitness style</button>}
                <label className="btn btn-ghost cursor-pointer">
                  {busy === "logo" + c.id ? <Spinner /> : <Upload className="h-4 w-4" />}Logo
                  <input type="file" accept="image/*" className="hidden" onChange={(e) => e.target.files?.[0] && uploadLogo(c, e.target.files[0])} />
                </label>
                <button className="btn btn-danger" disabled={busy === "del" + c.id} onClick={() => del(c)}><Trash2 className="h-4 w-4" /></button>
              </div>
            </Card>
          ))}
        </div>
      )}

      <Modal open={!!templateFor} onClose={() => setTemplateFor(null)} title={`Video template · ${templateFor?.name || ""}`} wide>
        {templateFor && <div className="grid gap-3 md:grid-cols-2">
          {templates.map((t) => (
            <div key={t.key} className={`rounded-xl border p-3 ${templateFor.video_template === t.key ? "border-emerald-500" : "border-line"}`}>
              <div className="flex items-center justify-between gap-2"><span className="font-medium">{t.label}</span>
                {templateFor.video_template === t.key && <Badge color="green">current</Badge>}</div>
              <p className="mt-1 text-sm text-mute">{t.description}</p>
              <p className="mt-1 text-xs text-mute">{t.aspect} · {Math.round(t.duration_min_sec / 6) / 10}-{Math.round(t.duration_max_sec / 6) / 10} min · Full HD{t.effects.length ? ` · ${t.effects.map((e: string) => ({ letterbox: "film bars", lower_third: "lower third", waveform: "audio waveform", sfx: "whoosh effects" } as any)[e]).join(", ")}` : ""}</p>
              {!t.available ? <p className="mt-2 text-xs text-amber-600">{t.reason}</p> :
                <button className="btn btn-ghost mt-2" disabled={busy === "tp" + t.key} onClick={async () => {
                  if (await run("tp" + t.key, () => api.put(`/channels/${templateFor.id}/template`, { template: t.key }), `${t.label} applied. New videos use it.`)) { setTemplateFor(null); reload(); }
                }}>{busy === "tp" + t.key ? <Spinner /> : null}Use this template</button>}
            </div>
          ))}
          <p className="text-xs text-mute md:col-span-2">Applying a template sets the channel's format, length and thumbnail style. Videos already made are not changed. Voice and publishing settings stay as they are.</p>
        </div>}
      </Modal>

      <Modal open={!!edit} onClose={() => setEdit(null)} title={edit?.id ? "Edit channel" : "New channel"} wide>
        {edit && (
          <div className="grid gap-4 md:grid-cols-2">
            <Field label="Name"><input className="input" value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></Field>
            <Field label="Niche" hint={edit.niche && niches.length > 0 && !niches.some((n) => n.toLowerCase() === edit.niche.trim().toLowerCase())
              ? <button type="button" className="underline" disabled={busy === "niche"} onClick={async () => {
                  if (await run("niche", () => api.post("/niches", { name: edit.niche, sub_niches: edit.sub_niche ? [edit.sub_niche] : [] }), "Saved to your niches")) optionsApi.reload();
                }}>Save “{edit.niche}” as one of my niches</button> : "Pick one or type your own."}>
              <input className="input" list="niches" value={edit.niche} onChange={(e) => setEdit({ ...edit, niche: e.target.value })} />
              <datalist id="niches">{niches.map((n) => <option key={n} value={n} />)}</datalist>
            </Field>
            <Field label="Sub-niche (optional)">
              <input className="input" list="subniches" value={edit.sub_niche || ""} onChange={(e) => setEdit({ ...edit, sub_niche: e.target.value })} />
              <datalist id="subniches">{(options?.niches?.find((n: any) => n.name === edit.niche)?.sub_niches || []).map((n: string) => <option key={n} value={n} />)}</datalist>
            </Field>
            <Field label="Tone of voice">
              <select className="input" value={edit.tone || ""} onChange={(e) => setEdit({ ...edit, tone: e.target.value })}>
                <option value="">Automatic</option>
                {(options?.tones || []).map((t: string) => <option key={t} value={t}>{t}</option>)}
              </select>
            </Field>
            <Field label="Country (optional)" hint="Two letters, e.g. SA, US, PK. Used for research and search questions. Empty = worldwide.">
              <input className="input uppercase" maxLength={2} value={edit.country || ""} onChange={(e) => setEdit({ ...edit, country: e.target.value.replace(/[^a-z]/gi, "").toUpperCase() })} />
            </Field>
            <Field label="Language">
              <select className="input" value={edit.language} onChange={(e) => setEdit({ ...edit, language: e.target.value, default_voice: { ...edit.default_voice, voice_id: "" } })}>
                {langs.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
              </select>
            </Field>
            <Field label="Video style" hint="Whiteboard cartoon explainer: like a hand-drawn explainer with a pencil drawing each idea. Works in every size; for long YouTube videos pick 16:9 and 2 to 4 minutes in Settings.">
              <select className="input" value={edit.video_style} onChange={(e) => setEdit({ ...edit, video_style: e.target.value })}>
                <option value="doodle">✏️ Whiteboard / pencil sketch cartoon explainer (like the sleep video)</option>
                <option value="fitness3d">💪 3D fitness mannequin (exercises with glowing muscles)</option>
                <option value="faceless">Faceless (stock footage + voiceover)</option>
                <option value="animated">Animated (kinetic text, charts)</option>
                <option value="realistic">Realistic AI visuals (local Stable Diffusion)</option>
              </select>
            </Field>
            <Field label="Voice" hint="Natural (Kokoro) voices sound the most human and may be used in monetized videos. A voice that is not downloaded yet downloads automatically the first time a video is made. ★ = recommended.">
              <div className="flex gap-2">
                <select className="input" value={edit.default_voice?.voice_id || ""} onChange={(e) => setEdit({ ...edit, default_voice: { ...edit.default_voice, voice_id: e.target.value } })}>
                  <option value="">Automatic (best natural voice available)</option>
                  {ENGINE_GROUPS.map(([eng, title]) => {
                    const list = langVoices(edit.language).filter((v) => v.engine === eng);
                    return list.length > 0 && <optgroup key={eng} label={title}>
                      {list.map((v) => <option key={v.id} value={v.id} disabled={v.commercial === "no"}>
                        {v.label ? `${v.label}${v.recommended ? " ★" : ""}` : `${v.id} · ${v.gender}`}{v.commercial !== "ok" ? ` · licence ${v.commercial}` : ""}{v.installed ? "" : " (downloads on first use)"}
                      </option>)}
                    </optgroup>;
                  })}
                </select>
                <VoicePreview voiceId={edit.default_voice?.voice_id} speed={Number(edit.default_voice?.speed || 1)} voices={voices} />
              </div>
            </Field>
            <Field label={`Voice speed: ${Number(edit.default_voice?.speed || 1).toFixed(2)}x`}>
              <input type="range" min={0.5} max={2} step={0.05} className="w-full" value={edit.default_voice?.speed || 1}
                onChange={(e) => setEdit({ ...edit, default_voice: { ...edit.default_voice, speed: Number(e.target.value) } })} />
            </Field>
            <Field label="Daily video target"><input type="number" min={0} max={100} className="input" value={edit.daily_target} onChange={(e) => setEdit({ ...edit, daily_target: e.target.value })} /></Field>
            <Field label="Target audience"><input className="input" value={edit.target_audience || ""} onChange={(e) => setEdit({ ...edit, target_audience: e.target.value })} /></Field>
            <div className="md:col-span-2"><Field label="Description"><textarea className="input" rows={2} value={edit.description || ""} onChange={(e) => setEdit({ ...edit, description: e.target.value })} /></Field></div>
            <div className="md:col-span-2"><Field label="Content strategy" hint="Guidance passed to the AI when it picks topics and writes scripts."><textarea className="input" rows={3} value={edit.content_strategy || ""} onChange={(e) => setEdit({ ...edit, content_strategy: e.target.value })} /></Field></div>
            <div className="grid grid-cols-3 gap-3 md:col-span-2">
              {(["primary_color", "secondary_color", "accent_color"] as const).map((k) => (
                <Field key={k} label={k.replace("_", " ")}>
                  <div className="flex gap-2">
                    <input type="color" className="h-9 w-12 rounded border border-line bg-transparent" value={edit.brand[k]} onChange={(e) => setEdit({ ...edit, brand: { ...edit.brand, [k]: e.target.value.toUpperCase() } })} />
                    <input className="input" value={edit.brand[k]} onChange={(e) => setEdit({ ...edit, brand: { ...edit.brand, [k]: e.target.value } })} />
                  </div>
                </Field>
              ))}
            </div>
            <Field label="Brand tagline"><input className="input" value={edit.brand.tagline || ""} onChange={(e) => setEdit({ ...edit, brand: { ...edit.brand, tagline: e.target.value } })} /></Field>
            <div className="flex items-end"><Toggle checked={edit.is_active} onChange={(v) => setEdit({ ...edit, is_active: v })} label="Channel active (included in daily production)" /></div>
            <div className="flex justify-end gap-2 md:col-span-2">
              <button className="btn btn-ghost" onClick={() => setEdit(null)}>Cancel</button>
              <button className="btn btn-primary" disabled={busy === "save" || !edit.name} onClick={save}>{busy === "save" && <Spinner />}Save</button>
            </div>
          </div>
        )}
      </Modal>

      {settingsFor && <SettingsModal channel={settingsFor} onClose={() => { setSettingsFor(null); reload(); }} />}
      {linkFor && <LinkModal channel={linkFor} accounts={accounts} onClose={() => { setLinkFor(null); reload(); }} />}
      {historyFor && <HistoryModal channel={historyFor} onClose={() => setHistoryFor(null)} />}
    </>
  );
}

function SettingsModal({ channel, onClose }: { channel: Channel; onClose: () => void }) {
  const [s, setS] = useState<any>(() => JSON.parse(JSON.stringify(channel.settings || {})));
  const [text, setText] = useState(() => ({
    hashtags: (s.default_hashtags || []).join(" "), rss: (s.rss_sources || []).join("\n"),
    sched: Object.fromEntries(PLATFORMS.map((p) => [p, (s.publish_schedule?.[p] || []).join(", ")])),
  }));
  const { busy, run } = useAction();
  const save = async () => {
    const body = {
      duration_min_sec: Number(s.duration_min_sec), duration_max_sec: Number(s.duration_max_sec), aspect_ratio: s.aspect_ratio,
      publish_schedule: Object.fromEntries(PLATFORMS.map((p) => [p, text.sched[p].split(/[,\s]+/).filter(Boolean)])),
      publish_days: s.publish_days, default_hashtags: text.hashtags.split(/\s+/).filter(Boolean),
      disclaimer: s.disclaimer || "", cta: s.cta || "", rss_sources: text.rss.split(/\s+/).filter(Boolean),
      music_enabled: s.music_enabled, subtitles_enabled: s.subtitles_enabled, subtitle_style: s.subtitle_style || {},
      thumbnail_template: s.thumbnail_template, llm_provider: s.llm_provider || null, auto_publish: s.auto_publish,
      require_review: s.require_review,
    };
    if (await run("s", () => api.put(`/channels/${channel.id}/settings`, body), "Settings saved")) onClose();
  };
  const presets: [string, number, number][] = [["15–30 s", 15, 30], ["30–60 s", 30, 60], ["1–3 min", 60, 180], ["3–5 min", 180, 300], ["5–10 min", 300, 600]];
  return (
    <Modal open onClose={onClose} title={`Settings · ${channel.name}`} wide>
      <div className="grid gap-4 md:grid-cols-2">
        <div className="md:col-span-2">
          <span className="label">Duration</span>
          <div className="mb-2 flex flex-wrap gap-2">
            {presets.map(([l, a, b]) => (
              <button key={l} className={`btn ${s.duration_min_sec === a && s.duration_max_sec === b ? "btn-primary" : "btn-ghost"}`} onClick={() => setS({ ...s, duration_min_sec: a, duration_max_sec: b })}>{l}</button>
            ))}
          </div>
          <div className="flex gap-3">
            <Field label="Custom min (s)"><input type="number" className="input" value={s.duration_min_sec} onChange={(e) => setS({ ...s, duration_min_sec: Number(e.target.value) })} /></Field>
            <Field label="Custom max (s)"><input type="number" className="input" value={s.duration_max_sec} onChange={(e) => setS({ ...s, duration_max_sec: Number(e.target.value) })} /></Field>
          </div>
        </div>
        <Field label="Format">
          <select className="input" value={s.aspect_ratio} onChange={(e) => setS({ ...s, aspect_ratio: e.target.value })}>
            <option value="9:16">9:16 vertical (Shorts, TikTok, Reels)</option>
            <option value="16:9">16:9 landscape (YouTube)</option>
            <option value="1:1">1:1 square</option>
          </select>
        </Field>
        <Field label="Thumbnail template">
          <select className="input" value={s.thumbnail_template} onChange={(e) => setS({ ...s, thumbnail_template: e.target.value })}>
            {["cartoon", "fitness3d", "bold", "split", "minimal", "headline"].map((t) => <option key={t} value={t}>{t === "cartoon" ? "cartoon (paper sketch + yellow text panel)" : t === "fitness3d" ? "3D fitness (mannequin close-up + big text)" : t}</option>)}
          </select>
        </Field>
        <div className="md:col-span-2">
          <span className="label">Publishing times (HH:MM, organization time zone)</span>
          <div className="grid gap-2 md:grid-cols-2">
            {PLATFORMS.map((p) => (
              <Field key={p} label={p}><input className="input" placeholder="09:00, 15:00" value={text.sched[p]} onChange={(e) => setText({ ...text, sched: { ...text.sched, [p]: e.target.value } })} /></Field>
            ))}
          </div>
        </div>
        <div className="md:col-span-2">
          <span className="label">Publishing days</span>
          <div className="flex flex-wrap gap-2">
            {DAYS.map((d, i) => {
              const on = (s.publish_days || []).includes(i);
              return <button key={d} className={`btn ${on ? "btn-primary" : "btn-ghost"}`} onClick={() => setS({ ...s, publish_days: on ? s.publish_days.filter((x: number) => x !== i) : [...(s.publish_days || []), i].sort() })}>{d}</button>;
            })}
          </div>
        </div>
        <Field label="Default hashtags (space separated)"><input className="input" value={text.hashtags} onChange={(e) => setText({ ...text, hashtags: e.target.value })} /></Field>
        <Field label="Call to action"><input className="input" value={s.cta || ""} onChange={(e) => setS({ ...s, cta: e.target.value })} /></Field>
        <div className="md:col-span-2"><Field label="Disclaimer" hint="Finance/crypto/trading niches get a standard disclaimer automatically when this is empty."><textarea className="input" rows={2} value={s.disclaimer || ""} onChange={(e) => setS({ ...s, disclaimer: e.target.value })} /></Field></div>
        <div className="md:col-span-2"><Field label="RSS sources for topic research (one URL per line)" hint="Topics based on news only use facts present in these feeds."><textarea className="input" rows={3} value={text.rss} onChange={(e) => setText({ ...text, rss: e.target.value })} /></Field></div>
        <Field label="LLM for this channel">
          <select className="input" value={s.llm_provider || ""} onChange={(e) => setS({ ...s, llm_provider: e.target.value })}>
            <option value="">Organization default</option><option value="ollama">Ollama (local, free)</option><option value="claude">Claude (paid, must be enabled)</option>
          </select>
        </Field>
        <div className="flex flex-col justify-end gap-2">
          <Toggle checked={s.music_enabled} onChange={(v) => setS({ ...s, music_enabled: v })} label="Background music" />
          <Toggle checked={s.subtitles_enabled} onChange={(v) => setS({ ...s, subtitles_enabled: v })} label="Burned-in subtitles" />
          <Toggle checked={s.auto_publish} onChange={(v) => setS({ ...s, auto_publish: v })} label="Schedule automatically after QC" />
          <Toggle checked={s.require_review} onChange={(v) => setS({ ...s, require_review: v })} label="Hold every video for my review" />
        </div>
        <div className="flex justify-end gap-2 md:col-span-2">
          <button className="btn btn-ghost" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={busy === "s"} onClick={save}>{busy === "s" && <Spinner />}Save settings</button>
        </div>
      </div>
    </Modal>
  );
}

function LinkModal({ channel, accounts, onClose }: { channel: Channel; accounts: any[]; onClose: () => void }) {
  const [sel, setSel] = useState<string[]>(channel.accounts.map((a: any) => a.id));
  const { busy, run } = useAction();
  const save = async () => {
    if (await run("l", () => api.put(`/channels/${channel.id}/accounts`, { social_account_ids: sel }), "Accounts linked")) onClose();
  };
  return (
    <Modal open onClose={onClose} title={`Publishing accounts · ${channel.name}`}>
      {!accounts.length ? <Empty>No social accounts connected yet. Connect them on the Social Accounts page.</Empty> : (
        <div className="space-y-2">
          {accounts.map((a) => (
            <label key={a.id} className="flex items-center gap-3 rounded-lg border border-line p-3">
              <input type="checkbox" checked={sel.includes(a.id)} onChange={(e) => setSel(e.target.checked ? [...sel, a.id] : sel.filter((x) => x !== a.id))} />
              <span className="flex-1"><span className="font-medium">{a.name}</span> <span className="text-xs text-mute">{a.platform}{a.handle ? ` · @${a.handle}` : ""}</span></span>
              <Badge>{a.status}</Badge>
            </label>
          ))}
          <p className="text-xs text-mute">Platforms without a linked account still get a manual-export package; nothing is marked published until you confirm it.</p>
        </div>
      )}
      <div className="mt-4 flex justify-end gap-2">
        <button className="btn btn-ghost" onClick={onClose}>Cancel</button>
        <button className="btn btn-primary" disabled={busy === "l"} onClick={save}>Save</button>
      </div>
    </Modal>
  );
}

function HistoryModal({ channel, onClose }: { channel: Channel; onClose: () => void }) {
  const { data, error, loading } = useApi<any[]>(`/channels/${channel.id}/history`);
  const tz = useTz();
  return (
    <Modal open onClose={onClose} title={`History · ${channel.name}`} wide>
      <ErrorBox error={error} />
      {loading ? <Spinner /> : !data?.length ? <Empty>No videos produced for this channel yet.</Empty> : (
        <div className="overflow-x-auto">
          <table className="tbl">
            <thead><tr><th>Created</th><th>Title</th><th>Status</th><th>Publishing</th></tr></thead>
            <tbody>
              {data.map((v) => (
                <tr key={v.id}>
                  <td className="whitespace-nowrap">{fmtDate(v.created_at, tz)}</td>
                  <td>{v.title || "(untitled)"}</td>
                  <td><Badge>{v.status}</Badge></td>
                  <td className="space-x-1">{v.jobs.map((j: any, i: number) => j.url
                    ? <a key={i} href={j.url} target="_blank" rel="noreferrer" className="text-brand underline">{j.platform}</a>
                    : <Badge key={i} color={j.status === "published" ? "green" : undefined}>{`${j.platform} ${j.status}`}</Badge>)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Modal>
  );
}

function voiceName(voices: any[], id?: string | null) {
  if (!id) return "Automatic";
  const v = voices.find((x) => x.id === id);
  if (!v) return id;
  const kind = v.engine === "kokoro" ? "natural" : v.engine === "espeak" ? "robotic" : "neural";
  return `${v.label ? v.label.split(":")[0] : v.id} (${kind})`;
}

function VoicePreview({ voiceId, speed, voices }: { voiceId?: string; speed: number; voices: any[] }) {
  const { busy, run } = useAction();
  const audio = useRef<HTMLAudioElement | null>(null);
  const v = voices.find((x) => x.id === voiceId);
  const disabled = !v || !v.installed || busy === "p";
  const title = !voiceId ? "Pick a voice to preview it" : v && !v.installed
    ? (v.engine === "kokoro" ? "Download Kokoro in AI Provider Settings to preview" : "Download this voice in AI Provider Settings to preview")
    : "Play a short sample";
  return <button type="button" className="btn btn-ghost shrink-0" title={title} disabled={disabled} onClick={() => run("p", async () => {
    const sample: Record<string, string> = { en: "Hi! This is how your videos will sound. Small steps, done every day, add up to big results.", ar: "العادات الصغيرة تصنع فرقاً كبيراً.", ur: "چھوٹی عادتیں بڑا فرق پیدا کرتی ہیں۔" };
    const blob = await api.post<Blob>("/voices/preview", { voice_id: voiceId, speed, text: sample[v?.lang] || sample.en });
    audio.current?.pause();
    audio.current = new Audio(URL.createObjectURL(blob));
    await audio.current.play();
  })}>{busy === "p" ? <Spinner /> : <Play className="h-4 w-4" />}Preview</button>;
}
