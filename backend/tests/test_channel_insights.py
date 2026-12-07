"""Channel research: analysis runs first on connect, uses only real numbers, and reports missing sources."""
import datetime as dt
import json
import uuid

import httpx
from sqlalchemy import select

from app.core.security import encrypt_secret
from app.db.models import ChannelInsight, ChannelSocialAccount, SocialAccount, OAuthToken, Task
from app.db.session import system_session
from app.providers import research as rs
from app.services import channel_insights as ci
from test_api_flow import H, make_channel, new_client

NOW = dt.datetime(2026, 12, 1, tzinfo=dt.UTC)


def vid(i, title, views, days_ago, dur=600, likes=None, comments=None):
    return {"id": f"v{i}", "title": title, "views": views, "likes": likes if likes is not None else views // 20,
            "comments": comments if comments is not None else views // 100, "duration_sec": dur,
            "published_at": (NOW - dt.timedelta(days=days_ago)).isoformat(), "url": f"https://y/{i}", "tags": []}


def test_parse_suggestions_both_formats():
    assert rs.parse_suggestions('["sleep", ["sleep music", "sleep deprivation"]]') == ["sleep music", "sleep deprivation"]
    jsonp = 'window.google.ac.h(["sleep",[["sleep music",0,[512]],["sleep hacks",0]],{"k":1}])'
    assert rs.parse_suggestions(jsonp) == ["sleep music", "sleep hacks"]
    assert rs.iso_duration_sec("PT1H2M3S") == 3723 and rs.iso_duration_sec("PT45S") == 45 and rs.iso_duration_sec("") is None


def test_new_channel_with_few_videos_is_flagged():
    out = ci.analyze_videos([vid(1, "What happens when you sleep 4 hours", 300, 3)], NOW)
    assert out["video_count"] == 1 and out["median_views"] == 300
    assert any("Only 1 video" in n for n in out["notes"])
    assert out["weakest"] == [] and out["title_patterns"] == []
    empty = ci.analyze_videos([], NOW)
    assert empty["total_views"] is None and "No videos yet" in empty["notes"][0]


def test_top_performers_use_views_per_day_and_patterns_need_groups():
    vids = [vid(1, "Why you wake up at 3am", 9000, 30), vid(2, "Sleep tips", 9000, 300),
            vid(3, "5 foods for deep sleep", 5000, 10, dur=50), vid(4, "Magnesium and sleep", 800, 40),
            vid(5, "How caffeine affects sleep", 1200, 20), vid(6, "7 signs of sleep deprivation", 4000, 15, dur=55),
            vid(7, "Night routine", 100, 60), vid(8, "3 sleep myths", 2500, 25)]
    out = ci.analyze_videos(vids, NOW)
    assert out["top"][0]["id"] == "v3"           # 500 views/day beats an old 9000-view video (30/day)
    assert out["weakest"][0]["id"] == "v7"
    assert out["formats"]["short"]["count"] == 2 and out["formats"]["long"]["count"] == 6
    pats = {p["pattern"]: p for p in out["title_patterns"]}
    assert pats["Number in title"]["with"] == 4
    assert any(k["term"] == "sleep" for k in out["keywords"])
    assert out["cadence"]["last_30_days"] == 5


def test_gaps_are_terms_not_in_own_titles():
    niche = ci.analyze_niche([vid(10, "Sleep apnea symptoms explained", 50000, 5),
                              vid(11, "Sleep apnea treatment at home", 30000, 6)], ["sleep tips"], NOW)
    assert niche["keywords"][0]["term"] in ("sleep", "sleep apnea", "apnea")
    gaps = ci.find_gaps(["sleep tips"], niche["keywords"],
                        [{"query": "sleep", "suggestions": ["sleep tips", "sleep paralysis demon"]}])
    terms = [g["term"] for g in gaps]
    assert "sleep apnea" in terms and "sleep paralysis demon" in terms and "sleep tips" not in terms


def _connected_youtube(c, channel_id):
    org_id = c.get("/api/auth/me").json()["organization"]["id"]
    with system_session() as s:
        acc = SocialAccount(org_id=org_id, platform="youtube", external_id=f"UC{uuid.uuid4().hex[:10]}",
                            name="Bodyscribe", status="connected")
        s.add(acc)
        s.flush()
        s.add(OAuthToken(org_id=org_id, social_account_id=acc.id, access_token_enc=encrypt_secret("tok"),
                         expires_at=dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)))
        s.add(ChannelSocialAccount(channel_id=channel_id, social_account_id=acc.id, org_id=org_id))
        return str(acc.id)


def _run_task(insight_id):
    with system_session() as s:
        t = s.scalar(select(Task).where(Task.idempotency_key == f"insight:{insight_id}"))
        assert t and t.kind == "channel_analysis"
    with system_session() as s:
        ci.run_analysis(s, uuid.UUID(insight_id))


def test_full_analysis_then_pick_titles(uid, monkeypatch):
    c = new_client(uid)
    ch = make_channel(c, niche="Sleep health")
    acc_id = _connected_youtube(c, ch["id"])
    now = dt.datetime.now(dt.UTC)
    own = [{**vid(1, "What happens when you sleep 4 hours", 1200, 4), "published_at": (now - dt.timedelta(days=4)).isoformat()}]
    monkeypatch.setattr(rs, "yt_my_channel", lambda tok: {"id": "UC1", "title": "Bodyscribe", "subscribers": 12,
                                                          "total_views": 1200, "video_count": 1, "uploads_playlist": "UU1"})
    monkeypatch.setattr(rs, "yt_my_videos", lambda tok, pl: (own, 2))
    searched = []

    def niche(tok, q, **kw):
        searched.append(q)
        return [{**vid(20, "Sleep apnea symptoms you should not ignore", 80000, 6), "channel": "Doc"},
                {**vid(21, "Sleep apnea test at home", 40000, 9), "channel": "Clinic"}]
    monkeypatch.setattr(rs, "yt_niche_search", niche)
    monkeypatch.setattr(rs, "youtube_suggestions", lambda q, lang="en", country="US": [f"{q} apnea", "sleep apnea symptoms"])
    monkeypatch.setattr(rs.time, "sleep", lambda x: None)
    monkeypatch.setattr(rs, "google_trending_now", lambda geo="US": [{"query": "sleep apnea study", "approx_traffic": "20K+"},
                                                                    {"query": "football scores", "approx_traffic": "1M+"}])

    def ollama(url, json=None, timeout=None, **kw):
        ideas = {"ideas": [{"title": "Sleep Apnea Symptoms Most People Miss", "keyword": "sleep apnea symptoms",
                            "why": "Top suggestion", "format": "long"},
                           {"title": "Sleep apnea symptoms most people miss!", "keyword": "x", "why": "dup"},
                           {"title": "Is Your Snoring Sleep Apnea? Test at Home", "keyword": "sleep apnea test",
                            "why": "Recent video with 40k views", "format": "long"}]}
        return httpx.Response(200, json={"message": {"content": __import__("json").dumps(ideas)}},
                              request=httpx.Request("POST", url))
    monkeypatch.setattr("app.providers.llm.ollama.httpx.post", ollama)

    r = c.post("/api/insights/run", json={"social_account_id": acc_id, "seeds": ["sleep apnea"]}, headers=H)
    assert r.status_code == 200, r.text
    iid = r.json()["id"]
    assert r.json()["status"] == "queued" and r.json()["channel_id"] == ch["id"]
    again = c.post("/api/insights/run", json={"social_account_id": acc_id}, headers=H).json()
    assert again["id"] == iid  # no duplicate run while one is queued
    _run_task(iid)

    rep = c.get(f"/api/insights/{iid}").json()
    assert rep["status"] == "done", rep
    report = rep["report"]
    assert report["own"]["video_count"] == 1 and report["channel"]["subscribers"] == 12
    assert searched and searched[0] == "sleep apnea" and len(searched) <= ci.MAX_SEEDS
    assert [t["query"] for t in report["trends"]] == ["sleep apnea study"]
    assert all(s["ok"] for s in report["sources"].values())
    titles = [i["title"] for i in report["ideas"]]
    assert len(titles) == 2 and "Sleep Apnea Symptoms Most People Miss" in titles   # near-duplicate removed
    assert all(i["evidence"] for i in report["ideas"])
    ov = c.get("/api/insights/overview", headers=H).json()
    assert ov[0]["latest"]["idea_count"] == 2

    used = c.post(f"/api/insights/{iid}/use-titles", headers=H, json={"channel_id": ch["id"], "titles": report["ideas"][:2]})
    assert used.status_code == 200 and used.json()["added"] == 2, used.text
    again = c.post(f"/api/insights/{iid}/use-titles", headers=H, json={"channel_id": ch["id"], "titles": report["ideas"][:1]})
    assert again.json()["added"] == 0
    topics = c.get(f"/api/topics?channel_id={ch['id']}").json()
    assert {t["source"] for t in topics} == {"research"}
    assert topics[0]["angle"].startswith("Target search:")


def test_unavailable_sources_are_reported_not_faked(uid, monkeypatch):
    c = new_client(uid)
    ch = make_channel(c, niche="Personal finance")
    acc_id = _connected_youtube(c, ch["id"])
    monkeypatch.setattr(rs, "yt_my_channel", lambda tok: {"id": "UC2", "title": "Money", "subscribers": None,
                                                          "total_views": 0, "video_count": 0, "uploads_playlist": None})
    monkeypatch.setattr(rs, "yt_my_videos", lambda tok, pl: ([], 0))
    monkeypatch.setattr(rs, "yt_niche_search", lambda tok, q, **kw: [])

    def down(*a, **k):
        raise rs.SourceUnavailable("YouTube suggestions returned HTTP 429")
    monkeypatch.setattr(rs, "youtube_suggestions", down)
    monkeypatch.setattr(rs, "google_trending_now", lambda geo="US": (_ for _ in ()).throw(
        rs.SourceUnavailable("Google Trends returned HTTP 429")))
    r = c.post("/api/insights/run", json={"social_account_id": acc_id}, headers=H).json()
    _run_task(r["id"])
    rep = c.get(f"/api/insights/{r['id']}").json()
    assert rep["status"] == "done"
    rpt = rep["report"]
    assert rpt["own"]["video_count"] == 0 and "No videos yet" in rpt["own"]["notes"][0]
    assert rpt["sources"]["suggestions"]["ok"] is False and "429" in rpt["sources"]["suggestions"]["detail"]
    assert rpt["sources"]["trends"]["ok"] is False
    assert rpt["ideas"] == [] and "Not enough real data" in rpt["ideas_error"]


def test_connect_queues_analysis(monkeypatch, uid):
    """OAuth completion queues an analysis for the connected channel before anything else is suggested."""
    from app.db.models import OAuthState
    from app.services import oauth
    c = new_client(uid)
    me = c.get("/api/auth/me").json()
    org_id, user_id = me["organization"]["id"], me["id"]
    with system_session() as s:
        s.add(OAuthState(state=f"st{uid()}x", org_id=org_id, user_id=user_id, platform="youtube", code_verifier="v"))
        s.flush()
        state = s.scalars(select(OAuthState).where(OAuthState.org_id == org_id)).first().state
    monkeypatch.setattr(oauth, "app_credentials", lambda s, o, p: ("cid", "secret"))
    monkeypatch.setattr(oauth.httpx, "post", lambda url, **kw: httpx.Response(
        200, json={"access_token": "a", "refresh_token": "r", "expires_in": 3600, "scope": "x"},
        request=httpx.Request("POST", url)))
    monkeypatch.setattr(oauth.yt, "fetch_channel", lambda tok: {"id": f"UC{uid()}", "title": "New channel"})
    with system_session() as s:
        _, accounts = oauth.complete(s, "youtube", "code", state)
        acc_id = accounts[0].id
    with system_session() as s:
        ins = s.scalar(select(ChannelInsight).where(ChannelInsight.social_account_id == acc_id))
        assert ins and ins.status == "queued" and ins.platform == "youtube"
        ig = SocialAccount(org_id=org_id, platform="instagram", external_id=f"ig{uid()}", name="IG")
        s.add(ig)
        s.flush()
        assert ci.queue_analysis(s, org_id, ig) is None
