"use client";
import Link from "next/link";
import { Suspense, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Building2, Mail, User, UserPlus } from "lucide-react";
import { api } from "@/lib/api";
import { guessCountry } from "@/lib/countries";
import { Spinner } from "@/components/ui";
import { AuthShell, CountrySelect, Notice, PasswordInput, PasswordStrength, SignedInPanel, useSignedIn } from "@/components/auth";

type Status = { first_run: boolean; registration_open: boolean; email_ready: boolean; verification_required: boolean };

function SignupForm() {
  const router = useRouter();
  const [status, setStatus] = useState<Status | null>(null);
  const [f, setF] = useState({ first_name: "", last_name: "", account_type: "individual" as "individual" | "company",
    company_name: "", country: "", email: "", password: "", confirm: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (v: string) => setF((x) => ({ ...x, [k]: v }));
  const signedIn = useSignedIn();
  const loadStatus = () => api.get<Status>("/auth/status").then(setStatus).catch((e) => setError(e.message));

  useEffect(() => {
    loadStatus();
    setF((x) => ({ ...x, country: x.country || guessCountry() }));
  }, []);

  const needsEmailSetup = !!status && status.first_run && status.verification_required && !status.email_ready;
  const unavailable = status && (!status.registration_open
    ? "Sign-up is closed on this installation. Ask the administrator to create an account for you."
    : !status.first_run && status.verification_required && !status.email_ready
      ? "EMAIL_NOT_READY" : null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (f.password !== f.confirm) { setError("The two passwords do not match."); return; }
    setBusy(true);
    try {
      const { confirm: _c, ...body } = f;
      const r = await api.post<{ verification_required: boolean; email: string }>("/auth/register",
        { ...body, email: f.email.trim(), company_name: f.account_type === "company" ? f.company_name : "" });
      router.replace(r.verification_required ? `/verify-email?email=${encodeURIComponent(r.email)}&sent=1` : "/");
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  const typeBtn = (value: "individual" | "company", Icon: typeof User, title: string, desc: string) => (
    <button type="button" onClick={() => set("account_type")(value)} aria-pressed={f.account_type === value}
      className={`flex items-start gap-3 rounded-xl border p-3.5 text-left transition ${f.account_type === value
        ? "border-brand bg-brand/10 ring-2 ring-brand/20" : "border-line bg-panel hover:border-brand/50"}`}>
      <span className={`rounded-lg p-2 ${f.account_type === value ? "bg-brand text-white" : "bg-panel2 text-mute"}`}><Icon className="h-4 w-4" /></span>
      <span><span className="block text-sm font-semibold">{title}</span><span className="block text-xs text-mute">{desc}</span></span>
    </button>
  );

  return (
    <AuthShell step={1} title={status?.first_run ? "Create the administrator account" : "Create your account"}
      subtitle={status?.first_run ? "This first account manages the installation and its email settings."
        : "Get your own private workspace in a minute. We'll email you a code to confirm it's you."}
      footer={<>Already have an account? <Link href="/login" className="font-medium text-brand hover:underline">Sign in</Link></>}>
      {signedIn ? <SignedInPanel me={signedIn} /> : signedIn === undefined || !status ? null : needsEmailSetup ? <EmailSetup onDone={loadStatus} /> : <>
      {unavailable === "EMAIL_NOT_READY" ? <Notice kind="err"><b>Sign-up is paused: email sending is not connected yet.</b> We need it to send your 6-digit code.
        If you run this installation, <Link href="/login" className="underline">sign in</Link> with your administrator account and open <b>API Configuration → Email</b> to connect Gmail.</Notice>
        : unavailable && <Notice kind="err">{unavailable}</Notice>}
      {error && <Notice kind="err">{error}</Notice>}
      <form onSubmit={submit} className="space-y-5">
        <fieldset>
          <legend className="label">Account type</legend>
          <div className="grid grid-cols-2 gap-3">
            {typeBtn("individual", User, "Individual", "Creator or freelancer")}
            {typeBtn("company", Building2, "Company", "Business or agency")}
          </div>
        </fieldset>
        <div className="grid grid-cols-2 gap-3">
          <div><label htmlFor="first" className="label">First name</label>
            <input id="first" className="input" required maxLength={60} autoComplete="given-name" value={f.first_name} onChange={(e) => set("first_name")(e.target.value)} /></div>
          <div><label htmlFor="last" className="label">Last name</label>
            <input id="last" className="input" required maxLength={60} autoComplete="family-name" value={f.last_name} onChange={(e) => set("last_name")(e.target.value)} /></div>
        </div>
        {f.account_type === "company" && (
          <div><label htmlFor="company" className="label">Company name</label>
            <input id="company" className="input" required maxLength={120} autoComplete="organization" value={f.company_name} onChange={(e) => set("company_name")(e.target.value)} /></div>
        )}
        <div><label htmlFor="country" className="label">Country</label><CountrySelect id="country" value={f.country} onChange={set("country")} /></div>
        <div><label htmlFor="email" className="label">Email address</label>
          <input id="email" className="input" type="email" required autoComplete="email" placeholder="you@gmail.com" value={f.email} onChange={(e) => set("email")(e.target.value)} />
          <p className="mt-1 text-xs text-mute">We&apos;ll send a 6-digit verification code here.</p></div>
        <div><label htmlFor="password" className="label">Password</label>
          <PasswordInput id="password" autoComplete="new-password" value={f.password} onChange={set("password")} />
          <PasswordStrength password={f.password} email={f.email} /></div>
        <div><label htmlFor="confirm" className="label">Confirm password</label>
          <PasswordInput id="confirm" autoComplete="new-password" value={f.confirm} onChange={set("confirm")} />
          {f.confirm && f.confirm !== f.password && <p className="mt-1 text-xs text-red-500">Passwords do not match</p>}</div>
        <button className="btn-primary w-full py-2.5" disabled={busy || !!unavailable || !status}>
          {busy ? <Spinner /> : <UserPlus className="h-4 w-4" />}Create account</button>
        <p className="text-center text-xs text-mute">Your password is stored securely hashed. We only use your email for sign-in and security messages.</p>
      </form></>}
    </AuthShell>
  );
}

/** Fresh install: connect the Gmail account that sends the 6-digit codes, so even the first account verifies. */
function EmailSetup({ onDone }: { onDone: () => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null);
    try { await api.post("/auth/setup-email", { username: username.trim(), password }); onDone(); }
    catch (err) { setError((err as Error).message); setBusy(false); }
  }
  return (
    <form onSubmit={save} className="space-y-5">
      <Notice><b>Step 1 of 2: connect the Gmail that sends the codes.</b> Every new account, yours included, gets a 6-digit
        code by email to prove the address is real. This is only for sending those emails. Nobody who signs up sees it.</Notice>
      {error && <Notice kind="err">{error}</Notice>}
      <ol className="list-decimal space-y-1 pl-5 text-sm text-mute">
        <li>Sign in to the Gmail account that should send the codes.</li>
        <li>Turn on <a className="text-brand underline" href="https://myaccount.google.com/signinoptions/twosv" target="_blank" rel="noreferrer">2-Step Verification</a> for that Gmail (Google requires it before step 3).</li>
        <li>Open <a className="text-brand underline" href="https://myaccount.google.com/apppasswords" target="_blank" rel="noreferrer">App Passwords</a>, type &quot;AI Factory&quot;, click Create and copy the 16 letters.</li>
      </ol>
      <div><label htmlFor="gmail" className="label">Gmail address that sends the codes</label>
        <input id="gmail" className="input" type="email" required placeholder="yourfactory@gmail.com" value={username} onChange={(e) => setUsername(e.target.value)} /></div>
      <div><label htmlFor="apppw" className="label">App Password (16 letters from Google)</label>
        <PasswordInput id="apppw" autoComplete="off" placeholder="abcd efgh ijkl mnop" value={password} onChange={setPassword} /></div>
      <button className="btn-primary w-full py-2.5" disabled={busy}>{busy ? <Spinner /> : <Mail className="h-4 w-4" />}Test and continue</button>
      <p className="text-center text-xs text-mute">We send a test email to that Gmail address. If it goes through, you continue to create your account.</p>
    </form>
  );
}

export default function SignupPage() {
  return <Suspense fallback={null}><SignupForm /></Suspense>;
}
