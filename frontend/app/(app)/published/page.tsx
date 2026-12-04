"use client";
import { useState } from "react";
import { ExternalLink } from "lucide-react";
import { fmtDate } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Card, Empty, ErrorBox, PageHeader, Spinner } from "@/components/ui";
import { useTz } from "@/components/me";

export default function PublishedPage() {
  const [platform, setPlatform] = useState("");
  const [channel, setChannel] = useState("");
  const channels = useApi<any[]>("/channels").data || [];
  const qs = new URLSearchParams({ ...(platform && { platform }), ...(channel && { channel_id: channel }) }).toString();
  const { data, loading, error } = useApi<any[]>(`/publishing/published${qs ? "?" + qs : ""}`);
  const tz = useTz();
  return (
    <>
      <PageHeader title="Published Videos" subtitle="Only posts confirmed by the platform API, or manual uploads you confirmed with a live URL."
        actions={<>
          <select className="input w-40" value={platform} onChange={(e) => setPlatform(e.target.value)}><option value="">All platforms</option>{["youtube", "tiktok", "facebook", "instagram"].map((p) => <option key={p}>{p}</option>)}</select>
          <select className="input w-48" value={channel} onChange={(e) => setChannel(e.target.value)}><option value="">All channels</option>{channels.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
        </>} />
      <ErrorBox error={error} />
      <Card>
        {loading && !data ? <Spinner /> : !data?.length ? <Empty>Nothing published yet.</Empty> : (
          <div className="overflow-x-auto">
            <table className="tbl">
              <thead><tr><th>Published ({tz})</th><th>Video</th><th>Channel</th><th>Platform</th><th>Account</th><th>Confirmed by</th><th>Link</th></tr></thead>
              <tbody>
                {data.map((j) => (
                  <tr key={j.id}>
                    <td className="whitespace-nowrap">{fmtDate(j.published_at, tz)}</td>
                    <td><a className="hover:underline" href={`/studio?video=${j.video_id}`}>{j.video_title}</a></td>
                    <td>{j.channel_name}</td>
                    <td className="capitalize">{j.platform}</td>
                    <td>{j.account_name || "—"}</td>
                    <td className="text-xs">{j.social_account_id && j.external_id ? "Platform API" : "You (manual)"}</td>
                    <td>{j.external_url && <a href={j.external_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-brand"><ExternalLink className="h-4 w-4" />Open</a>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </>
  );
}
