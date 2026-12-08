"use client";
import Link from "next/link";
import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { UserPlus } from "lucide-react";
import { api } from "@/lib/api";
import { Spinner } from "@/components/ui";
import { AuthShell, CountrySelect, Notice, PasswordInput, PasswordStrength } from "@/components/auth";

const ROLE: Record<string, string> = { owner: "Owner", admin: "Administrator", publisher: "Publisher", editor: "Editor", analyst: "Analyst" };

type Info = { workspace: string; email: string; role: string; has_account: boolean };

function InviteForm() {
  const router = useRouter();
  const token = useSearchParams().get("token") || "";
  const [info, setInfo] = useState<Info | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [f, setF] = useState({ first_name: "", last_name: "", country: "SA", password: "" });

  useEffect(() => {
    if (!token) { setError("This invitation link is incomplete. Open the link from the email again."); return; }
    api.get<Info>(`/invites/${encodeURIComponent(token)}`).then(setInfo).catch((e) => setError((e as Error).message));
  }, [token]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.post("/invites/accept", { token, ...f });
      router.replace("/");
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  if (!info) {
    return <AuthShell title="Invitation">{error ? <Notice kind="err">{error}</Notice> : <Spinner />}</AuthShell>;
  }
  return (
    <AuthShell title={`Join ${info.workspace}`}
      subtitle={<>You were invited as <b>{ROLE[info.role] || info.role}</b> with <b>{info.email}</b>.</>}
      footer={<Link href="/login" className="font-medium text-brand hover:underline">Back to sign in</Link>}>
      {error && <Notice kind="err">{error}</Notice>}
      <form onSubmit={submit} className="space-y-5">
        {info.has_account ? (
          <div><label htmlFor="pw" className="label">Your password</label>
            <PasswordInput id="pw" value={f.password} onChange={(v) => setF({ ...f, password: v })} /></div>
        ) : (
          <>
            <div className="grid gap-4 sm:grid-cols-2">
              <div><label htmlFor="fn" className="label">First name</label><input id="fn" className="input" required value={f.first_name} onChange={(e) => setF({ ...f, first_name: e.target.value })} /></div>
              <div><label htmlFor="ln" className="label">Last name</label><input id="ln" className="input" required value={f.last_name} onChange={(e) => setF({ ...f, last_name: e.target.value })} /></div>
            </div>
            <div><label htmlFor="country" className="label">Country</label><CountrySelect id="country" value={f.country} onChange={(v) => setF({ ...f, country: v })} /></div>
            <div><label htmlFor="pw" className="label">Choose a password</label>
              <PasswordInput id="pw" autoComplete="new-password" value={f.password} onChange={(v) => setF({ ...f, password: v })} />
              <PasswordStrength password={f.password} email={info.email} /></div>
          </>
        )}
        <button className="btn-primary w-full py-2.5" disabled={busy || !f.password}>{busy ? <Spinner /> : <UserPlus className="h-4 w-4" />}Accept invitation</button>
      </form>
    </AuthShell>
  );
}

export default function InvitePage() {
  return <Suspense fallback={null}><InviteForm /></Suspense>;
}
