"use client";
import Link from "next/link";
import { ClipboardEvent, KeyboardEvent, ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { CalendarClock, Check, CheckCircle2, Clapperboard, Eye, EyeOff, Factory, FileText, Lightbulb, Lock, Mic, Send, ShieldCheck, Sparkles, XCircle } from "lucide-react";
import { BRAND_PATHS } from "@/lib/brand-icons";
import { countries } from "@/lib/countries";

export type Brand = "youtube" | "facebook" | "instagram" | "tiktok";
const BRANDS: { id: Brand; name: string; tile: string }[] = [
  { id: "youtube", name: "YouTube", tile: "bg-[#FF0000]" },
  { id: "facebook", name: "Facebook", tile: "bg-[#0866FF]" },
  { id: "instagram", name: "Instagram", tile: "bg-[radial-gradient(circle_at_30%_107%,#fdf497_0%,#fd5949_45%,#d6249f_60%,#285AEB_90%)]" },
  { id: "tiktok", name: "TikTok", tile: "bg-black ring-1 ring-white/20" },
];

export function BrandIcon({ brand, className = "h-5 w-5" }: { brand: Brand; className?: string }) {
  return <svg viewBox="0 0 24 24" className={className} fill="currentColor" aria-hidden="true"><path d={BRAND_PATHS[brand]} /></svg>;
}

export function BrandTile({ brand, size = "md" }: { brand: Brand; size?: "sm" | "md" | "lg" }) {
  const b = BRANDS.find((x) => x.id === brand)!;
  const box = size === "lg" ? "h-14 w-14 rounded-2xl" : size === "sm" ? "h-8 w-8 rounded-lg" : "h-11 w-11 rounded-xl";
  const icon = size === "lg" ? "h-7 w-7" : size === "sm" ? "h-4 w-4" : "h-5 w-5";
  return <span title={b.name} className={`inline-flex shrink-0 items-center justify-center text-white shadow-lg shadow-black/20 ${box} ${b.tile}`}><BrandIcon brand={brand} className={icon} /></span>;
}

/** "Works with" row of platform logos (shown under every form, and the only brand strip on phones). */
export function WorksWith() {
  return (
    <div className="mt-8 border-t border-line pt-6">
      <p className="mb-3 text-center text-xs font-medium uppercase tracking-wider text-mute">Publish automatically to</p>
      <div className="flex items-center justify-center gap-3">
        {BRANDS.map((b) => (
          <span key={b.id} className="flex items-center gap-1.5 rounded-full border border-line bg-panel px-2.5 py-1 text-xs font-medium">
            <BrandTile brand={b.id} size="sm" /><span className="hidden pr-1 sm:inline">{b.name}</span>
          </span>
        ))}
      </div>
    </div>
  );
}

const PIPELINE: [typeof Lightbulb, string, string][] = [
  [Lightbulb, "Idea", "Trending topics"], [FileText, "Script", "Written by AI"], [Mic, "Voice", "Natural narration"],
  [Clapperboard, "Video", "Rendered & captioned"], [Send, "Publish", "On your schedule"],
];

function PipelineCard() {
  return (
    <div className="relative rounded-2xl border border-white/15 bg-white/10 p-5 shadow-2xl backdrop-blur-md">
      <div className="mb-4 flex items-center justify-between">
        <span className="text-sm font-semibold">Today&apos;s automation</span>
        <span className="flex items-center gap-2 rounded-full bg-emerald-400/20 px-2.5 py-1 text-xs font-medium text-emerald-100">
          <span className="relative flex h-2 w-2"><span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-300 opacity-75" /><span className="relative inline-flex h-2 w-2 rounded-full bg-emerald-300" /></span>Running
        </span>
      </div>
      <ol className="flex items-start justify-between">
        {PIPELINE.map(([Icon, title, desc], i) => (
          <li key={title} className="relative flex flex-1 flex-col items-center text-center">
            {i > 0 && <span className="absolute right-1/2 top-5 -z-0 h-0.5 w-full bg-gradient-to-r from-white/20 to-white/50" />}
            <span className="relative z-10 flex h-10 w-10 items-center justify-center rounded-xl bg-white text-violet-700 shadow-md"><Icon className="h-5 w-5" /></span>
            <span className="mt-2 text-xs font-semibold">{title}</span>
            <span className="mt-0.5 hidden text-[10px] leading-tight text-white/70 xl:block">{desc}</span>
          </li>
        ))}
      </ol>
      <div className="mt-5 space-y-2">
        {([["youtube", "Finance tips: pay yourself first", "Published", "bg-emerald-400/20 text-emerald-100"],
          ["instagram", "5 habits for better sleep (Reel)", "Scheduled 6:00 PM", "bg-sky-400/20 text-sky-100"],
          ["tiktok", "Budget hacks in 30 seconds", "Rendering", "bg-amber-400/20 text-amber-100"]] as [Brand, string, string, string][]).map(([b, t, st, cls]) => (
          <div key={t} className="flex items-center gap-3 rounded-xl bg-black/15 px-3 py-2">
            <BrandTile brand={b} size="sm" />
            <span className="min-w-0 flex-1 truncate text-xs">{t}</span>
            <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${cls}`}>{st}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

/** Two-column layout used by every sign-in / sign-up page. */
export function AuthShell({ title, subtitle, children, footer, step }: { title: string; subtitle?: ReactNode; children: ReactNode; footer?: ReactNode; step?: 1 | 2 | 3 }) {
  return (
    <div className="flex min-h-screen">
      <aside className="relative hidden w-[46%] max-w-2xl flex-col justify-between overflow-hidden bg-gradient-to-br from-violet-700 via-indigo-700 to-slate-900 p-10 text-white lg:flex">
        <div className="pointer-events-none absolute inset-0 opacity-[0.07] [background-image:linear-gradient(white_1px,transparent_1px),linear-gradient(90deg,white_1px,transparent_1px)] [background-size:32px_32px]" />
        <div className="pointer-events-none absolute -right-24 -top-24 h-80 w-80 rounded-full bg-fuchsia-400/25 blur-3xl" />
        <div className="pointer-events-none absolute -bottom-32 -left-20 h-96 w-96 rounded-full bg-sky-400/20 blur-3xl" />
        <Link href="/login" className="relative flex items-center gap-3">
          <div className="rounded-xl bg-white p-2 text-violet-700 shadow-lg"><Factory className="h-6 w-6" /></div>
          <div><span className="block text-lg font-bold leading-tight">AI Social Media Factory</span>
            <span className="block text-xs text-white/70">Content automation platform</span></div>
        </Link>
        <div className="relative mx-auto w-full max-w-lg space-y-7 py-8">
          <div>
            <h2 className="text-[2rem] font-bold leading-tight">Your content factory,<br />running on autopilot.</h2>
            <p className="mt-3 text-sm leading-relaxed text-white/75">From trending idea to published video on every channel. Scripts, voice-over, editing, thumbnails and scheduling, all automated.</p>
          </div>
          <div className="relative">
            <div className="absolute -left-5 -top-5 z-10 animate-float" style={{ animationDelay: "0s" }}><BrandTile brand="youtube" /></div>
            <div className="absolute -right-4 top-10 z-10 animate-float" style={{ animationDelay: "1.2s" }}><BrandTile brand="instagram" /></div>
            <div className="absolute -bottom-5 -right-3 z-10 animate-float" style={{ animationDelay: "2.4s" }}><BrandTile brand="tiktok" /></div>
            <div className="absolute -bottom-6 left-10 z-10 animate-float" style={{ animationDelay: "3.6s" }}><BrandTile brand="facebook" /></div>
            <PipelineCard />
          </div>
          <ul className="grid grid-cols-3 gap-3 pt-3 text-center">
            {([[Sparkles, "AI scripts & voices"], [CalendarClock, "Auto-scheduling"], [ShieldCheck, "Verified accounts"]] as [typeof Sparkles, string][]).map(([I, t]) => (
              <li key={t} className="rounded-xl bg-white/10 px-2 py-3 text-xs text-white/85"><I className="mx-auto mb-1.5 h-4 w-4" />{t}</li>
            ))}
          </ul>
        </div>
        <div className="relative flex items-center justify-between text-xs text-white/60">
          <span>© {new Date().getFullYear()} AI Social Media Factory</span>
          <span className="flex items-center gap-1.5"><Lock className="h-3.5 w-3.5" />Encrypted · Email-verified sign-up</span>
        </div>
      </aside>
      <main className="flex flex-1 items-center justify-center bg-[radial-gradient(ellipse_at_top,rgb(var(--brand)/0.08),transparent_60%)] px-4 py-10 sm:px-8">
        <div className="w-full max-w-md">
          <div className="mb-8 flex items-center gap-3 lg:hidden">
            <div className="rounded-xl bg-brand p-2 text-white"><Factory className="h-6 w-6" /></div>
            <span className="text-lg font-semibold">AI Social Media Factory</span>
          </div>
          {step && <Stepper step={step} />}
          <h1 className="text-2xl font-bold tracking-tight sm:text-[1.7rem]">{title}</h1>
          {subtitle && <p className="mt-2 text-sm text-mute">{subtitle}</p>}
          <div className="mt-7">{children}</div>
          {footer && <div className="mt-7 text-center text-sm text-mute">{footer}</div>}
          <WorksWith />
        </div>
      </main>
    </div>
  );
}

function Stepper({ step }: { step: 1 | 2 | 3 }) {
  const steps = ["Your details", "Verify email", "Start creating"];
  return (
    <ol className="mb-7 flex items-center gap-2">
      {steps.map((label, i) => {
        const n = i + 1, done = n < step, current = n === step;
        return (
          <li key={label} className="flex flex-1 items-center gap-2">
            <span className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${done ? "bg-emerald-500 text-white" : current ? "bg-brand text-white ring-4 ring-brand/20" : "bg-panel2 text-mute"}`}>
              {done ? <Check className="h-4 w-4" /> : n}</span>
            <span className={`hidden text-xs font-medium sm:block ${current ? "text-ink" : "text-mute"}`}>{label}</span>
            {n < 3 && <span className={`h-px flex-1 ${done ? "bg-emerald-500" : "bg-line"}`} />}
          </li>
        );
      })}
    </ol>
  );
}

export function Notice({ kind = "info", children }: { kind?: "info" | "ok" | "err"; children: ReactNode }) {
  const cls = kind === "err" ? "border-red-500/40 bg-red-500/10 text-red-600 dark:text-red-300"
    : kind === "ok" ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
    : "border-brand/30 bg-brand/10 text-ink";
  return <div role={kind === "err" ? "alert" : "status"} className={`mb-5 rounded-lg border p-3 text-sm ${cls}`}>{children}</div>;
}

export function PasswordInput({ value, onChange, autoComplete = "current-password", id, placeholder }: { value: string; onChange: (v: string) => void; autoComplete?: string; id?: string; placeholder?: string }) {
  const [show, setShow] = useState(false);
  return (
    <div className="relative">
      <input id={id} className="input pr-10" type={show ? "text" : "password"} required autoComplete={autoComplete} placeholder={placeholder}
        value={value} onChange={(e) => onChange(e.target.value)} maxLength={200} />
      <button type="button" onClick={() => setShow(!show)} aria-label={show ? "Hide password" : "Show password"}
        className="absolute inset-y-0 right-0 flex items-center px-3 text-mute hover:text-ink">
        {show ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
      </button>
    </div>
  );
}

export function passwordChecks(pw: string, email = "") {
  return [
    { ok: pw.length >= 10, label: "At least 10 characters" },
    { ok: /[a-z]/.test(pw) && /[A-Z]/.test(pw), label: "Upper and lower case letters" },
    { ok: /\d/.test(pw) || /[^A-Za-z0-9]/.test(pw), label: "A number or symbol" },
    { ok: !email || pw.toLowerCase() !== email.toLowerCase(), label: "Not your email address" },
  ];
}

export function PasswordStrength({ password, email }: { password: string; email?: string }) {
  const checks = passwordChecks(password, email);
  const score = password ? checks.filter((c) => c.ok).length + (password.length >= 14 ? 1 : 0) : 0;
  const level = score <= 2 ? ["Weak", "bg-red-500", "w-1/4"] : score === 3 ? ["Fair", "bg-amber-500", "w-2/4"]
    : score === 4 ? ["Good", "bg-sky-500", "w-3/4"] : ["Strong", "bg-emerald-500", "w-full"];
  if (!password) return null;
  return (
    <div className="mt-2 space-y-2">
      <div className="flex items-center gap-3">
        <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-line"><div className={`h-full rounded-full transition-all ${level[1]} ${level[2]}`} /></div>
        <span className="w-12 text-right text-xs text-mute">{level[0]}</span>
      </div>
      <ul className="grid grid-cols-2 gap-x-3 gap-y-1">
        {checks.map((c) => (
          <li key={c.label} className={`flex items-center gap-1.5 text-xs ${c.ok ? "text-emerald-600 dark:text-emerald-400" : "text-mute"}`}>
            {c.ok ? <CheckCircle2 className="h-3.5 w-3.5" /> : <XCircle className="h-3.5 w-3.5" />}{c.label}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Six single-digit boxes; supports typing, backspace, arrows and pasting the whole code. */
export function OtpInput({ value, onChange, onComplete, disabled }: { value: string; onChange: (v: string) => void; onComplete?: (v: string) => void; disabled?: boolean }) {
  const refs = useRef<(HTMLInputElement | null)[]>([]);
  const digits = Array.from({ length: 6 }, (_, i) => value[i] || "");
  useEffect(() => { refs.current[0]?.focus(); }, []);

  function set(next: string) {
    const v = next.replace(/\D/g, "").slice(0, 6);
    onChange(v);
    if (v.length === 6) onComplete?.(v);
    refs.current[Math.min(v.length, 5)]?.focus();
  }
  function onKey(i: number, e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Backspace") {
      e.preventDefault();
      const arr = digits.slice();
      if (arr[i]) { arr[i] = ""; } else if (i > 0) { arr[i - 1] = ""; refs.current[i - 1]?.focus(); }
      onChange(arr.join("").slice(0, 6));
    } else if (e.key === "ArrowLeft" && i > 0) refs.current[i - 1]?.focus();
    else if (e.key === "ArrowRight" && i < 5) refs.current[i + 1]?.focus();
  }
  function onPaste(e: ClipboardEvent<HTMLInputElement>) {
    e.preventDefault();
    set(e.clipboardData.getData("text"));
  }
  return (
    <div className="flex justify-between gap-2" dir="ltr">
      {digits.map((d, i) => (
        <input key={i} ref={(el) => { refs.current[i] = el; }} value={d} disabled={disabled} inputMode="numeric" pattern="[0-9]*"
          autoComplete={i === 0 ? "one-time-code" : "off"} aria-label={`Digit ${i + 1}`} maxLength={i === 0 ? 6 : 1}
          onPaste={onPaste} onKeyDown={(e) => onKey(i, e)}
          onChange={(e) => {
            const ch = e.target.value.replace(/\D/g, "");
            if (ch.length > 1) { set(ch); return; }  // autofill puts all 6 digits in the first box
            const arr = digits.slice(); arr[i] = ch; const v = arr.join("");
            onChange(v.slice(0, 6));
            if (ch && i < 5) refs.current[i + 1]?.focus();
            if (v.length === 6) onComplete?.(v);
          }}
          className="h-14 w-12 rounded-xl border border-line bg-panel2 text-center text-2xl font-semibold outline-none transition focus:border-brand focus:ring-2 focus:ring-brand/20 disabled:opacity-60 sm:w-14" />
      ))}
    </div>
  );
}

export function CountrySelect({ value, onChange, id }: { value: string; onChange: (v: string) => void; id?: string }) {
  const list = useMemo(() => countries(), []);
  return (
    <select id={id} className="input" required value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="" disabled>Select your country</option>
      {list.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
    </select>
  );
}

/** Seconds left before "Resend" is allowed again. */
export function useCountdown(initial = 0) {
  const [left, setLeft] = useState(initial);
  useEffect(() => {
    if (left <= 0) return;
    const t = setTimeout(() => setLeft(left - 1), 1000);
    return () => clearTimeout(t);
  }, [left]);
  return [left, setLeft] as const;
}

/** If this browser already has a session, say so plainly instead of silently showing a form. */
export function useSignedIn() {
  const [me, setMe] = useState<{ email: string; full_name?: string } | null | undefined>(undefined);
  useEffect(() => {
    import("@/lib/api").then(({ api }) => api.get("/auth/me").then(setMe).catch(() => setMe(null)));
  }, []);
  return me;
}

export function SignedInPanel({ me }: { me: { email: string; full_name?: string } }) {
  const [busy, setBusy] = useState(false);
  return (
    <div className="space-y-4">
      <Notice>This browser is already signed in as <b>{me.email}</b>. To try another account, sign out first.</Notice>
      <div className="grid grid-cols-2 gap-3">
        <Link href="/" className="btn-primary py-2.5">Go to dashboard</Link>
        <button type="button" className="btn-ghost py-2.5" disabled={busy} onClick={async () => {
          setBusy(true);
          const { api } = await import("@/lib/api");
          await api.post("/auth/logout").catch(() => {});
          window.location.reload();
        }}>Sign out</button>
      </div>
    </div>
  );
}
