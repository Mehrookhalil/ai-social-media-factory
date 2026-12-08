"use client";
import { useEffect, useState } from "react";
import { CreditCard, ExternalLink, Pencil, Plus, RefreshCw, Trash2 } from "lucide-react";
import { api, fmtDate } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Badge, Card, Empty, ErrorBox, Field, Modal, PageHeader, Spinner, Toggle, useAction, useToast } from "@/components/ui";
import { useMe, useTz } from "@/components/me";

type Plan = {
  id: string; name: string; description: string; price_monthly: number; price_yearly: number; currency: string;
  trial_days: number; limits: Record<string, any>; features: string[]; is_public: boolean; sort: number;
};
type Overview = {
  subscription: {
    plan_id: string; plan_name: string; status: string; billing_period: string | null; current_period_end: string | null;
    cancel_at_period_end: boolean; pending_plan_id: string | null; trial_used: boolean; unlimited: boolean;
    renew_due: boolean; grace_until: string | null;
  };
  usage: { metric: string; label: string; used: number; limit: number | null }[];
  plans: Plan[];
  payments: any[];
  checkout_available: boolean;
  payment_mode: string;
};

const money = (halalas: number, cur = "SAR") => `${(halalas / 100).toLocaleString(undefined, { maximumFractionDigits: 2 })} ${cur}`;
const LIMIT_FIELDS: [string, string][] = [
  ["videos_per_month", "Videos per month"], ["ai_generations_per_month", "AI generations per month"],
  ["channels", "Channels"], ["social_accounts", "Social accounts"], ["team_members", "Team members"], ["storage_gb", "Storage (GB)"],
];
const FLAG_FIELDS: [string, string][] = [
  ["scheduled_publishing", "Scheduled publishing"], ["auto_publishing", "Automatic publishing"], ["watermark", "Watermark on videos"],
];
const lim = (v: any) => (v === undefined || v === null || v < 0 ? "Unlimited" : String(v));

export default function BillingPage() {
  const { me } = useMe();
  const tz = useTz();
  const toast = useToast();
  const isOwner = me?.role === "owner";
  const ov = useApi<Overview>("/billing");
  const { busy, run } = useAction();
  const [period, setPeriod] = useState<"monthly" | "yearly">("monthly");
  const [coupon, setCoupon] = useState("");

  // Coming back from Moyasar's payment page: ask the backend to check the real status with Moyasar.
  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get("payment");
    if (!id) return;
    window.history.replaceState(null, "", "/billing");
    api.post<any>(`/billing/payments/${id}/refresh`, {})
      .then((p) => {
        if (p.status === "paid") toast("Payment received. Your plan is active.");
        else if (p.status === "failed") toast("The payment did not go through. Nothing was charged.", "err");
        else toast("Payment not confirmed yet. This page updates once Moyasar confirms it.");
        ov.reload();
      })
      .catch((e) => toast((e as Error).message, "err"));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const d = ov.data;
  const sub = d?.subscription;
  const current = d?.plans.find((p) => p.id === sub?.plan_id);

  const checkout = (plan: Plan) => run(`buy${plan.id}`, async () => {
    const r = await api.post<{ pay_url: string }>("/billing/checkout", { plan_id: plan.id, billing_period: period, coupon: coupon.trim() || null });
    if (r.pay_url) window.location.href = r.pay_url;
  });

  return (
    <>
      <PageHeader title="Billing" subtitle="Your plan, what you have used this month, and your payments. Payments are handled by Moyasar; card details never reach this app." />
      <ErrorBox error={ov.error} />
      {!d ? <Spinner /> : (
        <div className="space-y-6">
          <Card title="Current plan">
            <div className="flex flex-wrap items-center gap-3">
              <span className="text-xl font-semibold">{sub!.plan_name}</span>
              <Badge color={sub!.status === "active" ? "green" : sub!.status === "trialing" ? "blue" : sub!.status === "past_due" ? "red" : "gray"}>{sub!.status}</Badge>
              {sub!.unlimited && <Badge color="purple">platform owner: no limits</Badge>}
              {sub!.billing_period && sub!.plan_id !== "free" && <span className="text-sm text-mute">billed {sub!.billing_period}</span>}
            </div>
            <div className="mt-2 space-y-1 text-sm">
              {sub!.status === "trialing" && sub!.current_period_end && <p>Your free trial ends on {fmtDate(sub!.current_period_end, tz)}. After that you move to Free unless you pay for the plan.</p>}
              {sub!.status === "active" && sub!.current_period_end && sub!.plan_id !== "free" && (
                sub!.cancel_at_period_end
                  ? <p className="text-amber-600">Cancelled. You keep {sub!.plan_name} until {fmtDate(sub!.current_period_end, tz)}, then move to Free.</p>
                  : <p>Paid until {fmtDate(sub!.current_period_end, tz)}. Renewal is not automatic: pay again before that date to continue.</p>
              )}
              {sub!.pending_plan_id && <p>Changes to {d.plans.find((p) => p.id === sub!.pending_plan_id)?.name || sub!.pending_plan_id} at the end of the period.</p>}
              {sub!.renew_due && <p className="text-amber-600">Your plan ends soon. Choose your plan below and pay to renew it.</p>}
              {sub!.status === "past_due" && <p className="text-red-600">Your period ended without a payment. Pay by {fmtDate(sub!.grace_until, tz)} to keep {sub!.plan_name}; after that the workspace moves to Free.</p>}
            </div>
            {isOwner && sub!.plan_id !== "free" && sub!.status !== "trialing" && (
              <div className="mt-3">
                <button className="btn btn-ghost" disabled={busy === "cancel"}
                  onClick={async () => {
                    if (!sub!.cancel_at_period_end && !confirm("Cancel at the end of the paid period? You keep the plan until then.")) return;
                    if (await run("cancel", () => api.post("/billing/cancel", { cancel: !sub!.cancel_at_period_end }), sub!.cancel_at_period_end ? "Plan resumed" : "Plan will end at the period end")) ov.reload();
                  }}>{sub!.cancel_at_period_end ? "Keep my plan" : "Cancel plan"}</button>
              </div>
            )}
          </Card>

          <Card title="Usage">
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {d.usage.map((u) => {
                const pct = u.limit ? Math.min(100, Math.round((u.used / u.limit) * 100)) : 0;
                return (
                  <div key={u.metric}>
                    <div className="flex justify-between text-sm"><span className="capitalize">{u.label}</span>
                      <span className="text-mute">{Number(u.used.toFixed(2))} / {u.limit === null ? "unlimited" : u.limit}</span></div>
                    <div className="mt-1 h-2 rounded bg-black/10 dark:bg-white/10">
                      {u.limit !== null && <div className={`h-2 rounded ${pct >= 100 ? "bg-red-500" : pct >= 80 ? "bg-amber-500" : "bg-emerald-500"}`} style={{ width: `${u.limit === 0 ? 100 : pct}%` }} />}
                    </div>
                  </div>
                );
              })}
            </div>
            <p className="mt-3 text-xs text-mute">Monthly counts start again on the 1st of each month (workspace time zone).</p>
          </Card>

          <Card title="Plans" actions={
            <div className="flex items-center gap-2 text-sm">
              <button className={`btn ${period === "monthly" ? "btn-primary" : "btn-ghost"}`} onClick={() => setPeriod("monthly")}>Monthly</button>
              <button className={`btn ${period === "yearly" ? "btn-primary" : "btn-ghost"}`} onClick={() => setPeriod("yearly")}>Yearly</button>
            </div>}>
            {!d.checkout_available && <p className="mb-3 rounded bg-amber-500/10 p-2 text-sm text-amber-700 dark:text-amber-400">Online payment is not switched on yet. Free trials still work.</p>}
            {d.checkout_available && d.payment_mode === "test" && <p className="mb-3 rounded bg-blue-500/10 p-2 text-sm">Payments are in test mode: use Moyasar test cards, no real money moves.</p>}
            <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
              {d.plans.map((p) => {
                const price = period === "yearly" ? p.price_yearly : p.price_monthly;
                const isCurrent = p.id === sub!.plan_id;
                const cheaper = current ? p.price_monthly < current.price_monthly : false;
                return (
                  <div key={p.id} className={`rounded-xl border p-4 ${isCurrent ? "border-emerald-500" : "border-black/10 dark:border-white/10"}`}>
                    <div className="flex items-center justify-between"><h3 className="font-semibold">{p.name}</h3>{isCurrent && <Badge color="green">current</Badge>}</div>
                    <div className="mt-1 text-2xl font-bold">{p.price_monthly === 0 ? "Free" : price ? money(price, p.currency) : "—"}
                      {price > 0 && <span className="text-sm font-normal text-mute"> / {period === "yearly" ? "year" : "month"}</span>}</div>
                    <p className="mt-1 text-sm text-mute">{p.description}</p>
                    <ul className="mt-3 space-y-1 text-sm">
                      {LIMIT_FIELDS.map(([k, l]) => <li key={k}>{l}: <b>{lim(p.limits[k])}</b></li>)}
                      {FLAG_FIELDS.filter(([k]) => k !== "watermark").map(([k, l]) => <li key={k} className={p.limits[k] ? "" : "text-mute line-through"}>{l}</li>)}
                      {p.features.map((f) => <li key={f}>{f}</li>)}
                    </ul>
                    {isOwner && !isCurrent && p.price_monthly > 0 && (
                      <div className="mt-4 space-y-2">
                        {(!cheaper || sub!.plan_id === "free") && price > 0 && d.checkout_available &&
                          <button className="btn btn-primary w-full" disabled={busy === `buy${p.id}`} onClick={() => checkout(p)}>
                            {busy === `buy${p.id}` ? <Spinner /> : <CreditCard className="h-4 w-4" />}Pay {money(price, p.currency)}</button>}
                        {p.trial_days > 0 && sub!.plan_id === "free" && !sub!.trial_used &&
                          <button className="btn btn-ghost w-full" disabled={busy === `trial${p.id}`}
                            onClick={async () => { if (await run(`trial${p.id}`, () => api.post("/billing/trial", { plan_id: p.id }), `${p.trial_days}-day trial started`)) ov.reload(); }}>
                            Start {p.trial_days}-day free trial</button>}
                        {cheaper && sub!.plan_id !== "free" && sub!.status !== "trialing" &&
                          <button className="btn btn-ghost w-full" disabled={busy === `down${p.id}`}
                            onClick={async () => { if (await run(`down${p.id}`, () => api.post("/billing/downgrade", { plan_id: p.id }), "Change saved for the end of the period")) ov.reload(); }}>
                            Switch at period end</button>}
                      </div>
                    )}
                    {isOwner && isCurrent && p.price_monthly > 0 && sub!.status !== "trialing" && price > 0 && d.checkout_available && (sub!.renew_due || sub!.status === "past_due") &&
                      <button className="btn btn-primary mt-4 w-full" disabled={busy === `buy${p.id}`} onClick={() => checkout(p)}>
                        <CreditCard className="h-4 w-4" />Renew for {money(price, p.currency)}</button>}
                  </div>
                );
              })}
            </div>
            {isOwner && d.checkout_available && (
              <div className="mt-4 max-w-xs"><Field label="Coupon code (optional)"><input className="input" value={coupon} onChange={(e) => setCoupon(e.target.value)} /></Field></div>
            )}
            {!isOwner && <p className="mt-3 text-sm text-mute">Only the workspace owner can change the plan or pay.</p>}
          </Card>

          <Card title="Payments">
            {d.payments.length === 0 ? <Empty>No payments yet.</Empty> : (
              <div className="overflow-x-auto"><table className="tbl">
                <thead><tr><th>Invoice</th><th>Date</th><th>Description</th><th>Amount</th><th>Status</th><th /></tr></thead>
                <tbody>{d.payments.map((p) => (
                  <tr key={p.id}>
                    <td className="font-mono text-xs">{p.invoice_number}</td>
                    <td className="text-xs text-mute">{fmtDate(p.paid_at || p.created_at, tz)}</td>
                    <td>{p.description}{p.coupon_code && <div className="text-xs text-mute">Coupon {p.coupon_code}: −{money(p.discount, p.currency)}</div>}</td>
                    <td>{money(p.amount, p.currency)}</td>
                    <td><Badge color={p.status === "paid" ? "green" : p.status === "pending" ? "amber" : "red"}>{p.status}</Badge></td>
                    <td className="text-right whitespace-nowrap">
                      {p.status === "pending" && <>
                        <button className="btn btn-ghost" title="Check status" disabled={busy === `ref${p.id}`}
                          onClick={async () => { if (await run(`ref${p.id}`, () => api.post(`/billing/payments/${p.id}/refresh`, {}), "Status checked")) ov.reload(); }}><RefreshCw className="h-4 w-4" /></button>
                        {p.pay_url && isOwner && <a className="btn btn-ghost" href={p.pay_url}><ExternalLink className="h-4 w-4" />Pay</a>}
                      </>}
                    </td>
                  </tr>
                ))}</tbody>
              </table></div>
            )}
          </Card>

          {me?.is_superadmin && <AdminBilling />}
        </div>
      )}
    </>
  );
}

function AdminBilling() {
  const tz = useTz();
  const cfg = useApi<any>("/admin/billing-config");
  const plans = useApi<Plan[]>("/admin/plans");
  const coupons = useApi<any[]>("/admin/coupons");
  const { busy, run } = useAction();
  const [keys, setKeys] = useState({ secret_key: "", webhook_secret: "" });
  const [edit, setEdit] = useState<(Plan & { isNew?: boolean }) | null>(null);
  const [cp, setCp] = useState({ code: "", kind: "percent", value: "", plan_ids: [] as string[], max_redemptions: "", valid_until: "" });

  return (
    <>
      <h2 className="pt-4 text-lg font-semibold">Platform administration</h2>
      <p className="text-sm text-mute">Only you see this. These settings apply to every workspace on the platform.</p>
      <div className="grid gap-6 xl:grid-cols-2">
        <Card title="Moyasar payments">
          <ErrorBox error={cfg.error} />
          {cfg.data && (
            <div className="space-y-3 text-sm">
              <p>Status: {cfg.data.configured ? <Badge color={cfg.data.mode === "live" ? "green" : "blue"}>{cfg.data.mode === "live" ? "live" : "test mode"}</Badge> : <Badge color="amber">not set up</Badge>}
                {cfg.data.source === "env" && <span className="ml-2 text-xs text-mute">(from the server .env file)</span>}</p>
              <Field label="Webhook URL" hint="In the Moyasar dashboard, add this under Settings > Webhooks, choose the payment_paid and payment_failed events, and set the same secret token as below.">
                <input className="input font-mono text-xs" readOnly value={cfg.data.webhook_url} onFocus={(e) => e.target.select()} />
              </Field>
              <form className="space-y-3" onSubmit={async (e) => {
                e.preventDefault();
                const body: any = {};
                if (keys.secret_key.trim()) body.secret_key = keys.secret_key.trim();
                if (keys.webhook_secret.trim()) body.webhook_secret = keys.webhook_secret.trim();
                if (await run("keys", () => api.put("/admin/billing-config", body), "Saved")) { setKeys({ secret_key: "", webhook_secret: "" }); cfg.reload(); }
              }}>
                <Field label="Secret key" hint="Starts with sk_test_ (test) or sk_live_ (real payments). Stored on the server, never shown again.">
                  <input className="input" type="password" autoComplete="off" placeholder={cfg.data.configured ? "saved; type to replace" : "sk_test_..."} value={keys.secret_key} onChange={(e) => setKeys({ ...keys, secret_key: e.target.value })} />
                </Field>
                <Field label="Webhook secret token" hint={cfg.data.has_webhook_secret ? "Saved; type to replace." : "Any long random text, the same one you enter in Moyasar."}>
                  <input className="input" type="password" autoComplete="off" value={keys.webhook_secret} onChange={(e) => setKeys({ ...keys, webhook_secret: e.target.value })} />
                </Field>
                <div className="flex gap-2">
                  <button className="btn btn-primary" disabled={busy === "keys"}>Save</button>
                  {cfg.data.configured && cfg.data.source !== "env" && <button type="button" className="btn btn-ghost" disabled={busy === "clr"}
                    onClick={async () => { if (confirm("Remove the Moyasar keys? Checkout stops working.") && await run("clr", () => api.put("/admin/billing-config", { clear: true }), "Keys removed")) cfg.reload(); }}>Remove keys</button>}
                </div>
              </form>
            </div>
          )}
        </Card>

        <Card title="Coupons">
          <ErrorBox error={coupons.error} />
          <form className="grid gap-2 sm:grid-cols-2" onSubmit={async (e) => {
            e.preventDefault();
            const v = Number(cp.value);
            const body: any = { code: cp.code, plan_ids: cp.plan_ids, max_redemptions: cp.max_redemptions ? Number(cp.max_redemptions) : null,
              valid_until: cp.valid_until ? new Date(cp.valid_until + "T23:59:59").toISOString() : null };
            if (cp.kind === "percent") body.percent_off = v; else body.amount_off = Math.round(v * 100);
            if (await run("cp", () => api.post("/admin/coupons", body), "Coupon created")) { setCp({ ...cp, code: "", value: "" }); coupons.reload(); }
          }}>
            <Field label="Code"><input className="input uppercase" required value={cp.code} onChange={(e) => setCp({ ...cp, code: e.target.value })} /></Field>
            <Field label="Discount">
              <div className="flex gap-2">
                <input className="input" type="number" min="1" step="any" required value={cp.value} onChange={(e) => setCp({ ...cp, value: e.target.value })} />
                <select className="input w-28" value={cp.kind} onChange={(e) => setCp({ ...cp, kind: e.target.value })}><option value="percent">% off</option><option value="amount">SAR off</option></select>
              </div>
            </Field>
            <Field label="Max uses (optional)"><input className="input" type="number" min="1" value={cp.max_redemptions} onChange={(e) => setCp({ ...cp, max_redemptions: e.target.value })} /></Field>
            <Field label="Valid until (optional)"><input className="input" type="date" value={cp.valid_until} onChange={(e) => setCp({ ...cp, valid_until: e.target.value })} /></Field>
            <Field label="Only for plans (none ticked = all)">
              <div className="flex flex-wrap gap-3 text-sm">{(plans.data || []).filter((p) => p.price_monthly > 0).map((p) => (
                <label key={p.id} className="flex items-center gap-1"><input type="checkbox" checked={cp.plan_ids.includes(p.id)}
                  onChange={(e) => setCp({ ...cp, plan_ids: e.target.checked ? [...cp.plan_ids, p.id] : cp.plan_ids.filter((x) => x !== p.id) })} />{p.name}</label>))}</div>
            </Field>
            <div className="flex items-end"><button className="btn btn-primary" disabled={busy === "cp"}><Plus className="h-4 w-4" />Create coupon</button></div>
          </form>
          {(coupons.data || []).length > 0 && (
            <div className="mt-4 overflow-x-auto"><table className="tbl">
              <thead><tr><th>Code</th><th>Discount</th><th>Used</th><th>Until</th><th /></tr></thead>
              <tbody>{coupons.data!.map((c) => (
                <tr key={c.code} className={c.active ? "" : "opacity-50"}>
                  <td className="font-mono">{c.code}</td>
                  <td>{c.percent_off ? `${c.percent_off}%` : money(c.amount_off)}</td>
                  <td>{c.redeemed}{c.max_redemptions ? ` / ${c.max_redemptions}` : ""}</td>
                  <td className="text-xs text-mute">{c.valid_until ? fmtDate(c.valid_until, tz) : "—"}</td>
                  <td className="text-right">{c.active ? <button className="btn btn-ghost" disabled={busy === `x${c.code}`}
                    onClick={async () => { if (await run(`x${c.code}`, () => api.del(`/admin/coupons/${c.code}`), "Coupon switched off")) coupons.reload(); }}><Trash2 className="h-4 w-4" /></button> : <Badge>off</Badge>}</td>
                </tr>))}</tbody>
            </table></div>
          )}
        </Card>
      </div>

      <Card title="Plans and prices" actions={<button className="btn btn-ghost" onClick={() => setEdit({ id: "", name: "", description: "", price_monthly: 0, price_yearly: 0, currency: "SAR", trial_days: 0, limits: {}, features: [], is_public: true, sort: (plans.data?.length || 0) * 10, isNew: true })}><Plus className="h-4 w-4" />New plan</button>}>
        <ErrorBox error={plans.error} />
        <div className="overflow-x-auto"><table className="tbl">
          <thead><tr><th>Plan</th><th>Monthly</th><th>Yearly</th><th>Trial</th>{LIMIT_FIELDS.map(([k, l]) => <th key={k}>{l}</th>)}<th /></tr></thead>
          <tbody>{(plans.data || []).map((p) => (
            <tr key={p.id} className={p.is_public ? "" : "opacity-50"}>
              <td><div className="font-medium">{p.name}</div><div className="text-xs text-mute">{p.id}{!p.is_public && " · hidden"}</div></td>
              <td>{money(p.price_monthly, p.currency)}</td><td>{p.price_yearly ? money(p.price_yearly, p.currency) : "—"}</td>
              <td>{p.trial_days ? `${p.trial_days} days` : "—"}</td>
              {LIMIT_FIELDS.map(([k]) => <td key={k}>{lim(p.limits[k])}</td>)}
              <td className="text-right"><button className="btn btn-ghost" onClick={() => setEdit({ ...p })}><Pencil className="h-4 w-4" /></button></td>
            </tr>))}</tbody>
        </table></div>
        <p className="mt-2 text-xs text-mute">Prices include whatever tax you charge. Changing a price affects new payments only; people who already paid keep their period.</p>
      </Card>

      <Modal open={!!edit} onClose={() => setEdit(null)} title={edit?.isNew ? "New plan" : `Edit ${edit?.name}`} wide>
        {edit && <form className="space-y-3" onSubmit={async (e) => {
          e.preventDefault();
          const limits: Record<string, any> = {};
          LIMIT_FIELDS.forEach(([k]) => { const v = edit.limits[k]; limits[k] = v === "" || v === undefined || v === null ? -1 : Number(v); });
          FLAG_FIELDS.forEach(([k]) => { limits[k] = !!edit.limits[k]; });
          const body = { name: edit.name, description: edit.description, price_monthly: edit.price_monthly,
            price_yearly: edit.price_yearly, trial_days: Number(edit.trial_days), limits, features: edit.features, is_public: edit.is_public, sort: Number(edit.sort) };
          if (await run("plan", () => api.put(`/admin/plans/${edit.id}`, body), "Plan saved")) { setEdit(null); plans.reload(); }
        }}>
          <div className="grid gap-3 sm:grid-cols-2">
            {edit.isNew && <Field label="Plan id" hint="Lower-case, e.g. business. Cannot be changed later."><input className="input" required pattern="[a-z0-9_\-]{2,40}" value={edit.id} onChange={(e) => setEdit({ ...edit, id: e.target.value })} /></Field>}
            <Field label="Name"><input className="input" required value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></Field>
            <Field label="Description"><input className="input" value={edit.description} onChange={(e) => setEdit({ ...edit, description: e.target.value })} /></Field>
            <Field label="Monthly price (SAR)"><input className="input" type="number" min="0" step="0.01" disabled={edit.id === "free"} value={edit.price_monthly / 100} onChange={(e) => setEdit({ ...edit, price_monthly: Math.round(Number(e.target.value) * 100) })} /></Field>
            <Field label="Yearly price (SAR, 0 = no yearly option)"><input className="input" type="number" min="0" step="0.01" disabled={edit.id === "free"} value={edit.price_yearly / 100} onChange={(e) => setEdit({ ...edit, price_yearly: Math.round(Number(e.target.value) * 100) })} /></Field>
            <Field label="Free trial (days, 0 = none)"><input className="input" type="number" min="0" max="90" value={edit.trial_days} onChange={(e) => setEdit({ ...edit, trial_days: Number(e.target.value) })} /></Field>
            <Field label="Order on the page"><input className="input" type="number" value={edit.sort} onChange={(e) => setEdit({ ...edit, sort: Number(e.target.value) })} /></Field>
          </div>
          <h4 className="pt-2 text-sm font-semibold">Limits <span className="font-normal text-mute">(leave empty for unlimited)</span></h4>
          <div className="grid gap-3 sm:grid-cols-3">
            {LIMIT_FIELDS.map(([k, l]) => <Field key={k} label={l}><input className="input" type="number" min="0" step={k === "storage_gb" ? "0.5" : "1"}
              value={edit.limits[k] === undefined || edit.limits[k] === null || edit.limits[k] < 0 ? "" : edit.limits[k]}
              onChange={(e) => setEdit({ ...edit, limits: { ...edit.limits, [k]: e.target.value } })} /></Field>)}
          </div>
          <div className="flex flex-wrap gap-6">
            {FLAG_FIELDS.map(([k, l]) => <Toggle key={k} label={l} checked={!!edit.limits[k]} onChange={(v) => setEdit({ ...edit, limits: { ...edit.limits, [k]: v } })} />)}
            <Toggle label="Shown to customers" checked={edit.is_public} onChange={(v) => setEdit({ ...edit, is_public: v })} />
          </div>
          <Field label="Extra selling points (one per line)"><textarea className="input" rows={3} value={edit.features.join("\n")} onChange={(e) => setEdit({ ...edit, features: e.target.value.split("\n") })} /></Field>
          <button className="btn btn-primary" disabled={busy === "plan"}>Save plan</button>
        </form>}
      </Modal>
    </>
  );
}
