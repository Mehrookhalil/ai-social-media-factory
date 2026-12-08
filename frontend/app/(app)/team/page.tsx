"use client";
import { useState } from "react";
import { Mail, Trash2, UserMinus } from "lucide-react";
import { api, fmtDate } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Badge, Card, Empty, ErrorBox, Field, PageHeader, Spinner, useAction } from "@/components/ui";
import { useMe, useTz } from "@/components/me";

const ROLES: [string, string, string][] = [
  ["owner", "Owner", "Everything, including billing, deleting the workspace and managing owners."],
  ["admin", "Administrator", "Manage the team, settings and connected social accounts."],
  ["publisher", "Publisher", "Create content, approve videos and publish or schedule them."],
  ["editor", "Editor", "Create and edit channels, scripts and videos. Cannot publish."],
  ["analyst", "Analyst", "View content, the queue and analytics. Cannot change anything."],
];
const RANK: Record<string, number> = { analyst: 0, viewer: 0, editor: 1, publisher: 2, admin: 3, owner: 4 };
const label = (r: string) => ROLES.find(([k]) => k === r)?.[1] || r;

export default function TeamPage() {
  const { me } = useMe();
  const tz = useTz();
  const myRole = me?.role || "analyst";
  const isAdmin = RANK[myRole] >= RANK.admin;
  const members = useApi<any[]>("/team/members");
  const invites = useApi<any[]>(isAdmin ? "/team/invites" : null, [isAdmin]);
  const { busy, run } = useAction();
  const [inv, setInv] = useState({ email: "", role: "editor" });
  const grantable = ROLES.filter(([k]) => myRole === "owner" || (k !== "owner" && RANK[k] <= RANK[myRole]));

  return (
    <>
      <PageHeader title="Team" subtitle="Invite people to this workspace and choose what each person can do. Each workspace's data stays separate." />
      <ErrorBox error={members.error} />
      <div className="grid gap-6 xl:grid-cols-3">
        <Card title="Members" className="xl:col-span-2">
          {members.loading && !members.data ? <Spinner /> : (
            <div className="overflow-x-auto"><table className="tbl">
              <thead><tr><th>Name</th><th>Role</th><th>Joined</th><th /></tr></thead>
              <tbody>{(members.data || []).map((m) => {
                const canEdit = isAdmin && !m.is_you && (myRole === "owner" || m.role !== "owner");
                return (
                  <tr key={m.user_id}>
                    <td><div className="font-medium">{m.name}{m.is_you && <span className="ml-2"><Badge>you</Badge></span>}</div><div className="text-xs text-mute">{m.email}</div></td>
                    <td>{canEdit ? (
                      <select className="input py-1" value={m.role} disabled={busy === `r${m.user_id}`}
                        onChange={async (e) => { if (await run(`r${m.user_id}`, () => api.put(`/team/members/${m.user_id}`, { role: e.target.value }), "Role changed")) members.reload(); }}>
                        {grantable.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                      </select>) : label(m.role)}</td>
                    <td className="text-xs text-mute">{fmtDate(m.joined_at, tz)}</td>
                    <td className="text-right">
                      {(canEdit || m.is_you) && <button className="btn btn-ghost" disabled={busy === `d${m.user_id}`}
                        onClick={async () => {
                          if (!confirm(m.is_you ? "Leave this workspace? You will lose access to it." : `Remove ${m.name} from this workspace?`)) return;
                          if (await run(`d${m.user_id}`, () => api.del(`/team/members/${m.user_id}`), m.is_you ? "You left the workspace" : "Member removed")) {
                            if (m.is_you) window.location.href = "/login"; else members.reload();
                          }
                        }}>{m.is_you ? <><UserMinus className="h-4 w-4" />Leave</> : <Trash2 className="h-4 w-4" />}</button>}
                    </td>
                  </tr>
                );
              })}</tbody>
            </table></div>
          )}
        </Card>

        <Card title="Roles">
          <ul className="space-y-2 text-sm">{ROLES.map(([k, l, d]) => <li key={k}><span className="font-medium">{l}:</span> <span className="text-mute">{d}</span></li>)}</ul>
        </Card>

        {isAdmin && <Card title="Invite someone">
          <form className="space-y-3" onSubmit={async (e) => {
            e.preventDefault();
            if (await run("inv", () => api.post("/team/invites", inv), `Invitation sent to ${inv.email}`)) { setInv({ ...inv, email: "" }); invites.reload(); }
          }}>
            <Field label="Email address"><input className="input" type="email" required value={inv.email} onChange={(e) => setInv({ ...inv, email: e.target.value })} /></Field>
            <Field label="Role"><select className="input" value={inv.role} onChange={(e) => setInv({ ...inv, role: e.target.value })}>{grantable.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
            <button className="btn btn-primary" disabled={busy === "inv"}>{busy === "inv" ? <Spinner /> : <Mail className="h-4 w-4" />}Send invitation</button>
            <p className="text-xs text-mute">The link in the email works for 7 days. People without an account create one from the link.</p>
          </form>
        </Card>}

        {isAdmin && <Card title="Pending invitations" className="xl:col-span-2">
          {!invites.data?.length ? <Empty>No pending invitations.</Empty> : (
            <div className="overflow-x-auto"><table className="tbl">
              <thead><tr><th>Email</th><th>Role</th><th>Status</th><th>Expires</th><th /></tr></thead>
              <tbody>{invites.data.map((i) => (
                <tr key={i.id}>
                  <td>{i.email}</td><td>{label(i.role)}</td>
                  <td><Badge color={i.state === "pending" ? "amber" : "red"}>{i.state}</Badge></td>
                  <td className="text-xs text-mute">{fmtDate(i.expires_at, tz)}</td>
                  <td className="text-right"><button className="btn btn-ghost" disabled={busy === `x${i.id}`}
                    onClick={async () => { if (await run(`x${i.id}`, () => api.del(`/team/invites/${i.id}`), "Invitation cancelled")) invites.reload(); }}>Cancel</button></td>
                </tr>))}</tbody>
            </table></div>
          )}
        </Card>}
      </div>
    </>
  );
}
