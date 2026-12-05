"""Rich YouTube / Facebook metadata (titles, chapters, sources, tags) and the sketch-panel thumbnails."""
import uuid as _uuid

import pytest
from PIL import Image

from app.pipeline.thumbnails import KINDS, alternate_visuals, pick_visual, render_cartoon_thumbnail
from app.services import metadata_rich as mr


def test_chapters_follow_youtube_rules():
    raw = [{"start": 0, "title": "Hook", "layout": "hook"}, {"start": 14, "title": "Brain fog", "layout": "section"},
           {"start": 18, "title": "Too short", "layout": "section"}, {"start": 40, "title": "Hormones", "layout": "section"},
           {"start": 70, "title": "x", "layout": "recap"}, {"start": 85, "title": "Subscribe", "layout": "cta"}]
    ch = mr.chapters(raw, 95)
    assert ch[0] == (0.0, "Intro")
    assert [n for _, n in ch] == ["Intro", "Brain fog", "Hormones", "Recap"]
    assert all(b[0] - a[0] >= 10 for a, b in zip(ch, ch[1:]))
    assert mr.chapters(raw[:2], 30) == []  # fewer than 3 chapters: YouTube would ignore them
    assert mr.ts(75) == "1:15" and mr.ts(3725) == "1:02:05"


def test_assemble_lists_only_real_sources_and_keeps_limits():
    d = {"titles": ["Sleep 4 Hours? Here's What Happens 😴", "Alt 2", "Alt 3", "Alt 4"], "hook": "Ever wondered? 🤔",
         "learn": ["✅ Why focus drops", "What cortisol does"], "question": "How many hours do you sleep?",
         "hashtags": ["sleep", "#health tips"], "facebook_hashtags": ["reels"],
         "tags": ["what happens when you don't sleep"] * 2 + ["sleep deprivation effects"] + ["x" * 70] * 20,
         "facebook_caption": "Short on sleep? 😴"}
    out = mr.assemble(d, title_fallback="t", hook_fallback="h", channel_name="Bodyscribe",
                      chapter_list=[(0, "Intro"), (20, "Brain"), (40, "Recap")],
                      sources=[{"title": "", "url": "https://x"}, {"title": "Made up", "url": ""}],
                      disclaimer="Not medical advice.", default_hashtags=["shorts"], cta="")
    desc = out["youtube_description"]
    assert len(out["titles"]) == 3
    assert "✅ Why focus drops" in desc and "✅ ✅" not in desc
    assert "0:00 Intro" in desc and "0:20 Brain" in desc
    assert "💬 How many hours do you sleep?" in desc and "🔔 Subscribe to Bodyscribe" in desc
    assert "📚" not in desc  # no real source: no sources section at all
    assert "⚠ Disclaimer: Not medical advice." in desc
    assert "#healthtips" in out["hashtags"] and "#Bodyscribe" in out["hashtags"]
    assert len(set(out["tags"])) == len(out["tags"]) and sum(len(t) + 1 for t in out["tags"]) <= 480
    real = mr.assemble(d, title_fallback="t", hook_fallback="h", channel_name="B", chapter_list=[],
                       sources=[{"title": "NIH: Sleep", "url": "https://www.nhlbi.nih.gov/health/sleep"}],
                       disclaimer="", default_hashtags=[], cta="")
    assert "📚 Sources:\n- NIH: Sleep: https://www.nhlbi.nih.gov/health/sleep" in real["youtube_description"]


def test_visual_choice_and_alternatives():
    assert pick_visual("soda", "", "", "crossed") == "crossed"
    assert pick_visual("tired person", "", "") == "person"
    assert pick_visual("sugar", "energy", "crash") == "before_after"
    assert pick_visual("heart", "", "") == "object"
    for v in ("person", "object", "crossed", "before_after"):
        alts = alternate_visuals(v)
        assert len(alts) == 2 and v not in alts


@pytest.mark.parametrize("kind", list(KINDS))
@pytest.mark.parametrize("visual", ["person", "object", "crossed", "before_after"])
def test_sketch_panel_thumbnail(tmp_path, kind, visual):
    out = render_cartoon_thumbnail(kind, "Slept 8 hrs still tired?", "heart", "", "", tmp_path / "t.jpg",
                                   pill="6 hidden reasons", highlight="still tired", visual=visual, expression="tired")
    im = Image.open(out).convert("RGB")
    assert im.size == KINDS[kind]
    w, h = im.size
    # the lettering side is mustard yellow, the drawing side is cream paper
    probe = (w - 8, h // 2) if h <= w * 1.2 else (w // 2, h - 8)
    r, g, b = im.getpixel(probe)
    assert r > 220 and 160 < g < 215 and b < 110
    r, g, b = im.getpixel((6, 6))
    assert r > 220 and g > 205 and 160 < b < 215


@pytest.fixture
def client_factory(uid):
    from test_api_flow import H, make_channel, new_client
    return new_client(uid), make_channel, H


def test_use_thumbnail_variant_swaps_main(client_factory, uid):
    from app.db.models import Thumbnail, Video
    from app.db.session import system_session
    from app.services.common import org_dir, rel

    c, make_channel, H = client_factory
    ch = make_channel(c, video_style="doodle")
    org = _uuid.UUID(ch["org_id"])
    d = org_dir(org, "thumbnails", uid())
    main, alt = d / "youtube.jpg", d / "youtube-alt-1.jpg"
    for p in (main, alt):
        Image.new("RGB", (1280, 720), "white").save(p)
    with system_session() as s:
        v = Video(org_id=org, channel_id=_uuid.UUID(ch["id"]), status="ready", title="T",
                  meta={"thumbnail_variants": [{"name": "alt-1", "file_path": rel(alt)}]})
        s.add(v)
        s.flush()
        s.add(Thumbnail(org_id=org, video_id=v.id, kind="youtube", template="cartoon", params={},
                        file_path=rel(main), width=1280, height=720))
        vid = str(v.id)
    r = c.post(f"/api/videos/{vid}/thumbnails/use-variant", json={"name": "alt-1"}, headers=H)
    assert r.status_code == 200, r.text
    with system_session() as s:
        th = s.query(Thumbnail).filter(Thumbnail.video_id == _uuid.UUID(vid)).one()
        assert th.file_path == rel(alt)
        assert s.get(Video, _uuid.UUID(vid)).meta["thumbnail_variants"][0]["file_path"] == rel(main)
    assert c.post(f"/api/videos/{vid}/thumbnails/use-variant", json={"name": "nope"}, headers=H).status_code == 404


def test_build_metadata_writes_creator_style_captions(client_factory, uid, monkeypatch):
    from app.db.models import Caption, Channel, ChannelSettings, Organization, Script, Video
    from app.db.session import system_session
    from app.services import content
    from app.providers.llm.base import LLMResult

    reply = {"titles": ["Sleep Only 4 Hours? Your Body Does THIS 😴", "4 Hours of Sleep: What Happens", "Why 4 Hours Isn't Enough"],
             "hook": "Think you can run on 4 hours? 😴 Your body disagrees.", "learn": ["Why your focus drops"],
             "question": "How many hours did you sleep last night?", "hashtags": ["#sleep", "#health"],
             "facebook_hashtags": ["#reels"], "tags": ["what happens if you sleep 4 hours"],
             "facebook_caption": "4 hours of sleep? Here's what happens 😴"}
    monkeypatch.setattr(content, "_llm_call", lambda *a, **k: LLMResult(data=reply, provider="fake", model="fake"))
    c, make_channel, H = client_factory
    ch = make_channel(c, niche="Health", video_style="doodle")
    with system_session() as s:
        channel = s.get(Channel, _uuid.UUID(ch["id"]))
        org = s.get(Organization, channel.org_id)
        cs = s.get(ChannelSettings, channel.id)
        sc = Script(org_id=org.id, channel_id=channel.id, title="Sleep 4 hours", hook="h", full_text="text",
                    fingerprint=uid(), meta={"style": "doodle"})
        s.add(sc)
        s.flush()
        v = Video(org_id=org.id, channel_id=channel.id, script_id=sc.id, status="ready", duration_sec=120,
                  meta={"chapters": [{"start": 0, "title": "h", "layout": "hook"},
                                     {"start": 20, "title": "Brain fog", "layout": "section"},
                                     {"start": 60, "title": "Hormones", "layout": "section"}]})
        s.add(v)
        s.flush()
        out = content.build_metadata(s, org, channel, cs, sc, v)
        assert out["youtube"]["title"] == reply["titles"][0]
        yt = out["youtube"]["description"]
        assert "0:00 Intro" in yt and "0:20 Brain fog" in yt and "1:00 Hormones" in yt
        assert "not medical advice" in yt and "📚" not in yt
        assert out["youtube"]["tags"] == ["what happens if you sleep 4 hours"]
        assert "#reels" in out["facebook"]["hashtags"] and "4 hours of sleep" in out["facebook"]["description"]
        assert v.meta["title_ideas"] == reply["titles"]
        assert s.query(Caption).filter(Caption.video_id == v.id).count() == 4
