"use client";
import Link from "next/link";
import { Suspense, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { MailCheck, RotateCw, ShieldCheck } from "lucide-react";
import { api } from "@/lib/api";
import { Spinner } from "@/components/ui";
import { AuthShell, Notice, OtpInput, useCountdown } from "@/components/auth";

function VerifyForm() {
  const router = useRouter();
  const params = useSearchParams();
  const token = params.get("token");
  const [email, setEmail] = useState(params.get("email") || "");
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [left, setLeft] = useCountdown(params.get("sent") ? 45 : 0);
  const linkTried = useRef(false);

  async function verify(body: Record<string, string>) {
    setBusy(true);
    setError(null);
    try {
      await api.post("/auth/verify-email", body);
      setDone(true);
      setTimeout(() => router.replace("/"), 1500);
    } catch (e) {
      setError((e as Error).message);
      setCode("");
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    // Verification links are confirmed by this page (not by opening the link), so mail scanners cannot use them up.
    if (token && !linkTried.current) { linkTried.current = true; verify({ token }); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  async function resend() {
    setError(null);
    try {
      const r = await api.post<{ cooldown_seconds: number }>("/auth/resend-verification", { email: email.trim() });
      setInfo(`If ${email.trim()} is waiting for verification, a new code is on its way. It can take a minute to arrive.`);
      setLeft(r.cooldown_seconds || 45);
    } catch (e) { setError((e as Error).message); }
  }

  if (done) {
    return (
      <AuthShell step={3} title="Email verified" subtitle="Your account is ready. Taking you to your dashboard…">
        <div className="flex flex-col items-center gap-4 py-6 text-emerald-600 dark:text-emerald-400">
          <div className="rounded-full bg-emerald-500/15 p-4"><ShieldCheck className="h-10 w-10" /></div>
          <Spinner />
        </div>
      </AuthShell>
    );
  }

  if (token) {
    return (
      <AuthShell title="Verifying your email" subtitle="One moment…"
        footer={<Link href="/login" className="font-medium text-brand hover:underline">Back to sign in</Link>}>
        {error ? <><Notice kind="err">{error}</Notice>
          <p className="text-sm text-mute">You can still enter the 6-digit code from your email, or ask for a new one.</p>
          <Link href={`/verify-email${email ? `?email=${encodeURIComponent(email)}` : ""}`} className="btn-primary mt-5 w-full">Enter code instead</Link></>
          : <div className="flex justify-center py-8"><Spinner className="h-8 w-8" /></div>}
      </AuthShell>
    );
  }

  return (
    <AuthShell step={2} title="Check your inbox"
      subtitle={email ? <>We sent a 6-digit code to <span className="font-medium text-ink">{email}</span>. Enter it below, or click the link in the email.</>
        : "Enter the email you signed up with and the 6-digit code we sent you."}
      footer={<>Wrong email? <Link href="/signup" className="font-medium text-brand hover:underline">Sign up again</Link> · <Link href="/login" className="font-medium text-brand hover:underline">Sign in</Link></>}>
      {params.get("from") === "login" && !error && !info && <Notice>Please confirm your email address before signing in. We just sent you a new code.</Notice>}
      {info && !error && <Notice kind="ok">{info}</Notice>}
      {error && <Notice kind="err">{error}</Notice>}
      <form onSubmit={(e) => { e.preventDefault(); verify({ email: email.trim(), code }); }} className="space-y-6">
        <div className="flex justify-center"><div className="rounded-full bg-brand/10 p-4 text-brand"><MailCheck className="h-8 w-8" /></div></div>
        {!params.get("email") && (
          <div><label htmlFor="email" className="label">Email address</label>
            <input id="email" className="input" type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} /></div>
        )}
        <OtpInput value={code} onChange={setCode} disabled={busy}
          onComplete={(c) => { if (email.trim()) verify({ email: email.trim(), code: c }); }} />
        <button className="btn-primary w-full py-2.5" disabled={busy || code.length !== 6 || !email}>{busy && <Spinner />}Verify email</button>
      </form>
      <div className="mt-6 rounded-lg bg-panel2 p-4 text-sm text-mute">
        <p>Didn&apos;t get it? Check your <b>Spam</b> or <b>Promotions</b> folder. The code expires in 30 minutes.</p>
        <button type="button" onClick={resend} disabled={left > 0 || !email} className="mt-3 inline-flex items-center gap-2 font-medium text-brand hover:underline disabled:cursor-not-allowed disabled:text-mute disabled:no-underline">
          <RotateCw className="h-4 w-4" />{left > 0 ? `Resend code in ${left}s` : "Resend code"}</button>
      </div>
    </AuthShell>
  );
}

export default function VerifyEmailPage() {
  return <Suspense fallback={null}><VerifyForm /></Suspense>;
}
