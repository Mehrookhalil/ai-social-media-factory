"""Stage 7: social integrations (YouTube processing/rejection, TikTok drafts, webhooks, account health)."""
import datetime as dt
import hashlib
import hmac
import json
import time
import uuid

import httpx
import pytest

from app.providers.publishers import tiktok, youtube
from app.providers.publishers.base import FatalError
from test_publishers import R, ctx


def test_youtube_rejection_is_fatal_and_clears_state(tmp_path, monkeypatch):
    c = ctx(tmp_path)
    c.state.update({"video_id": "V1", "uploaded_at": dt.datetime.now(dt.UTC).isoformat()})
    monkeypatch.setattr(youtube.httpx, "get", lambda url, **kw: R(200, json={"items": [
        {"id": "V1", "status": {"uploadStatus": "rejected", "rejectionReason": "duplicate"}}]}))
    with pytest.raises(FatalError, match="duplicate"):
        youtube.publish(c)
    assert "video_id" not in c.state   # a retry uploads again


def test_youtube_slow_processing_gives_up_waiting(tmp_path, monkeypatch):
    c = ctx(tmp_path)
    c.state.update({"video_id": "V2", "uploaded_at": (dt.datetime.now(dt.UTC) - dt.timedelta(hours=1)).isoformat()})
    monkeypatch.setattr(youtube.httpx, "get", lambda url, **kw: R(200, json={"items": [
        {"id": "V2", "status": {"uploadStatus": "uploaded"}}]}))
    out = youtube.publish(c)
    assert out.status == "published" and "still processing" in out.note


def test_youtube_per_post_privacy(tmp_path, monkeypatch):
    seen = {}

    def post(url, **kw):
        seen.update(kw["json"]["status"])
        return R(200, headers={"Location": "https://upload/s"})

    monkeypatch.setattr(youtube.httpx, "post", post)
    monkeypatch.setattr(youtube.httpx, "put", lambda url, **kw: R(200, json={"id": "V3"}))
    youtube.publish(ctx(tmp_path, meta={"privacy": "public"}, options={"privacy": "unlisted"}))
    assert seen["privacyStatus"] == "unlisted"


def test_tiktok_inbox_draft_waits_for_creator(tmp_path, monkeypatch):
    urls = []
    seq = iter([R(200, json={"data": {"publish_id": "p9", "upload_url": "https://up/9"}, "error": {"code": "ok"}}),
                R(200, json={"data": {"status": "SEND_TO_USER_INBOX"}, "error": {"code": "ok"}})])

    def post(url, **kw):
        urls.append((url, kw.get("json")))
        return next(seq)

    monkeypatch.setattr(tiktok.httpx, "post", post)
    monkeypatch.setattr(tiktok.httpx, "put", lambda url, **kw: R(201))
    c = ctx(tmp_path, "tiktok", options={"tiktok_mode": "inbox"})
    out = tiktok.publish(c)
    assert urls[0][0].endswith("/post/publish/inbox/video/init/") and "post_info" not in urls[0][1]
    assert out.status == "awaiting_user" and c.state["mode"] == "inbox"


def _job_with_account(uid, platform="tiktok", **acc_kw):
    from app.core.security import encrypt_secret
    from app.db.models import Channel, ChannelSettings, OAuthToken, Organization, PublishingJob, SocialAccount, Video
    from app.db.session import system_session
    with system_session() as s:
        org = Organization(name="Int")
        s.add(org)
        s.flush()
        ch = Channel(org_id=org.id, name="c", niche="n")
        s.add(ch)
        s.flush()
        s.add(ChannelSettings(channel_id=ch.id, org_id=org.id))
        acc = SocialAccount(org_id=org.id, platform=platform, external_id=uid(), name="Acc", **acc_kw)
        s.add(acc)
        s.flush()
        s.add(OAuthToken(org_id=org.id, social_account_id=acc.id, access_token_enc=encrypt_secret("tok"),
                         expires_at=dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)))
        v = Video(org_id=org.id, channel_id=ch.id, status="scheduled", file_path="x.mp4", aspect_ratio="9:16")
        s.add(v)
        s.flush()
        job = PublishingJob(org_id=org.id, video_id=v.id, social_account_id=acc.id, platform=platform,
                            scheduled_at=dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1),
                            idempotency_key=f"t:{uid()}")
        s.add(job)
        s.flush()
        return org.id, acc.id, job.id


def test_awaiting_user_job_is_polled_then_published(monkeypatch, uid):
    from app.db.models import PublishingJob
    from app.db.session import system_session
    from app.providers.publishers.base import PublishOutcome
    from app.services import publishing

    org_id, acc_id, job_id = _job_with_account(uid)
    outcomes = iter([PublishOutcome("awaiting_user", state={"publish_id": "PX", "uploaded": True},
                                    check_after_sec=1800, note="Draft sent")])
    monkeypatch.setitem(publishing.PUBLISHERS, "tiktok", lambda c: next(outcomes))
    assert publishing.publish_job(job_id) == "awaiting_user"
    with system_session() as s:
        j = s.get(PublishingJob, job_id)
        assert j.attempts == 0 and j.platform_state["publish_id"] == "PX" and j.platform_state["awaiting_since"]
        assert j.next_attempt_at > dt.datetime.now(dt.UTC) + dt.timedelta(minutes=20)
        j.next_attempt_at = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)
    assert job_id in publishing.claim_due_jobs(limit=50)
    monkeypatch.setitem(publishing.PUBLISHERS, "tiktok",
                        lambda c: PublishOutcome("published", "77", "https://www.tiktok.com/@me/video/77", state=c.state))
    assert publishing.publish_job(job_id) == "published"


def test_awaiting_user_gives_up_after_a_week(monkeypatch, uid):
    from app.db.models import PublishingJob
    from app.db.session import system_session
    from app.providers.publishers.base import PublishOutcome
    from app.services import publishing

    _, _, job_id = _job_with_account(uid)
    old = (dt.datetime.now(dt.UTC) - dt.timedelta(days=8)).isoformat()
    with system_session() as s:
        s.get(PublishingJob, job_id).platform_state = {"publish_id": "P", "uploaded": True, "awaiting_since": old}
    monkeypatch.setitem(publishing.PUBLISHERS, "tiktok",
                        lambda c: PublishOutcome("awaiting_user", state=c.state, check_after_sec=1800))
    assert publishing.publish_job(job_id) == "awaiting_manual"


def _sign(secret: str, raw: bytes, t: int | None = None) -> str:
    t = t or int(time.time())
    return f"t={t},s=" + hmac.new(secret.encode(), f"{t}.".encode() + raw, hashlib.sha256).hexdigest()


def test_tiktok_signature_rules():
    from app.api.integrations import verify_tiktok_signature
    raw = b'{"event":"x"}'
    assert verify_tiktok_signature(_sign("sec", raw), raw, "sec")
    assert not verify_tiktok_signature(_sign("other", raw), raw, "sec")
    assert not verify_tiktok_signature(_sign("sec", raw, int(time.time()) - 900), raw, "sec")   # replay
    assert not verify_tiktok_signature(None, raw, "sec")


def test_tiktok_webhook_nudges_job_and_handles_deauth(monkeypatch, uid):
    from fastapi.testclient import TestClient
    from app.api import integrations as api_int
    from app.db.models import PublishingJob, SocialAccount
    from app.db.session import system_session
    from app.main import app
    from app.services.platform import PlatformApp

    monkeypatch.setattr(api_int, "platform_app", lambda p: PlatformApp("ck", "sec", "env"))
    org_id, acc_id, job_id = _job_with_account(uid)
    later = dt.datetime.now(dt.UTC) + dt.timedelta(minutes=30)
    with system_session() as s:
        j = s.get(PublishingJob, job_id)
        j.status, j.next_attempt_at = "awaiting_user", later
        j.platform_state = {"publish_id": "PUB-W", "uploaded": True}
        open_id = s.get(SocialAccount, acc_id).external_id
    c = TestClient(app)
    raw = json.dumps({"client_key": "ck", "event": "post.publish.complete", "create_time": 1,
                      "user_openid": open_id, "content": json.dumps({"publish_id": "PUB-W"})}).encode()
    assert c.post("/api/webhooks/tiktok", content=raw, headers={"TikTok-Signature": "t=1,s=bad"}).status_code == 401
    r = c.post("/api/webhooks/tiktok", content=raw, headers={"TikTok-Signature": _sign("sec", raw)})
    assert r.status_code == 200 and r.json()["jobs"] == 1
    with system_session() as s:
        j = s.get(PublishingJob, job_id)
        assert j.status == "awaiting_user" and j.next_attempt_at < later   # re-checked via API, not trusted
    raw = json.dumps({"client_key": "ck", "event": "authorization.removed", "user_openid": open_id,
                      "content": json.dumps({"reason": 1})}).encode()
    assert c.post("/api/webhooks/tiktok", content=raw, headers={"TikTok-Signature": _sign("sec", raw)}).status_code == 200
    with system_session() as s:
        assert s.get(SocialAccount, acc_id).status == "expired"


def test_account_health_states(uid):
    from app.db.models import OAuthToken, SocialAccount
    from app.db.session import system_session
    from app.services.integrations import account_health
    from sqlalchemy import select

    _, acc_id, _ = _job_with_account(uid, platform="youtube", scopes=["https://www.googleapis.com/auth/youtube.readonly"])
    with system_session() as s:
        acc = s.get(SocialAccount, acc_id)
        h = account_health(s, acc, {})
        assert h["state"] == "action_required" and "youtube.upload" in h["message"]
        acc.scopes = ["https://www.googleapis.com/auth/youtube.upload"]
        tok = s.scalar(select(OAuthToken).where(OAuthToken.social_account_id == acc.id))
        tok.expires_at = dt.datetime.now(dt.UTC) + dt.timedelta(days=2)   # no refresh token: ends in 2 days
        assert account_health(s, acc, {})["state"] == "expiring"
        tok.expires_at = dt.datetime.now(dt.UTC) + dt.timedelta(days=60)
        assert account_health(s, acc, {})["state"] == "connected"
        acc.status = "expired"
        assert account_health(s, acc, {})["action"] == "reconnect"


def test_check_accounts_marks_revoked(monkeypatch, uid):
    from app.db.models import SocialAccount
    from app.db.session import system_session
    from app.providers.publishers.base import AuthError
    from app.services import integrations

    org_id, acc_id, _ = _job_with_account(uid, platform="facebook")

    def boom(token, page):
        raise AuthError("Facebook: token invalid (code 190)")

    monkeypatch.setattr(integrations.meta, "fb_page_stats", boom)
    with system_session() as s:
        res = integrations.check_accounts(s, org_id)
    assert res["expired"] == 1
    with system_session() as s:
        assert s.get(SocialAccount, acc_id).status == "expired"


def test_post_options_and_status_page(uid):
    """Per-post YouTube visibility and TikTok draft mode are saved on the job; drafts skip the privacy hold."""
    import uuid as _uuid
    from app.db.models import PublishingJob, SocialAccount, Video
    from app.db.session import system_session
    from test_api_flow import H, make_channel, new_client

    c = new_client(uid)
    ch = make_channel(c)
    org = _uuid.UUID(ch["org_id"])
    with system_session() as s:
        v = Video(org_id=org, channel_id=_uuid.UUID(ch["id"]), status="ready", aspect_ratio="9:16",
                  file_path="videos/x.mp4", title="T", qc={"passed": True, "errors": [], "platforms": {}})
        yt = SocialAccount(org_id=org, platform="youtube", external_id=uid(), name="YT")
        tt = SocialAccount(org_id=org, platform="tiktok", external_id=uid(), name="TT", meta={"require_confirmation": True})
        s.add_all([v, yt, tt])
        s.flush()
        vid, ids = str(v.id), [str(yt.id), str(tt.id)]
    r = c.post(f"/api/videos/{vid}/post-now", json={"account_ids": ids, "youtube_privacy": "unlisted",
                                                     "tiktok_mode": "inbox"}, headers=H)
    assert r.status_code == 200, r.text
    with system_session() as s:
        jobs = {j.platform: j for j in s.query(PublishingJob).filter(PublishingJob.video_id == _uuid.UUID(vid))}
        assert jobs["youtube"].platform_state["options"] == {"privacy": "unlisted"}
        assert jobs["tiktok"].platform_state["options"] == {"tiktok_mode": "inbox"}
        assert jobs["tiktok"].status == "scheduled"          # a draft needs no privacy confirmation here
    st = c.get("/api/integrations", headers=H).json()
    assert [p["platform"] for p in st["platforms"]] == ["youtube", "facebook", "instagram", "tiktok"]
    yt_row = st["platforms"][0]
    assert yt_row["accounts"][0]["state"] == "error"          # no token stored -> reconnect
    assert c.put("/api/admin/integrations/approvals", json={"tiktok_audited": True}, headers=H).status_code in (200, 403)
