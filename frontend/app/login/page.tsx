"use client";
import Link from "next/link";
import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowRight } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { Spinner } from "@/components/ui";
import { AuthShell, Notice, PasswordInput, SignedInPanel, useSignedIn } from "@/components/auth";

type Status = { first_run: boolean; registration_open: boolean; email_ready: boolean };

function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const [status, setStatus] = useState<Status | null>(null);
  const [email, setEmail] = useState(params.get("email") || "");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const signedIn = useSignedIn();

  useEffect(() => {
    api.get<Status>("/auth/status").then((s) => {
      if (s.first_run) router.replace("/signup");
      else setStatus(s);
    }).catch((e) => setError(e.message));
  }, [router]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.post("/auth/login", { email: email.trim(), password });
      router.replace("/");
    } catch (err) {
      const ae = err as ApiError;
      if (ae.code === "email_not_verified") {
        router.push(`/verify-email?email=${encodeURIComponent(ae.data?.email || email.trim())}&sent=1&from=login`);
        return;
      }
      setError(ae.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell title="Welcome back" subtitle="Sign in to your workspace to continue."
      footer={status?.registration_open && <>New here? <Link href="/signup" className="font-medium text-brand hover:underline">Create an account</Link></>}>
      {params.get("reset") && <Notice kind="ok">Your password was changed. Sign in with your new password.</Notice>}
      {error && <Notice kind="err">{error}</Notice>}
      {signedIn ? <SignedInPanel me={signedIn} /> : signedIn === null && <form onSubmit={submit} className="space-y-5">
        <div>
          <label htmlFor="email" className="label">Email address</label>
          <input id="email" className="input" type="email" required autoComplete="email" placeholder="you@gmail.com"
            value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div>
          <div className="mb-1 flex items-center justify-between">
            <label htmlFor="password" className="label mb-0">Password</label>
            <Link href={`/forgot-password${email ? `?email=${encodeURIComponent(email.trim())}` : ""}`} className="text-xs font-medium text-brand hover:underline">Forgot password?</Link>
          </div>
          <PasswordInput id="password" value={password} onChange={setPassword} />
        </div>
        <button className="btn-primary w-full py-2.5" disabled={busy}>{busy ? <Spinner /> : <ArrowRight className="h-4 w-4" />}Sign in</button>
      </form>}
    </AuthShell>
  );
}

export default function LoginPage() {
  return <Suspense fallback={null}><LoginForm /></Suspense>;
}
