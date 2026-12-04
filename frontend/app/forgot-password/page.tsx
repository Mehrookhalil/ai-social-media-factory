"use client";
import Link from "next/link";
import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowLeft, Send } from "lucide-react";
import { api } from "@/lib/api";
import { Spinner } from "@/components/ui";
import { AuthShell, Notice } from "@/components/auth";

function ForgotForm() {
  const router = useRouter();
  const params = useSearchParams();
  const [email, setEmail] = useState(params.get("email") || "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.post("/auth/forgot-password", { email: email.trim() });
      router.push(`/reset-password?email=${encodeURIComponent(email.trim())}&sent=1`);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <AuthShell title="Forgot your password?" subtitle="Enter your account email and we'll send you a 6-digit code and a link to choose a new password."
      footer={<Link href="/login" className="inline-flex items-center gap-1 font-medium text-brand hover:underline"><ArrowLeft className="h-4 w-4" />Back to sign in</Link>}>
      {error && <Notice kind="err">{error}</Notice>}
      <form onSubmit={submit} className="space-y-5">
        <div><label htmlFor="email" className="label">Email address</label>
          <input id="email" className="input" type="email" required autoComplete="email" placeholder="you@gmail.com" value={email} onChange={(e) => setEmail(e.target.value)} /></div>
        <button className="btn-primary w-full py-2.5" disabled={busy}>{busy ? <Spinner /> : <Send className="h-4 w-4" />}Send reset code</button>
      </form>
    </AuthShell>
  );
}

export default function ForgotPasswordPage() {
  return <Suspense fallback={null}><ForgotForm /></Suspense>;
}
