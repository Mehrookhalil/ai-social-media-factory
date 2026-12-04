"use client";
import Link from "next/link";
import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { KeyRound, RotateCw } from "lucide-react";
import { api } from "@/lib/api";
import { Spinner, useToast } from "@/components/ui";
import { AuthShell, Notice, OtpInput, PasswordInput, PasswordStrength, useCountdown } from "@/components/auth";

function ResetForm() {
  const router = useRouter();
  const params = useSearchParams();
  const toast = useToast();
  const token = params.get("token");
  const [email, setEmail] = useState(params.get("email") || "");
  const [code, setCode] = useState("");
  const [pw, setPw] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(params.get("sent") ? "If an account exists for this email, we've sent a 6-digit code. It can take a minute to arrive; check Spam too." : null);
  const [busy, setBusy] = useState(false);
  const [left, setLeft] = useCountdown(params.get("sent") ? 45 : 0);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (pw !== confirm) { setError("The two passwords do not match."); return; }
    setBusy(true);
    try {
      await api.post("/auth/reset-password", token ? { token, new_password: pw } : { email: email.trim(), code, new_password: pw });
      toast("Password changed. You're signed in.");
      router.replace("/");
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  async function resend() {
    setError(null);
    try {
      const r = await api.post<{ cooldown_seconds: number }>("/auth/forgot-password", { email: email.trim() });
      setInfo("A new code is on its way if an account exists for this email.");
      setLeft(r.cooldown_seconds || 45);
    } catch (e) { setError((e as Error).message); }
  }

  return (
    <AuthShell title="Choose a new password"
      subtitle={token ? "Enter a new password for your account." : <>Enter the 6-digit code we emailed{email ? <> to <span className="font-medium text-ink">{email}</span></> : ""}, then your new password.</>}
      footer={<Link href="/login" className="font-medium text-brand hover:underline">Back to sign in</Link>}>
      {info && !error && <Notice kind="ok">{info}</Notice>}
      {error && <Notice kind="err">{error}</Notice>}
      <form onSubmit={submit} className="space-y-5">
        {!token && (
          <>
            {!params.get("email") && (
              <div><label htmlFor="email" className="label">Email address</label>
                <input id="email" className="input" type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} /></div>
            )}
            <div><span className="label">Reset code</span><OtpInput value={code} onChange={setCode} disabled={busy} /></div>
          </>
        )}
        <div><label htmlFor="pw" className="label">New password</label>
          <PasswordInput id="pw" autoComplete="new-password" value={pw} onChange={setPw} />
          <PasswordStrength password={pw} email={email} /></div>
        <div><label htmlFor="confirm" className="label">Confirm new password</label>
          <PasswordInput id="confirm" autoComplete="new-password" value={confirm} onChange={setConfirm} />
          {confirm && confirm !== pw && <p className="mt-1 text-xs text-red-500">Passwords do not match</p>}</div>
        <button className="btn-primary w-full py-2.5" disabled={busy || (!token && code.length !== 6) || pw.length < 10}>
          {busy ? <Spinner /> : <KeyRound className="h-4 w-4" />}Save new password</button>
      </form>
      {!token && (
        <button type="button" onClick={resend} disabled={left > 0 || !email} className="mt-5 inline-flex items-center gap-2 text-sm font-medium text-brand hover:underline disabled:cursor-not-allowed disabled:text-mute disabled:no-underline">
          <RotateCw className="h-4 w-4" />{left > 0 ? `Resend code in ${left}s` : "Resend code"}</button>
      )}
    </AuthShell>
  );
}

export default function ResetPasswordPage() {
  return <Suspense fallback={null}><ResetForm /></Suspense>;
}
