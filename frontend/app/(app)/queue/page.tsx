"use client";
import { useState } from "react";
import { Ban, CalendarClock, CheckCircle2, Download, History, RotateCcw, ShieldCheck } from "lucide-react";
import { api, fmtDate } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Badge, Card, Empty, ErrorBox, Field, Modal, PageHeader, Spinner, Toggle, useAction } from "@/components/ui";
import { useTz } from "@/components/me";
import { fromLocalInput, toLocalInput } from "@/lib/tz";

const STATUSES = [["scheduled,processing,held,awaiting_manual,awaiting_user", "Active"], ["held", "Needs confirmation"], ["awaiting_user", "Finish in the app"], ["awaiting_manual", "Manual upload"], ["failed", "Failed"], ["published", "Published"], ["cancelled", "Cancelled"], ["", "All"]];
const PLATFORMS = ["", "youtube", "tiktok", "facebook", "instagram"];

export default function QueuePage() {
  const [status, setStatus] = useState(STATUSES[0][0]);
  const [platform, setPlatform] = useState("");
  const qs = new URLSearchParams({ ...(status && { status }), ...(platform && { platform }) }).toString();
  const jobs = useApi<any[]>(`/publishing/jobs${qs ? "?" + qs : ""}`);
  const { busy, run } = useAction();
  const tz = useTz();
  const [manual, setManual] = useState<any | null>(null);
  const [resched, setResched] = useState<any | null>(null);
  const [hist, setHist] = useState<any | null>(null);
  const [tt, setTt] = useState<any | null>(null);
  const act = async (k: string, fn: () => Promise<unknown>, m: string) => (await run(k, fn, m)) && jobs.reload();

  return (
    <>
      <PageHeader title="Publishing Queue" subtitle="Jobs are only marked published after the platform confirms the post (or you confirm a manual upload with its URL)."
        actions={<select className="input w-40" value={platform} onChange={(e) => setPlatform(e.target.value)}>{PLATFORMS.map((p) => <option key={p} value={p}>{p || "All platforms"}</option>)}</select>} />
      <div className="mb-4 flex flex-wrap gap-2">{STATUSES.map(([k, l]) => <button key={l} className={`btn ${status === k ? "btn-primary" : "btn-ghost"}`} onClick={() => setStatus(k)}>{l}</button>)}</div>
      <ErrorBox error={jobs.error} />
      <Card>
        {jobs.loading && !jobs.data ? <Spinner /> : !jobs.data?.length ? <Empty>No jobs in this view.</Empty> : (
          <div className="overflow-x-auto">
            <table className="tbl">
              <thead><tr><th>Scheduled ({tz})</th><th>Video</th><th>Platform / account</th><th>Status</th><th>Attempts</th><th>Details</th><th /></tr></thead>
              <tbody>
                {jobs.data.map((j) => (
                  <tr key={j.id}>
                    <td className="whitespace-nowrap">{fmtDate(j.scheduled_at, tz)}{j.next_attempt_at && j.status === "scheduled" && <div className="text-xs text-mute">retry {fmtDate(j.next_attempt_at, tz)}</div>}</td>
                    <td><a className="hover:underline" href={`/studio?video=${j.video_id}`}>{j.video_title || "(untitled)"}</a><div className="text-xs text-mute">{j.channel_name}</div></td>
                    <td className="capitalize">{j.platform}<div className="text-xs normal-case text-mute">{j.account_name || "manual export"}</div></td>
                    <td><Badge>{j.status}</Badge></td>
                    <td>{j.attempts}/{j.max_attempts}</td>
                    <td className="max-w-xs text-xs">{j.external_url ? <a className="break-all text-brand underline" href={j.external_url} target="_blank" rel="noreferrer">{j.external_url}</a> : <span className="text-red-500">{j.last_error}</span>}</td>
                    <td className="whitespace-nowrap space-x-1">
                      {j.status === "held" && j.platform === "tiktok" && j.social_account_id && <button className="btn btn-primary" onClick={() => setTt(j)}><ShieldCheck className="h-4 w-4" />Confirm</button>}
                      {j.status === "awaiting_manual" && <a className="btn btn-ghost" title="Download package" href={`/api/videos/${j.video_id}/export?platform=${j.platform}`}><Download className="h-4 w-4" /></a>}
                      {!["published", "processing", "cancelled"].includes(j.status) && <button className="btn btn-ghost" title="I uploaded it manually" onClick={() => setManual({ ...j, url: "" })}><CheckCircle2 className="h-4 w-4" /></button>}
                      {j.status === "failed" && <button className="btn btn-ghost" title="Retry" onClick={() => act("r" + j.id, () => api.post(`/publishing/jobs/${j.id}/retry`), "Retry scheduled")}><RotateCcw className="h-4 w-4" /></button>}
                      {["scheduled", "held", "awaiting_manual", "failed"].includes(j.status) && <button className="btn btn-ghost" title="Reschedule" onClick={() => setResched({ ...j, when: toLocalInput(j.scheduled_at, tz) })}><CalendarClock className="h-4 w-4" /></button>}
                      <button className="btn btn-ghost" title="History" onClick={() => setHist(j)}><History className="h-4 w-4" /></button>
                      {!["published", "processing", "cancelled"].includes(j.status) && <button className="btn btn-danger" title="Cancel" onClick={() => confirm("Cancel this publishing job?") && act("c" + j.id, () => api.post(`/publishing/jobs/${j.id}/cancel`), "Cancelled")}><Ban className="h-4 w-4" /></button>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Modal open={!!manual} onClose={() => setManual(null)} title="Confirm manual upload">
        {manual && <div className="space-y-3">
          <p className="text-sm text-mute">Paste the URL of the live post on {manual.platform}. It is stored as proof; the job becomes "published" only with a URL.</p>
          <Field label="Post URL"><input className="input" placeholder="https://" value={manual.url} onChange={(e) => setManual({ ...manual, url: e.target.value })} /></Field>
          <div className="flex justify-end gap-2"><button className="btn btn-ghost" onClick={() => setManual(null)}>Cancel</button>
            <button className="btn btn-primary" disabled={!/^https?:\/\//.test(manual.url)} onClick={async () => { if (await run("m", () => api.post(`/publishing/jobs/${manual.id}/manual-published`, { url: manual.url }), "Marked as published")) { setManual(null); jobs.reload(); } }}>Confirm</button></div>
        </div>}
      </Modal>

      <Modal open={!!resched} onClose={() => setResched(null)} title="Reschedule">
        {resched && <div className="space-y-3">
          <Field label={`New time (${tz})`}><input type="datetime-local" className="input" value={resched.when} onChange={(e) => setResched({ ...resched, when: e.target.value })} /></Field>
          <div className="flex justify-end gap-2"><button className="btn btn-ghost" onClick={() => setResched(null)}>Cancel</button>
            <button className="btn btn-primary" onClick={async () => { if (await run("rs", () => api.post(`/publishing/jobs/${resched.id}/reschedule`, { scheduled_at: fromLocalInput(resched.when, tz) }), "Rescheduled")) { setResched(null); jobs.reload(); } }}>Save</button></div>
        </div>}
      </Modal>

      {hist && <HistoryModal job={hist} onClose={() => setHist(null)} />}
      {tt && <TikTokConfirm job={tt} onClose={(ok) => { setTt(null); if (ok) jobs.reload(); }} />}
    </>
  );
}

function HistoryModal({ job, onClose }: { job: any; onClose: () => void }) {
  const { data, loading, error } = useApi<any[]>(`/publishing/jobs/${job.id}/history`);
  const tz = useTz();
  return (
    <Modal open onClose={onClose} title="Job history" wide>
      <ErrorBox error={error} />
      {loading ? <Spinner /> : !data?.length ? <Empty>No events yet.</Empty> : (
        <table className="tbl"><thead><tr><th>Time</th><th>Event</th><th>Detail</th></tr></thead><tbody>
          {data.map((h) => <tr key={h.id}><td className="whitespace-nowrap">{fmtDate(h.created_at, tz)}</td><td>{h.event}</td><td className="text-xs"><code className="break-all">{JSON.stringify(h.detail)}</code></td></tr>)}
        </tbody></table>
      )}
    </Modal>
  );
}

/** TikTok's Content Sharing Guidelines: show creator info, let the user pick privacy, require consent. */
function TikTokConfirm({ job, onClose }: { job: any; onClose: (ok: boolean) => void }) {
  const { data, loading, error } = useApi<any>(`/publishing/jobs/${job.id}/tiktok-options`);
  const [privacy, setPrivacy] = useState("");
  const [noComment, setNoComment] = useState(false);
  const [consent, setConsent] = useState(false);
  const { busy, run } = useAction();
  return (
    <Modal open onClose={() => onClose(false)} title="Post to TikTok">
      <ErrorBox error={error} />
      {loading ? <Spinner /> : data && <div className="space-y-3 text-sm">
        <div className="flex items-center gap-3">
          {data.creator_avatar_url && <img src={data.creator_avatar_url} alt="" className="h-10 w-10 rounded-full" />}
          <div><div className="font-medium">{data.creator_nickname}</div><div className="text-xs text-mute">@{data.creator_username}</div></div>
        </div>
        <div className="font-medium">{job.video_title}</div>
        {data.max_video_post_duration_sec && <div className="text-xs text-mute">This account can post videos up to {data.max_video_post_duration_sec}s.</div>}
        <Field label="Who can view this video">
          <select className="input" value={privacy} onChange={(e) => setPrivacy(e.target.value)}>
            <option value="" disabled>Select privacy</option>
            {(data.privacy_level_options || []).map((p: string) => <option key={p} value={p}>{p.replace(/_/g, " ").toLowerCase()}</option>)}
          </select>
        </Field>
        <Toggle checked={!noComment} onChange={(v) => setNoComment(!v)} label={data.comment_disabled ? "Comments are disabled on this account" : "Allow comments"} />
        <p className="text-xs text-mute">This content is labelled as AI-generated on TikTok.</p>
        <label className="flex items-start gap-2"><input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} className="mt-1" />
          <span>By posting, I agree to TikTok&apos;s <a className="underline" href="https://www.tiktok.com/legal/page/global/music-usage-confirmation/en" target="_blank" rel="noreferrer">Music Usage Confirmation</a>.</span></label>
        <p className="text-xs text-mute">It can take a few minutes for the post to process and appear on the profile.</p>
        <div className="flex justify-end gap-2">
          <button className="btn btn-ghost" onClick={() => onClose(false)}>Cancel</button>
          <button className="btn btn-primary" disabled={!privacy || !consent || busy === "t"} onClick={async () => {
            if (await run("t", () => api.post(`/publishing/jobs/${job.id}/confirm`, { privacy_level: privacy, disable_comment: noComment || !!data.comment_disabled, consent }), "Confirmed. It will post at its scheduled time.")) onClose(true);
          }}>Confirm post</button>
        </div>
      </div>}
    </Modal>
  );
}
