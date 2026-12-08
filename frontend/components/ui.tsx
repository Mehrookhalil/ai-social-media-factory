"use client";
import { createContext, ReactNode, useCallback, useContext, useState } from "react";
import { Loader2, X } from "lucide-react";

export function Card({ title, actions, children, className = "" }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          {title && <h2 className="text-base font-semibold">{title}</h2>}
          {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-mute">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

export function Stat({ label, value, hint, icon }: { label: string; value: ReactNode; hint?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="card flex items-start justify-between p-4">
      <div>
        <div className="text-xs font-medium uppercase tracking-wide text-mute">{label}</div>
        <div className="mt-1 text-2xl font-bold">{value}</div>
        {hint && <div className="mt-1 text-xs text-mute">{hint}</div>}
      </div>
      {icon && <div className="rounded-lg bg-brand/10 p-2 text-brand">{icon}</div>}
    </div>
  );
}

const BADGE: Record<string, string> = {
  green: "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400",
  red: "bg-red-500/15 text-red-600 dark:text-red-400",
  amber: "bg-amber-500/15 text-amber-700 dark:text-amber-400",
  blue: "bg-sky-500/15 text-sky-700 dark:text-sky-400",
  gray: "bg-slate-500/15 text-slate-600 dark:text-slate-300",
  purple: "bg-violet-500/15 text-violet-700 dark:text-violet-300",
};
const STATUS_COLOR: Record<string, string> = {
  published: "green", connected: "green", approved: "green", ready: "green", done: "green", passed: "green",
  failed: "red", error: "red", revoked: "red", rejected: "red", expired: "red",
  held: "amber", needs_review: "amber", awaiting_manual: "amber", warning: "amber", awaiting_user: "amber",
  expiring: "amber", action_required: "amber", disconnected: "gray",
  scheduled: "blue", processing: "blue", rendering: "blue", running: "blue", queued: "gray", new: "purple",
  cancelled: "gray", draft: "gray", used: "gray",
};
export function Badge({ children, color }: { children: ReactNode; color?: string }) {
  const c = color || STATUS_COLOR[String(children)] || "gray";
  return <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ${BADGE[c]}`}>{String(children).replace(/_/g, " ")}</span>;
}

const VOICE_ENGINE: Record<string, [string, string]> = {
  kokoro: ["green", "Natural voice (Kokoro)"],
  piper: ["blue", "Neural voice (Piper)"],
  espeak: ["red", "Robotic voice (eSpeak)"],
};

/** Which engine narrated a video, so a fallback to the robotic voice is always visible. */
export function VoiceBadge({ voice }: { voice?: { engine?: string; voice_id?: string; fallback_reason?: string | null } }) {
  if (!voice?.engine) return null;
  const [color, label] = VOICE_ENGINE[voice.engine] || ["gray", voice.engine];
  const tip = [voice.voice_id, voice.fallback_reason].filter(Boolean).join(" · ");
  return <span title={tip} className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ${BADGE[color]}`}>
    {label}{voice.fallback_reason ? " · fallback" : ""}</span>;
}

export function Spinner({ className = "" }: { className?: string }) {
  return <Loader2 className={`h-4 w-4 animate-spin ${className}`} />;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="rounded-lg border border-dashed border-line p-8 text-center text-sm text-mute">{children}</div>;
}

export function ErrorBox({ error }: { error?: string | null }) {
  if (!error) return null;
  return <div className="mb-4 rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-sm text-red-600 dark:text-red-300">{error}</div>;
}

export function Modal({ open, onClose, title, children, wide = false }: { open: boolean; onClose: () => void; title: string; children: ReactNode; wide?: boolean }) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/50 p-4 pt-16" onClick={onClose}>
      <div className={`card w-full ${wide ? "max-w-4xl" : "max-w-lg"}`} onClick={(e) => e.stopPropagation()}>
        <div className="mb-4 flex items-center justify-between">
          <h3 className="text-lg font-semibold">{title}</h3>
          <button className="rounded p-1 hover:bg-panel2" onClick={onClose} aria-label="Close"><X className="h-4 w-4" /></button>
        </div>
        {children}
      </div>
    </div>
  );
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: ReactNode }) {
  return (
    <label className="block">
      <span className="label">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-mute">{hint}</span>}
    </label>
  );
}

export function Toggle({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label?: string }) {
  return (
    <button type="button" onClick={() => onChange(!checked)} className="inline-flex items-center gap-2 text-sm">
      <span className={`relative h-5 w-9 rounded-full transition ${checked ? "bg-brand" : "bg-line"}`}>
        <span className={`absolute top-0.5 h-4 w-4 rounded-full bg-white transition ${checked ? "left-4" : "left-0.5"}`} />
      </span>
      {label}
    </button>
  );
}

type ToastT = { id: number; text: string; kind: "ok" | "err" };
const ToastCtx = createContext<(text: string, kind?: "ok" | "err") => void>(() => {});
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastT[]>([]);
  const push = useCallback((text: string, kind: "ok" | "err" = "ok") => {
    const id = Date.now() + Math.random();
    setItems((x) => [...x, { id, text, kind }]);
    setTimeout(() => setItems((x) => x.filter((t) => t.id !== id)), 5000);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="fixed bottom-4 right-4 z-[60] flex max-w-sm flex-col gap-2">
        {items.map((t) => (
          <div key={t.id} className={`rounded-lg px-4 py-3 text-sm text-white shadow-lg ${t.kind === "ok" ? "bg-emerald-600" : "bg-red-600"}`}>{t.text}</div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}
export const useToast = () => useContext(ToastCtx);

/** Wraps an async action with busy state + toast feedback. */
export function useAction() {
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const run = useCallback(async (key: string, fn: () => Promise<unknown>, ok?: string) => {
    setBusy(key);
    try {
      await fn();
      if (ok) toast(ok);
      return true;
    } catch (e) {
      toast((e as Error).message, "err");
      return false;
    } finally {
      setBusy(null);
    }
  }, [toast]);
  return { busy, run };
}
