"""Phases 9-11: uploader protocol logic against stubbed HTTP (no network). These verify that a job is
only marked published when the platform response confirms it, and that failures retry with backoff."""
import datetime as dt
from pathlib import Path

import httpx
import pytest

from app.providers.publishers import meta, tiktok, youtube
from app.providers.publishers.base import FatalError, PublishContext, RetryableError


def ctx(tmp_path: Path, platform="youtube", size=3 * 1024 * 1024, **kw) -> PublishContext:
    f = tmp_path / "v.mp4"
    f.write_bytes(b"\0" * size)
    return PublishContext(platform=platform, account_external_id="acc1", account_meta=kw.get("meta", {}),
                          access_token="tok", video_path=f, title="Title", description="Desc #tag", tags=["a"],
                          hashtags=["#tag"], category="Education", language="en", thumbnail_path=None,
                          aspect_ratio="9:16", duration=30, state={}, options=kw.get("options", {}))


def R(status, json=None, headers=None, url="https://x"):
    return httpx.Response(status, json=json, headers=headers, request=httpx.Request("GET", url))


def test_youtube_resumable_upload(tmp_path, monkeypatch):
    calls = []

    def post(url, **kw):
        calls.append(("POST", url))
        assert kw["params"]["uploadType"] == "resumable"
        assert kw["json"]["status"]["containsSyntheticMedia"] is True
        return R(200, headers={"Location": "https://upload/session1"})

    puts = iter([R(308, headers={"Range": "bytes=0-8388607"}), R(200, json={"id": "VID123",
                                                                                "status": {"uploadStatus": "uploaded"}})])

    def put(url, **kw):
        calls.append(("PUT", kw["headers"]["Content-Range"]))
        return next(puts)

    monkeypatch.setattr(youtube.httpx, "post", post)
    monkeypatch.setattr(youtube.httpx, "put", put)
    c = ctx(tmp_path, size=10 * 1024 * 1024)
    out = youtube.publish(c)
    # uploaded, but only published once YouTube has processed it
    assert out.status == "processing" and c.state["video_id"] == "VID123" and "session_url" not in c.state
    assert calls[1][1] == "bytes 0-8388607/10485760" and calls[2][1] == "bytes 8388608-10485759/10485760"
    monkeypatch.setattr(youtube.httpx, "get", lambda url, **kw: R(200, json={"items": [
        {"id": "VID123", "status": {"uploadStatus": "processed", "privacyStatus": "public"}}]}))
    out = youtube.publish(c)
    assert out.status == "published" and out.external_id == "VID123"
    assert out.url == "https://www.youtube.com/shorts/VID123"


def test_youtube_quota_error_is_retryable(tmp_path, monkeypatch):
    monkeypatch.setattr(youtube.httpx, "post", lambda url, **kw: R(403, json={"error": {"message": "quotaExceeded"}}))
    with pytest.raises(RetryableError):
        youtube.publish(ctx(tmp_path))


def test_tiktok_chunk_plan_rules():
    assert tiktok.chunk_plan(3 * 1024 * 1024) == (3 * 1024 * 1024, 1)        # < 5 MB: whole file
    chunk, n = tiktok.chunk_plan(47 * 1024 * 1024)
    assert 5 * 1024 * 1024 <= chunk <= 64 * 1024 * 1024 and n == 47 * 1024 * 1024 // chunk
    last = 47 * 1024 * 1024 - chunk * (n - 1)
    assert last <= 128 * 1024 * 1024


def test_tiktok_direct_post_flow(tmp_path, monkeypatch):
    seq = iter([
        R(200, json={"data": {"privacy_level_options": ["SELF_ONLY", "PUBLIC_TO_EVERYONE"],
                              "max_video_post_duration_sec": 600}, "error": {"code": "ok"}}),
        R(200, json={"data": {"publish_id": "pub1", "upload_url": "https://up/1"}, "error": {"code": "ok"}}),
        R(200, json={"data": {"status": "PUBLISH_COMPLETE", "publicaly_available_post_id": [7311]},
                     "error": {"code": "ok"}}),
    ])
    bodies = []

    def post(url, **kw):
        bodies.append(kw.get("json"))
        return next(seq)

    monkeypatch.setattr(tiktok.httpx, "post", post)
    monkeypatch.setattr(tiktok.httpx, "put", lambda url, **kw: R(201))
    out = tiktok.publish(ctx(tmp_path, "tiktok", meta={"username": "me"},
                             options={"privacy_level": "PUBLIC_TO_EVERYONE"}))
    assert bodies[1]["post_info"]["is_aigc"] is True and bodies[1]["source_info"]["source"] == "FILE_UPLOAD"
    assert out.status == "published" and out.url == "https://www.tiktok.com/@me/video/7311"


def test_tiktok_unaudited_is_fatal_with_guidance(tmp_path, monkeypatch):
    seq = iter([R(200, json={"data": {"privacy_level_options": ["PUBLIC_TO_EVERYONE"]}, "error": {"code": "ok"}}),
                R(403, json={"error": {"code": "unaudited_client_can_only_post_to_private_accounts", "message": ""}})])
    monkeypatch.setattr(tiktok.httpx, "post", lambda url, **kw: next(seq))
    with pytest.raises(FatalError, match="not audited"):
        tiktok.publish(ctx(tmp_path, "tiktok", options={"privacy_level": "PUBLIC_TO_EVERYONE"}))


def test_instagram_waits_for_processing(tmp_path, monkeypatch):
    posts = iter([R(200, json={"id": "C1", "uri": "https://rupload.facebook.com/ig-api-upload/v25.0/C1"}),
                  R(200, json={"success": True})])
    monkeypatch.setattr(meta.httpx, "post", lambda url, **kw: next(posts))
    monkeypatch.setattr(meta.httpx, "get", lambda url, **kw: R(200, json={"status_code": "IN_PROGRESS"}))
    c = ctx(tmp_path, "instagram")
    out = meta.publish_instagram(c)
    assert out.status == "processing" and c.state["container_id"] == "C1" and c.state["uploaded"]
    # next poll: finished -> publish -> permalink
    gets = iter([R(200, json={"status_code": "FINISHED"}), R(200, json={"permalink": "https://instagram.com/reel/X"})])
    monkeypatch.setattr(meta.httpx, "get", lambda url, **kw: next(gets))
    monkeypatch.setattr(meta.httpx, "post", lambda url, **kw: R(200, json={"id": "M9"}))
    out = meta.publish_instagram(c)
    assert out.status == "published" and out.external_id == "M9" and out.url.endswith("/reel/X")


def test_facebook_reel_published_only_when_complete(tmp_path, monkeypatch):
    posts = iter([R(200, json={"video_id": "FV1"}), R(200, json={"success": True}), R(200, json={"success": True})])
    monkeypatch.setattr(meta.httpx, "post", lambda url, **kw: next(posts))
    monkeypatch.setattr(meta.httpx, "get", lambda url, **kw: R(200, json={"status": {
        "video_status": "processing", "publishing_phase": {"status": "not_started"}}}))
    c = ctx(tmp_path, "facebook")
    assert meta.publish_facebook(c).status == "processing"
    monkeypatch.setattr(meta.httpx, "get", lambda url, **kw: R(200, json={
        "status": {"video_status": "ready", "publishing_phase": {"status": "complete"}},
        "permalink_url": "/reel/FV1"}))
    out = meta.publish_facebook(c)
    assert out.status == "published" and out.url == "https://www.facebook.com/reel/FV1"


def test_publish_job_retries_then_fails(monkeypatch, uid):
    """End-to-end job state machine with a connected account and a platform that keeps erroring."""
    from app.core.security import encrypt_secret
    from app.db.models import (Channel, ChannelSettings, OAuthToken, Organization, PublishingJob, SocialAccount,
                               Video)
    from app.db.session import system_session
    from app.services import publishing

    with system_session() as s:
        org = Organization(name="Pub")
        s.add(org)
        s.flush()
        ch = Channel(org_id=org.id, name="c", niche="n")
        s.add(ch)
        s.flush()
        s.add(ChannelSettings(channel_id=ch.id, org_id=org.id))
        acc = SocialAccount(org_id=org.id, platform="youtube", external_id=uid(), name="YT")
        s.add(acc)
        s.flush()
        s.add(OAuthToken(org_id=org.id, social_account_id=acc.id, access_token_enc=encrypt_secret("tok"),
                         expires_at=dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)))
        v = Video(org_id=org.id, channel_id=ch.id, status="scheduled", file_path="x.mp4", aspect_ratio="9:16")
        s.add(v)
        s.flush()
        job = PublishingJob(org_id=org.id, video_id=v.id, social_account_id=acc.id, platform="youtube",
                            scheduled_at=dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1),
                            idempotency_key=f"t:{uid()}", max_attempts=2)
        s.add(job)
        s.flush()
        jid = job.id

    def boom(c):
        raise RetryableError("YouTube: temporary error 503")

    monkeypatch.setitem(publishing.PUBLISHERS, "youtube", boom)
    assert publishing.publish_job(jid) == "scheduled"           # attempt 1 -> retry later
    with system_session() as s:
        j = s.get(PublishingJob, jid)
        assert j.next_attempt_at > dt.datetime.now(dt.UTC) and j.status == "scheduled"
        j.next_attempt_at = None
    assert publishing.publish_job(jid) == "failed"              # attempt 2 -> out of retries
    with system_session() as s:
        j = s.get(PublishingJob, jid)
        assert j.external_url is None and j.published_at is None  # never marked published


def test_facebook_long_landscape_video_goes_to_page_videos(tmp_path, monkeypatch):
    sent = []

    def post(url, **kw):
        sent.append((url, kw.get("data", {}), sorted((kw.get("files") or {}).keys())))
        return R(200, json={"id": "PV7"})
    monkeypatch.setattr(meta.httpx, "post", post)
    monkeypatch.setattr(meta.httpx, "get", lambda url, **kw: R(200, json={"status": {"video_status": "processing"}}))
    c = ctx(tmp_path, "facebook")
    c.aspect_ratio, c.duration = "16:9", 240
    out = meta.publish_facebook(c)
    assert out.status == "processing" and sent[0][0].endswith("/acc1/videos") and "graph-video" in sent[0][0]
    assert sent[0][1]["title"] == "Title" and sent[0][2] == ["source"]
    monkeypatch.setattr(meta.httpx, "get", lambda url, **kw: R(200, json={
        "status": {"video_status": "ready"}, "permalink_url": "/bodyscribe/videos/PV7/"}))
    out = meta.publish_facebook(c)   # second attempt only checks, never uploads twice
    assert len(sent) == 1 and out.status == "published" and out.url.endswith("/videos/PV7/")
