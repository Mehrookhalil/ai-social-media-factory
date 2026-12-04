"use client";
import { useEffect, useState } from "react";
import { Wand2 } from "lucide-react";
import { api, fileUrl } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Card, Empty, ErrorBox, Field, PageHeader, Spinner, Toggle, useAction } from "@/components/ui";

const KIND_LABEL: Record<string, string> = { youtube: "YouTube 1280×720", vertical: "Vertical 1080×1920 (Shorts/TikTok/Reels cover)", square: "Square 1080×1080" };

export default function ThumbnailsPage() {
  const videos = useApi<any[]>("/videos?status=held,ready,scheduled,published&limit=200");
  const meta = useApi<{ templates: string[]; kinds: Record<string, number[]> }>("/thumbnails/templates").data;
  const [vid, setVid] = useState("");
  useEffect(() => {
    const q = new URLSearchParams(window.location.search).get("video");
    if (q) setVid(q);
    else if (!vid && videos.data?.length) setVid(videos.data[0].id);
  }, [videos.data]); // eslint-disable-line react-hooks/exhaustive-deps
  const detail = useApi<any>(vid ? `/videos/${vid}` : null);
  const { busy, run } = useAction();
  const [form, setForm] = useState<any>({ kind: "youtube", template: "bold", text: "", use_background: true, primary_color: "", accent_color: "" });
  useEffect(() => {
    const v = detail.data;
    if (!v) return;
    const t = v.thumbnails.find((x: any) => x.kind === form.kind);
    setForm((f: any) => ({ ...f, template: t?.template || f.template, text: t?.params?.text || v.title?.slice(0, 60) || "" }));
  }, [detail.data, form.kind]);

  const gen = async () => {
    const body = { kind: form.kind, template: form.template, text: form.text, use_background: form.use_background,
      primary_color: form.primary_color || null, accent_color: form.accent_color || null };
    if (await run("g", () => api.post(`/videos/${vid}/thumbnails`, body), "Thumbnail updated")) detail.reload();
  };

  return (
    <>
      <PageHeader title="Thumbnail Generator" subtitle="Thumbnails are rendered locally with Pillow from your brand colors, logo and a clean frame of the video." />
      <ErrorBox error={videos.error || detail.error} />
      {!videos.data?.length ? (videos.loading ? <Spinner /> : <Empty>No rendered videos yet.</Empty>) : (
        <div className="grid gap-6 lg:grid-cols-[360px_1fr]">
          <Card title="Edit">
            <div className="space-y-3">
              <Field label="Video"><select className="input" value={vid} onChange={(e) => setVid(e.target.value)}>{videos.data.map((v) => <option key={v.id} value={v.id}>{v.title || v.id.slice(0, 8)} · {v.channel_name}</option>)}</select></Field>
              <Field label="Size"><select className="input" value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>{Object.keys(meta?.kinds || KIND_LABEL).map((k) => <option key={k} value={k}>{KIND_LABEL[k] || k}</option>)}</select></Field>
              <Field label="Template">
                <div className="grid grid-cols-2 gap-2">{(meta?.templates || []).map((t) => <button key={t} className={`btn ${form.template === t ? "btn-primary" : "btn-ghost"}`} onClick={() => setForm({ ...form, template: t })}>{t}</button>)}</div>
              </Field>
              <Field label="Headline text" hint="Short and punchy works best (max 90 characters)."><input className="input" maxLength={90} value={form.text} onChange={(e) => setForm({ ...form, text: e.target.value })} /></Field>
              <Toggle checked={form.use_background} onChange={(v) => setForm({ ...form, use_background: v })} label="Use a frame from the video as background" />
              <div className="grid grid-cols-2 gap-2">
                <Field label="Primary color (optional)"><input className="input" placeholder="#6D28D9" value={form.primary_color} onChange={(e) => setForm({ ...form, primary_color: e.target.value })} /></Field>
                <Field label="Accent color (optional)"><input className="input" placeholder="#FACC15" value={form.accent_color} onChange={(e) => setForm({ ...form, accent_color: e.target.value })} /></Field>
              </div>
              <button className="btn btn-primary w-full justify-center" disabled={!vid || !form.text || busy === "g"} onClick={gen}>{busy === "g" ? <Spinner /> : <Wand2 className="h-4 w-4" />}Render thumbnail</button>
            </div>
          </Card>
          <Card title="Preview">
            {detail.loading && !detail.data ? <Spinner /> : !detail.data?.thumbnails?.length ? <Empty>This video has no thumbnails yet. Render one on the left.</Empty> : (
              <div className="flex flex-wrap items-end gap-6">
                {detail.data.thumbnails.map((t: any) => (
                  <figure key={t.id} className={`text-center text-xs text-mute ${t.kind === form.kind ? "ring-2 ring-brand rounded-lg p-1" : ""}`}>
                    <img src={`${fileUrl(t.file_path)}?v=${encodeURIComponent(t.created_at || t.id)}`} alt={t.kind} className={`rounded ${t.kind === "youtube" ? "w-[420px]" : t.kind === "square" ? "w-[260px]" : "w-[200px]"}`} />
                    <figcaption className="mt-1">{KIND_LABEL[t.kind] || t.kind} · {t.template} · <a className="underline" href={fileUrl(t.file_path)} download>download</a></figcaption>
                  </figure>
                ))}
              </div>
            )}
          </Card>
        </div>
      )}
    </>
  );
}
