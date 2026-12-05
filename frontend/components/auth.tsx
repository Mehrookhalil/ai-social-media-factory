"use client";
import Link from "next/link";
import { ClipboardEvent, KeyboardEvent, ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { CheckCircle2, Eye, EyeOff, Factory, ShieldCheck, Sparkles, Tv, XCircle } from "lucide-react";
import { countries } from "@/lib/countries";

/** Two-column layout used by every sign-in / sign-up page. */
export function AuthShell({ title, subtitle, children, footer }: { title: string; subtitle?: ReactNode; children: ReactNode; footer?: ReactNode }) {
  return (
    <div className="flex min-h-screen">
      <aside className="relative hidden w-[44%] max-w-xl flex-col justify-between overflow-hidden bg-gradient-to-br from-violet-700 via-indigo-700 to-indigo-900 p-10 text-white lg:flex">
        <div className="pointer-events-none absolute -right-24 -top-24 h-80 w-80 rounded-full bg-white/10 blur-3xl" />
        <div className="pointer-events-none absolute -bottom-32 -left-20 h-96 w-96 rounded-full bg-fuchsia-400/20 blur-3xl" />
        <Link href="/login" className="relative flex items-center gap-3">
          <div className="rounded-xl bg-white/15 p-2 backdrop-blur"><Factory className="h-6 w-6" /></div>
          <span className="text-lg font-semibold">AI Social Media Factory</span>
        </Link>
        <div className="relative space-y-8">
          <h2 className="text-3xl font-bold leading-tight">Plan, produce and publish videos for every channel, from one place.</h2>
          <ul className="space-y-4 text-sm text-white/85">
            {[[Sparkles, "AI scripts, natural voices and automatic video rendering"],
              [Tv, "YouTube, Facebook, Instagram and TikTok in one calendar"],
              [ShieldCheck, "Your own private workspace, protected by email verification"]].map(([Icon, text], i) => {
              const I = Icon as typeof Sparkles;
              return <li key={i} className="flex items-start gap-3"><span className="rounded-lg bg-white/15 p-1.5"><I className="h-4 w-4" /></span><span className="pt-1">{text as string}</span></li>;
            })}
          </ul>
        </div>
        <p className="relative text-xs text-white/60">© {new Date().getFullYear()} AI Social Media Factory</p>
      </aside>
      <main className="flex flex-1 items-center justify-center px-4 py-10 sm:px-8">
        <div className="w-full max-w-md">
          <div className="mb-8 flex items-center gap-3 lg:hidden">
            <div className="rounded-xl bg-brand p-2 text-white"><Factory className="h-6 w-6" /></div>
            <span className="text-lg font-semibold">AI Social Media Factory</span>
          </div>
          <h1 className="text-2xl font-bold tracking-tight">{title}</h1>
          {subtitle && <p className="mt-2 text-sm text-mute">{subtitle}</p>}
          <div className="mt-8">{children}</div>
          {footer && <div className="mt-8 text-center text-sm text-mute">{footer}</div>}
        </div>
      </main>
    </div>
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
      {list.map((c) => <option key={c.code} value={c.code}>{c.flag}  {c.name}</option>)}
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
