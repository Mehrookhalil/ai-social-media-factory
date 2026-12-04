"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Factory } from "lucide-react";
import { api } from "@/lib/api";
import { ErrorBox, Field, Spinner } from "@/components/ui";

export default function LoginPage() {
  const router = useRouter();
  const [status, setStatus] = useState<{ first_run: boolean; registration_open: boolean } | null>(null);
  const [mode, setMode] = useState<"login" | "register">("login");
  const [form, setForm] = useState({ email: "", password: "", full_name: "", organization: "My Factory" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.get("/auth/status").then((s) => { setStatus(s); if (s.first_run) setMode("register"); }).catch((e) => setError(e.message));
  }, []);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mode === "register") await api.post("/auth/register", form);
      else await api.post("/auth/login", { email: form.email, password: form.password });
      router.replace("/");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <form onSubmit={submit} className="card w-full max-w-md space-y-4">
        <div className="flex items-center gap-3">
          <div className="rounded-xl bg-brand p-2 text-white"><Factory className="h-6 w-6" /></div>
          <div>
            <h1 className="text-xl font-bold">AI Social Media Factory</h1>
            <p className="text-sm text-mute">{mode === "register" ? (status?.first_run ? "Create the administrator account" : "Create an account") : "Sign in"}</p>
          </div>
        </div>
        <ErrorBox error={error} />
        {mode === "register" && (
          <>
            <Field label="Your name"><input className="input" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></Field>
            <Field label="Organization / workspace name"><input className="input" required value={form.organization} onChange={(e) => setForm({ ...form, organization: e.target.value })} /></Field>
          </>
        )}
        <Field label="Email"><input className="input" type="email" required autoComplete="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
        <Field label="Password" hint={mode === "register" ? "At least 10 characters" : undefined}>
          <input className="input" type="password" required minLength={mode === "register" ? 10 : 1} autoComplete={mode === "register" ? "new-password" : "current-password"} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
        </Field>
        <button className="btn-primary w-full" disabled={busy}>{busy && <Spinner />}{mode === "register" ? "Create account" : "Sign in"}</button>
        {status?.registration_open && !status.first_run && (
          <button type="button" className="w-full text-center text-sm text-mute hover:text-ink" onClick={() => setMode(mode === "login" ? "register" : "login")}>
            {mode === "login" ? "Need an account? Register" : "Have an account? Sign in"}
          </button>
        )}
      </form>
    </div>
  );
}
