"""Public SaaS safety: platform-wide developer apps, no customer-controlled server addresses (SSRF),
owner-only server changes, and crash-safe publishing state (no duplicate uploads)."""
import datetime as dt
import urllib.parse as up
from pathlib import Path

from sqlalchemy import delete, update
from fastapi.testclient import TestClient

from app.db.models import (AIProvider, Channel, Organization, PublishingJob, SocialAccount, SystemSetting, User,
                           Video)
from app.db.session import system_session
from test_api_flow import H, new_client


def make_owner(c: TestClient) -> None:
    email = c.get("/api/auth/me").json()["email"]
    with system_session() as s:
        s.execute(update(User).where(User.email == email).values(is_superadmin=True))


def clear_platform_apps():
    with system_session() as s:
        s.execute(delete(SystemSetting).where(SystemSetting.key.like("platform_app:%")))


def test_platform_keys_are_shared_and_owner_only(uid):
    clear_platform_apps()
    owner, customer = new_client(uid, "Platform"), new_client(uid, "Customer")
    make_owner(owner)

    assert customer.put("/api/platform-config/meta", json={"client_id": "x", "client_secret": "y"},
                        headers=H).status_code == 403
    cfg = customer.get("/api/platform-config").json()["meta"]
    assert cfg["configured"] is False and cfg["editable"] is False
    r = customer.post("/api/accounts/connect/facebook", headers=H)
    assert r.status_code >= 400 and "platform administrator" in r.text

    r = owner.put("/api/platform-config/meta", json={"client_id": "app123", "client_secret": "s3cret"}, headers=H)
    assert r.status_code == 200 and r.json()["enabled"] is True

    # The customer's workspace now connects through the platform's app, without seeing its keys.
    cfg = customer.get("/api/platform-config").json()["meta"]
    assert cfg["configured"] is True and cfg["client_id"] == "" and cfg["editable"] is False
    r = customer.post("/api/accounts/connect/facebook", headers=H)
    assert r.status_code == 200, r.text
    assert up.parse_qs(up.urlparse(r.json()["url"]).query)["client_id"] == ["app123"]
    assert "s3cret" not in customer.get("/api/platform-config").text
    clear_platform_apps()


def test_customer_cannot_set_server_urls(uid, monkeypatch):
    c = new_client(uid, "Attacker")
    provs = c.get("/api/providers").json()
    assert all(p["kind"] != "platform" for p in provs)
    ollama = next(p for p in provs if p["name"] == "ollama")
    assert ollama["server_managed"] is True and "url" not in ollama["config"]

    r = c.put(f"/api/providers/{ollama['id']}", headers=H,
              json={"enabled": True, "config": {"url": "http://169.254.169.254/", "model": "llama3.2:latest"}})
    assert r.status_code == 200, r.text
    assert "url" not in r.json()["config"] and r.json()["config"]["model"] == "llama3.2:latest"
    with system_session() as s:
        row = s.get(AIProvider, ollama["id"])
        assert "169.254" not in str(row.config)
        # Even a URL already stored in the row (from before this fix) is ignored for customer workspaces.
        row.config = {**row.config, "url": "http://169.254.169.254/"}

    called = []
    from app.providers.llm import ollama as ollama_mod
    monkeypatch.setattr(ollama_mod.OllamaProvider, "list_models", lambda self: called.append(self.url) or [])
    c.post(f"/api/providers/{ollama['id']}/test", headers=H)
    assert called and "169.254" not in called[0]

    sd = next(p for p in provs if p["name"] == "local_sd")
    out = c.post(f"/api/providers/{sd['id']}/test", headers=H).json()
    assert out["ok"] is False and "platform administrator" in out["message"]

    health = c.get("/api/health").json()
    assert "storage_dir" not in health


def test_owner_workspace_may_use_custom_ollama_url(uid, monkeypatch):
    c = new_client(uid, "Owner")
    make_owner(c)
    ollama = next(p for p in c.get("/api/providers").json() if p["name"] == "ollama")
    assert ollama["server_managed"] is False
    r = c.put(f"/api/providers/{ollama['id']}", headers=H,
              json={"enabled": True, "config": {"url": "http://host.docker.internal:11434"}})
    assert r.json()["config"]["url"] == "http://host.docker.internal:11434"


def test_voice_downloads_are_owner_only(uid, monkeypatch):
    c = new_client(uid, "NoDownloads")
    from app.providers.tts import engine as tts
    monkeypatch.setattr(tts, "start_kokoro_download", lambda: True)
    assert c.post("/api/voices/engines/kokoro/download", headers=H).status_code == 403
    assert c.post("/api/voices/en_US-lessac-medium/download", headers=H).status_code == 403
    make_owner(c)
    assert c.post("/api/voices/engines/kokoro/download", headers=H).status_code == 200


def test_upload_session_is_saved_before_a_crash(uid, tmp_path, monkeypatch):
    """A worker that dies mid-upload must resume the same upload session, not start a second upload."""
    from app.services import common, publishing
    monkeypatch.setattr(common, "storage_root", lambda: tmp_path)
    monkeypatch.setattr(publishing, "abs_path", lambda rel: tmp_path / rel)
    (tmp_path / "v.mp4").write_bytes(b"\0" * 1024)
    with system_session() as s:
        org = Organization(name="Pub")
        s.add(org)
        s.flush()
        ch = Channel(org_id=org.id, name="C", niche="Facts")
        s.add(ch)
        s.flush()
        v = Video(org_id=org.id, channel_id=ch.id, title="T", status="scheduled", file_path="v.mp4")
        acc = SocialAccount(org_id=org.id, platform="youtube", external_id=f"yt{uid()}", name="YT")
        s.add_all([v, acc])
        s.flush()
        job = PublishingJob(org_id=org.id, video_id=v.id, social_account_id=acc.id, platform="youtube",
                            scheduled_at=dt.datetime.now(dt.UTC), status="processing",
                            idempotency_key=f"pub:{uid()}", platform_state={"options": {"x": 1}})
        s.add(job)
        s.flush()
        job_id = job.id

    monkeypatch.setattr(publishing, "refresh_if_needed", lambda s, acc: "tok")
    seen = {}

    def crashing_upload(ctx):
        ctx.state["session_url"] = "https://upload.example/session/1"
        with system_session() as s:  # what a restarted worker would read
            seen.update(s.get(PublishingJob, job_id).platform_state)
        raise SystemExit("worker killed mid-upload")

    monkeypatch.setitem(publishing.PUBLISHERS, "youtube", crashing_upload)
    try:
        publishing.publish_job(job_id)
    except SystemExit:
        pass
    assert seen["session_url"] == "https://upload.example/session/1"
    assert seen["options"] == {"x": 1}
    with system_session() as s:
        assert s.get(PublishingJob, job_id).platform_state["session_url"] == "https://upload.example/session/1"
