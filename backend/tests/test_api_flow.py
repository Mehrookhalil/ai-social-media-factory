"""Phases 2-8: auth, tenant isolation over HTTP, channels, scripts, production pipeline, scheduling,
manual-publish fallback, emergency stop and budget guards."""
import datetime as dt
import json
import shutil
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.common import storage_root
from conftest import email_code, signup_body

H = {"X-Factory-Client": "web"}


def new_client(uid, org="Org"):
    c = TestClient(app)
    email = f"user{uid()}@example.com"
    r = c.post("/api/auth/register", json=signup_body(email, account_type="company", company_name=org), headers=H)
    assert r.status_code == 200, r.text
    r = c.post("/api/auth/verify-email", json={"email": email, "code": email_code(email)}, headers=H)
    assert r.status_code == 200, r.text
    return c


@pytest.fixture
def client(uid):
    return new_client(uid)


def make_channel(c, **kw):
    body = {"name": kw.get("name", f"Chan {uuid.uuid4().hex[:5]}"), "niche": kw.get("niche", "Motivation"),
            "language": kw.get("language", "en"), "video_style": kw.get("video_style", "animated"),
            "daily_target": kw.get("daily_target", 2), "default_voice": {"voice_id": "espeak:en-us", "speed": 1.1}}
    r = c.post("/api/channels", json=body, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def test_auth_required_and_csrf(client):
    assert TestClient(app).get("/api/channels").status_code == 401
    r = client.post("/api/channels", json={"name": "x", "niche": "y"})  # no X-Factory-Client header
    assert r.status_code == 403


def test_login_logout(uid):
    c = TestClient(app)
    email = f"login{uid()}@example.com"
    c.post("/api/auth/register", json=signup_body(email), headers=H)
    c.post("/api/auth/verify-email", json={"email": email, "code": email_code(email)}, headers=H)
    c.post("/api/auth/logout", headers=H)
    assert c.post("/api/auth/login", json={"email": email, "password": "wrong password!"}, headers=H).status_code == 401
    assert c.post("/api/auth/login", json={"email": email, "password": "correct horse 123"}, headers=H).status_code == 200
    me = c.get("/api/auth/me").json()
    assert me["role"] == "owner" and me["organization"]["timezone"] == "Asia/Riyadh"


def test_tenant_isolation_over_api(uid):
    a, b = new_client(uid, "A"), new_client(uid, "B")
    ch = make_channel(a, name="Private A")
    assert all(c["name"] != "Private A" for c in b.get("/api/channels").json())
    assert b.get(f"/api/channels/{ch['id']}").status_code == 404
    assert b.delete(f"/api/channels/{ch['id']}", headers=H).status_code == 404


def test_channel_crud_and_settings(client):
    ch = make_channel(client, name="Finance Daily", niche="Finance")
    assert ch["settings"]["publish_schedule"]["youtube"] == ["09:00", "12:00", "15:00", "18:00"]
    s = dict(ch["settings"])
    s.update(duration_min_sec=20, duration_max_sec=40, aspect_ratio="1:1", publish_schedule={"youtube": ["10:00"]})
    s = {k: v for k, v in s.items() if k not in ("channel_id", "org_id", "updated_at")}
    r = client.put(f"/api/channels/{ch['id']}/settings", json=s, headers=H)
    assert r.status_code == 200 and r.json()["aspect_ratio"] == "1:1"
    bad = dict(s, publish_schedule={"youtube": ["25:00"]})
    assert client.put(f"/api/channels/{ch['id']}/settings", json=bad, headers=H).status_code == 422
    assert client.delete(f"/api/channels/{ch['id']}", headers=H).status_code == 200


def test_twenty_channels_supported(client):
    for i in range(20):
        make_channel(client, name=f"Bulk {i}", daily_target=0)
    assert len(client.get("/api/channels").json()) >= 20


def test_manual_script_checks(client):
    ch = make_channel(client, niche="Cryptocurrency")
    text = "This coin offers guaranteed returns and is totally risk-free. Buy now before it is too late."
    r = client.post("/api/scripts", json={"channel_id": ch["id"], "title": "Bad", "text": text}, headers=H)
    assert r.status_code == 200
    sc = r.json()
    assert sc["status"] == "needs_review" and sc["checks"]["safety_issues"]
    good = "Here is a calm way to think about saving. Start small, automate it, and review once a month."
    r = client.post("/api/scripts", json={"channel_id": ch["id"], "title": "Good", "text": good}, headers=H)
    assert r.json()["status"] == "approved"
    r = client.post("/api/scripts", json={"channel_id": ch["id"], "title": "Dup", "text": good}, headers=H)
    assert r.json()["status"] == "needs_review"  # duplicate detected


def test_ollama_script_generation(client, monkeypatch):
    """Topic + script generation through the Ollama provider (HTTP layer stubbed with Ollama's response shape)."""
    ch = make_channel(client, niche="Interesting Facts")
    replies = iter([
        {"topics": [{"title": "Why octopuses have three hearts", "angle": "biology surprise", "source_ids": []},
                    {"title": "How honey never spoils", "angle": "chemistry", "source_ids": []}]},
        {"title": "Three Hearts", "hook": "An octopus has three hearts.",
         "scenes": [{"narration": "An octopus has three hearts.", "visual_query": "octopus", "on_screen_text": "3 hearts"},
                    {"narration": "Two pump blood to the gills, one to the body.", "visual_query": "ocean"}],
         "cta": "Follow for more facts."},
    ])

    def fake_post(url, json=None, timeout=None, **kw):
        assert url.endswith("/api/chat") and json["format"]
        body = {"message": {"content": __import__("json").dumps(next(replies))}, "prompt_eval_count": 50, "eval_count": 80}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr("app.providers.llm.ollama.httpx.post", fake_post)
    topics = client.post("/api/topics/generate", json={"channel_id": ch["id"], "count": 2}, headers=H).json()
    assert len(topics) == 2
    sc = client.post("/api/scripts/generate", json={"topic_id": topics[0]["id"]}, headers=H)
    assert sc.status_code == 200, sc.text
    sc = sc.json()
    assert sc["provider"] == "ollama" and len(sc["scenes"]) == 3 and sc["status"] == "approved"


def test_ollama_down_gives_clear_error(client):
    ch = make_channel(client)
    r = client.post("/api/topics/generate", json={"channel_id": ch["id"]}, headers=H)
    assert r.status_code == 422 and "Ollama" in r.json()["detail"]


def test_paid_provider_blocked_in_zero_paid_mode(client):
    provs = client.get("/api/providers").json()
    claude = next(p for p in provs if p["name"] == "claude")
    r = client.put(f"/api/providers/{claude['id']}", json={"enabled": True, "secret": "sk-test"}, headers=H)
    assert r.status_code == 409
    secrets_listed = json.dumps(client.get("/api/providers").json())
    assert "sk-test" not in secrets_listed


def test_full_production_pipeline_and_manual_fallback(client):
    """Script -> espeak narration -> FFmpeg render -> thumbnails -> metadata -> QC -> schedule (manual export)."""
    from app.workers.run import claim_task, finish_task, run_task

    ch = make_channel(client, name="Pipeline", video_style="animated")
    text = ("Small habits compound. Read ten pages every day and in a year you will finish many books. "
            "Start tonight and keep it simple.")
    sc = client.post("/api/scripts", json={"channel_id": ch["id"], "title": "Ten Pages A Day", "text": text},
                     headers=H).json()
    v = client.post("/api/videos", json={"channel_id": ch["id"], "script_id": sc["id"]}, headers=H).json()
    t = claim_task()
    while t and t.payload.get("video_id") != v["id"]:
        finish_task(t, None)
        t = claim_task()
    assert t is not None
    run_task(t)
    finish_task(t, None)
    vid = client.get(f"/api/videos/{v['id']}").json()
    assert vid["status"] == "scheduled", (vid["status"], vid.get("error"), vid.get("hold_reasons"))
    assert vid["qc"]["passed"] and vid["width"] == 1080 and vid["height"] == 1920
    assert len(vid["thumbnails"]) == 3 and {c["platform"] for c in vid["captions"]} == {"youtube", "tiktok", "facebook", "instagram"}
    # No accounts connected -> every platform falls back to manual export, nothing marked published.
    assert vid["jobs"] and all(j["status"] == "awaiting_manual" for j in vid["jobs"])
    assert client.get(f"/api/files/{vid['file_path']}").status_code == 200
    z = client.get(f"/api/videos/{v['id']}/export?platform=tiktok")
    assert z.status_code == 200 and z.headers["content-type"] == "application/zip"
    job = vid["jobs"][0]
    r = client.post(f"/api/publishing/jobs/{job['id']}/manual-published",
                    json={"url": "https://www.youtube.com/watch?v=abc123"}, headers=H)
    assert r.json()["status"] == "published"
    # thumbnail edit
    r = client.post(f"/api/videos/{v['id']}/thumbnails", json={"kind": "youtube", "template": "split",
                                                               "text": "Read 10 Pages"}, headers=H)
    assert r.status_code == 200 and r.json()["template"] == "split"


def test_robotic_fallback_is_visible_and_held(client):
    """Channel asks for a Kokoro voice that is not available: the video is made with eSpeak, labelled as a
    fallback, and held for review instead of being published silently."""
    from app.workers.run import claim_task, finish_task, run_task

    ch = make_channel(client, name="Finance", video_style="animated")
    r = client.put(f"/api/channels/{ch['id']}", json={**{k: ch[k] for k in ("name", "niche", "language", "video_style",
                                                                         "daily_target")},
                                                       "default_voice": {"voice_id": "kokoro:am_michael", "speed": 1.0}},
                   headers=H)
    assert r.status_code == 200, r.text
    assert any(v["id"] == "kokoro:am_michael" and v["engine"] == "kokoro" and not v["installed"]
               for v in client.get("/api/voices").json())
    sc = client.post("/api/scripts", json={"channel_id": ch["id"], "title": "Pay Yourself First",
                                           "text": "Pay yourself first. Save before you spend. Small amounts add up."},
                     headers=H).json()
    v = client.post("/api/videos", json={"channel_id": ch["id"], "script_id": sc["id"]}, headers=H).json()
    t = claim_task()
    while t and t.payload.get("video_id") != v["id"]:
        finish_task(t, None)
        t = claim_task()
    run_task(t)
    finish_task(t, None)
    vid = client.get(f"/api/videos/{v['id']}").json()
    assert vid["voice"]["engine"] == "espeak" and vid["voice"]["requested"] == "kokoro:am_michael"
    assert "kokoro:am_michael" in vid["voice"]["fallback_reason"]
    assert vid["status"] == "held" and any(h.startswith("Voice:") for h in vid["hold_reasons"])
    assert client.post(f"/api/videos/{v['id']}/approve", headers=H).status_code == 200  # operator may accept it
    assert any(p["name"] == "kokoro" for p in client.get("/api/providers").json())


def test_quota_planning_is_idempotent_and_limited(client):
    from app.db.models import Organization
    from app.db.session import system_session
    from app.services.scheduling import plan_production

    make_channel(client, daily_target=7)
    make_channel(client, daily_target=7)
    org_id = client.get("/api/auth/me").json()["organization"]["id"]
    noon = dt.datetime.now(dt.UTC).replace(hour=9, minute=0)  # 12:00 Riyadh
    with system_session() as s:
        org = s.get(Organization, uuid.UUID(org_id))
        first = plan_production(s, org, noon)
        second = plan_production(s, org, noon)
    assert len(first) == 10 and second == []  # org daily limit of 10, no duplicates


def test_emergency_pause_blocks_production(client):
    make_channel(client, daily_target=1)
    assert client.post("/api/automation/pause", json={"paused": True, "reason": "test"}, headers=H).json()["automation_paused"]
    assert client.post("/api/automation/run-now", json={}, headers=H).status_code == 409
    client.post("/api/automation/pause", json={"paused": False}, headers=H)
    assert client.post("/api/automation/run-now", json={}, headers=H).json()["queued"] == 1


def test_dashboard_reports_real_zeroes(client):
    d = client.get("/api/dashboard").json()
    assert d["metrics"]["views"] is None and d["metrics"]["posts_with_data"] == 0  # no fake analytics
    a = client.get("/api/analytics").json()
    assert a["has_data"] is False
    rec = client.get("/api/analytics/recommendations").json()
    assert rec["enough_data"] is False


def test_storage_cleanup():
    assert storage_root().exists()
    shutil.rmtree(storage_root() / "orgs", ignore_errors=True)


def test_music_library_rejects_path_tricks(client):
    files = {"file": ("track.mp3", b"ID3fake", "audio/mpeg")}
    assert client.post("/api/music", files=files, headers=H).status_code == 200
    assert [m["name"] for m in client.get("/api/music").json()] == ["track.mp3"]
    assert client.delete("/api/music/..", headers=H).status_code in (400, 404)
    assert client.delete("/api/music/track.mp3", headers=H).status_code == 200
    assert client.get("/api/music").json() == []


def test_meta_connect_requests_only_scopes_for_target(client):
    """Facebook connect must not ask for Instagram scopes (Meta rejects them unless the app has the
    Instagram use case) or the retired read_insights permission."""
    import urllib.parse as up
    from sqlalchemy import update
    from app.db.models import User
    from app.db.session import system_session
    with system_session() as s:  # platform app keys are platform-wide: only the platform administrator sets them
        s.execute(update(User).where(User.email == client.get("/api/auth/me").json()["email"])
                  .values(is_superadmin=True))
    r = client.put("/api/platform-config/meta", json={"client_id": "123", "client_secret": "s"}, headers=H)
    assert r.status_code == 200, r.text

    def scopes(target):
        r = client.post(f"/api/accounts/connect/{target}", headers=H)
        assert r.status_code == 200, r.text
        url = up.urlparse(r.json()["url"])
        assert url.netloc == "www.facebook.com" and url.path.endswith("/dialog/oauth")
        q = up.parse_qs(url.query)
        assert q["redirect_uri"][0].endswith("/api/oauth/meta/callback")
        return set(q["scope"][0].split(","))

    fb = {"pages_show_list", "pages_read_engagement", "pages_manage_posts", "business_management"}
    assert scopes("facebook") == fb
    assert scopes("meta") == fb
    assert scopes("instagram") == fb | {"instagram_basic", "instagram_content_publish", "instagram_manage_insights"}
