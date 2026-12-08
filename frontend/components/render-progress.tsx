"use client";
import { useEffect, useState } from "react";
import { Check, PenLine } from "lucide-react";

// Same steps (and order) as backend/app/services/progress.py
const STEPS = [
  { key: "script", label: "Script" },
  { key: "voice", label: "Voice" },
  { key: "drawing", label: "Drawing" },
  { key: "mixing", label: "Mixing" },
  { key: "thumbnails", label: "Thumbnails" },
  { key: "checks", label: "Final checks" },
];
const ORDER = ["queued", ...STEPS.map((s) => s.key), "done"];

function fmtDur(sec: number) {
  if (!isFinite(sec) || sec < 0) return "—";
  const m = Math.floor(sec / 60), s = Math.round(sec % 60);
  return m ? `${m}m ${String(s).padStart(2, "0")}s` : `${s}s`;
}

function useNow(ms = 1000) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), ms); return () => clearInterval(t); }, [ms]);
  return now;
}

export function progressOf(v: any) {
  const p = v?.progress || {};
  const pct = Math.max(0, Math.min(100, Number(p.pct) || 0));
  return { pct, stage: p.stage || "queued", label: p.label || (v?.status === "queued" ? "Waiting for the worker" : "Starting"), detail: p.detail, started: p.started_at, updated: p.updated_at };
}

/** Small bar for the video list. */
export function MiniProgress({ v }: { v: any }) {
  const p = progressOf(v);
  return (
    <div className="mt-1.5">
      <div className="h-1.5 w-full overflow-hidden rounded-full bg-panel2">
        <div className="progress-stripes h-full rounded-full bg-gradient-to-r from-amber-400 to-orange-500 transition-all duration-700" style={{ width: `${Math.max(3, p.pct)}%` }} />
      </div>
      <div className="mt-0.5 flex justify-between text-[11px] text-mute"><span>{p.label}…</span><span className="font-semibold text-orange-500">{Math.round(p.pct)}%</span></div>
    </div>
  );
}

/** Big live progress panel shown in place of the player while a video is being made. */
export function RenderProgress({ v }: { v: any }) {
  const now = useNow();
  const p = progressOf(v);
  const startMs = p.started ? Date.parse(p.started) : Date.parse(v.created_at);
  const elapsed = (now - startMs) / 1000;
  const left = p.pct >= 3 ? (elapsed * (100 - p.pct)) / p.pct : NaN;
  const idx = ORDER.indexOf(p.stage);
  const stale = v.status === "rendering" && p.updated && (now - Date.parse(p.updated)) / 1000 > 600;
  return (
    <div className="w-full max-w-2xl px-6 py-8 text-white">
      <div className="flex items-end justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="grid h-12 w-12 place-items-center rounded-full bg-amber-400/15"><PenLine className="pencil-scribble h-6 w-6 text-amber-300" /></div>
          <div>
            <div className="text-lg font-semibold">{v.status === "queued" && idx <= 0 ? "Waiting in line" : `${p.label}…`}</div>
            <div className="text-xs text-white/60">{p.detail || (p.stage === "drawing" ? "The pencil is sketching every scene frame by frame" : v.status === "queued" ? "The server worker picks it up in a few seconds" : "Your video is being made on the server")}</div>
          </div>
        </div>
        <div className="text-4xl font-bold tabular-nums text-amber-300">{Math.round(p.pct)}%</div>
      </div>
      <div className="mt-5 h-4 w-full overflow-hidden rounded-full bg-white/10 ring-1 ring-white/10">
        <div className="progress-stripes h-full rounded-full bg-gradient-to-r from-amber-400 via-orange-500 to-rose-500 shadow-[0_0_18px_rgba(251,146,60,.6)] transition-all duration-700" style={{ width: `${Math.max(2, p.pct)}%` }} />
      </div>
      <div className="mt-2 flex justify-between text-xs text-white/60">
        <span>Elapsed {fmtDur(elapsed)}</span>
        <span>{isFinite(left) ? `About ${fmtDur(left)} left` : "Estimating time…"}</span>
      </div>
      <ol className="mt-6 grid grid-cols-3 gap-2 sm:grid-cols-6">
        {STEPS.map((s) => {
          const i = ORDER.indexOf(s.key);
          const done = idx > i, active = idx === i;
          return (
            <li key={s.key} className={`flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-xs ${active ? "bg-amber-400/20 text-amber-200 ring-1 ring-amber-300/50" : done ? "bg-emerald-500/15 text-emerald-300" : "bg-white/5 text-white/40"}`}>
              {done ? <Check className="h-3.5 w-3.5" /> : <span className={`h-2 w-2 rounded-full ${active ? "animate-pulse bg-amber-300" : "bg-white/30"}`} />}{s.label}
            </li>
          );
        })}
      </ol>
      {stale && <div className="mt-4 rounded-lg bg-amber-500/15 p-3 text-xs text-amber-200">No progress for over 10 minutes. The worker may have stopped or the server is out of memory. On the server run: <code className="rounded bg-black/40 px-1">sudo docker logs --tail 50 factory-worker-1</code></div>}
    </div>
  );
}

/** Plain-language explanation for common failures. */
export function explainError(err?: string | null): string | null {
  if (!err) return null;
  const e = err.toLowerCase();
  if (e.includes("ollama") || e.includes("11434") || e.includes("connection refused") || e.includes("connecterror"))
    return "The AI script writer (Ollama) could not be reached or has no model yet. On the server run: sudo docker exec factory-ollama-1 ollama pull llama3.2:latest, then press Re-render.";
  if (e.includes("model") && e.includes("not found"))
    return "The AI model is not downloaded on the server. Run: sudo docker exec factory-ollama-1 ollama pull llama3.2:latest, then press Re-render.";
  if (e.includes("timed out") || e.includes("timeout"))
    return "The AI writer took too long (the server may be busy). Press Re-render to try again.";
  if (e.includes("non-duplicate topic") || e.includes("enough sections") || e.includes("whiteboard script"))
    return "The AI writer could not produce a usable script for this topic. Press Re-render, or add a topic in the AI Content Generator.";
  if (e.includes("no space") || e.includes("disk"))
    return "The server disk is full. Delete old videos in the Studio, then Re-render.";
  if (e.includes("killed") || e.includes("memory"))
    return "The server ran out of memory while rendering. Re-render when nothing else is rendering.";
  return null;
}
