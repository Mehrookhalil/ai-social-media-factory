"use client";
import { CheckCheck } from "lucide-react";
import { api, fmtDate } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Badge, Card, Empty, ErrorBox, PageHeader, Spinner, useAction } from "@/components/ui";
import { useTz } from "@/components/me";

export default function NotificationsPage() {
  const { data, error, loading, reload } = useApi<any>("/notifications");
  const { busy, run } = useAction();
  const tz = useTz();
  return (
    <>
      <PageHeader title="Notifications" subtitle="Failures, held videos, expiring tokens, budget warnings and publishing results."
        actions={<button className="btn btn-ghost" disabled={!data?.unread || busy === "a"} onClick={async () => (await run("a", () => api.post("/notifications/read", {}), "All marked read")) && reload()}><CheckCheck className="h-4 w-4" />Mark all read</button>} />
      <ErrorBox error={error} />
      <Card>
        {loading && !data ? <Spinner /> : !data?.items.length ? <Empty>No notifications.</Empty> : (
          <ul className="divide-y divide-line">
            {data.items.map((n: any) => (
              <li key={n.id} className={`flex gap-3 py-3 ${n.read_at ? "opacity-60" : ""}`}>
                <Badge color={n.level === "error" ? "red" : n.level === "warning" ? "amber" : n.level === "success" ? "green" : "blue"}>{n.level}</Badge>
                <div className="min-w-0 flex-1">
                  <div className="font-medium">{n.link ? <a href={n.link} className="hover:underline">{n.title}</a> : n.title}</div>
                  {n.body && <p className="whitespace-pre-line text-sm text-mute">{n.body}</p>}
                  <div className="text-xs text-mute">{fmtDate(n.created_at, tz)}</div>
                </div>
                {!n.read_at && <button className="btn btn-ghost" onClick={async () => (await run("r", () => api.post("/notifications/read", { ids: [n.id] }))) && reload()}>Mark read</button>}
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}
