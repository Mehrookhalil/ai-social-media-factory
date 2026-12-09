"""Stage 6: video templates (render with each effect), stricter quality checks (clipping, silence, captions,
thumbnail, scenes), template API and the Free-plan watermark."""
import shutil

import pytest
from sqlalchemy import update

from app.db.models import User
from app.db.session import system_session
from app.pipeline import quality, templates
from app.pipeline.media import ffmpeg, probe
from app.pipeline.render import RenderSpec, render_video
from app.pipeline.subtitles import Cue, write_ass
from app.services import billing
from test_api_flow import H, client, make_channel  # noqa: F401 (fixture)
from test_billing import TINY, make_admin, org_id, put_on_plan

needs_tts = pytest.mark.skipif(not shutil.which("espeak-ng") and not shutil.which("espeak"),
                               reason="espeak-ng not installed")

SCENES = [{"narration": "Sleep pressure builds all day.", "visual_query": "clock", "on_screen_text": "Sleep pressure"},
          {"narration": "Coffee only hides it for a while.", "visual_query": "coffee", "on_screen_text": "Coffee"},
          {"narration": "Go to bed at the same time.", "visual_query": "bed", "on_screen_text": "Routine"}]


def test_templates_are_complete_and_valid():
    assert len(templates.TEMPLATES) == 14
    xfades = {"fade", "dissolve", "fadeblack", "smoothleft", "slideup", "smoothup", "circleopen", "wiperight",
              "slideleft"}
    for key, t in templates.TEMPLATES.items():
        assert t["mode"] in ("faceless", "animated", "realistic", "doodle", "fitness3d"), key
        assert t["aspect"] in ("16:9", "9:16", "1:1") and t["duration"][0] < t["duration"][1]
        assert t["thumbnail"] in ("bold", "split", "minimal", "headline", "cartoon", "fitness3d")
        assert set(t.get("transitions", [])) <= xfades, key
    ok, reason = templates.availability("ai_character_storytelling", has_image_generator=False)
    assert not ok and "Stable Diffusion" in reason
    assert templates.availability("ai_character_storytelling", True)[0]


@needs_tts
@pytest.mark.parametrize("key", ["news_style", "podcast_style", "cinematic_documentary"])
def test_template_renders_full_hd_with_its_effects(tmp_path, key):
    t = templates.get(key)
    spec = RenderSpec(scenes=SCENES, language="en", aspect=t["aspect"], mode=t["mode"], voice_id="espeak:en-us",
                      brand={"name": "Body Basics"}, synth_music=True, seed=3, template=t,
                      watermark="Made with AI Social Media Factory")
    out = tmp_path / "v.mp4"
    res = render_video(spec, tmp_path / "work", out)
    v = next(s for s in probe(out)["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"]) == (1920, 1080)
    qc = quality.check_video(out, t["aspect"], 3, 60)
    assert qc["passed"], qc["errors"]
    assert qc["true_peak_dbfs"] is not None and qc["true_peak_dbfs"] <= 0
    errs, _ = quality.check_captions(res.srt_path, qc["duration"])
    assert errs == []


def test_ass_has_lower_third_watermark_and_centered_box(tmp_path):
    cues = [Cue(0.0, 1.0, "Hello there")]
    p = write_ass(tmp_path / "s.ass", (1920, 1080), cues, [], "en", {"position": "center", "box": True, "scale": 1.2},
                  ("#6D28D9", "#0F172A", "#FACC15"), lower_third="Body Basics", watermark="Made with X", total=5)
    text = p.read_text()
    sub = next(ln for ln in text.splitlines() if ln.startswith("Style: Sub,"))
    assert sub.split(",")[15] == "3" and sub.split(",")[18] == "5"  # BorderStyle box, Alignment middle
    assert ",Lower,,0,0,0,,{\\fad(300,300)}BODY BASICS" in text and ",Mark,,0,0,0,,Made with X" in text


# --------------------------------------------------------------------------------------------- quality
def tone(path, af="", d=6):
    ffmpeg("-f", "lavfi", "-i", "color=c=gray:s=1920x1080:r=30", "-f", "lavfi", "-i", f"sine=f=330:d={d}",
           "-filter_complex", f"[1:a]{af or 'volume=1'}[a]", "-map", "0:v", "-map", "[a]", "-t", str(d),
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", str(path))
    return path


def test_quality_flags_clipping(tmp_path):
    qc = quality.check_video(tone(tmp_path / "c.mp4", "volume=30"), "16:9", 3, 10)
    assert any("clipping" in e for e in qc["errors"])


def test_quality_flags_long_silent_section(tmp_path):
    qc = quality.check_video(tone(tmp_path / "s.mp4", "volume='if(between(t,1,6),0,1)':eval=frame", d=8),
                             "16:9", 3, 10)
    assert any("silent section" in e for e in qc["errors"])


def test_caption_checks(tmp_path):
    srt = tmp_path / "a.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nHi\n\n2\n00:00:01,000 --> 00:00:00,500\nBad\n\n"
                   "3\n00:00:00,200 --> 00:00:12,000\nLate\n", encoding="utf-8")
    errs, _ = quality.check_captions(srt, 10.0)
    assert any("no duration" in e for e in errs) and any("out of order" in e for e in errs)
    assert any("past the end" in e for e in errs)
    assert quality.check_captions(tmp_path / "missing.srt", 10)[0] == ["Caption file is missing"]


def test_package_checks(tmp_path):
    assert quality.check_package([tmp_path / "none.jpg"], 3, [{}, {}, {}]) == ["No thumbnail was produced"]
    thumb = tmp_path / "t.jpg"
    thumb.write_bytes(b"x" * 5000)
    assert quality.check_package([thumb], 3, [{}, {}]) == ["Only 2 of 3 scenes were rendered"]
    assert quality.check_package([thumb], 3, [{}, {}, {}]) == []


# --------------------------------------------------------------------------------------------- API
def test_apply_template_sets_channel_format(client):
    ch = make_channel(client, video_style="animated")
    listed = client.get("/api/channels/templates/list").json()
    assert len(listed) == 14
    ai = next(t for t in listed if t["key"] == "ai_character_storytelling")
    assert ai["available"] is False and ai["reason"]
    assert client.put(f"/api/channels/{ch['id']}/template", json={"template": ai["key"]}, headers=H).status_code == 409
    assert client.put(f"/api/channels/{ch['id']}/template", json={"template": "nope"}, headers=H).status_code == 404
    r = client.put(f"/api/channels/{ch['id']}/template", json={"template": "news_style"}, headers=H)
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["video_template"] == "news_style" and c["video_style"] == "faceless"
    assert c["settings"]["aspect_ratio"] == "16:9" and c["settings"]["thumbnail_template"] == "headline"
    assert (c["settings"]["duration_min_sec"], c["settings"]["duration_max_sec"]) == (60, 180)
    # switching to a different engine drops the template
    c = client.put(f"/api/channels/{ch['id']}/style", json={"video_style": "doodle"}, headers=H).json()
    assert c["video_template"] == ""


def test_watermark_only_for_plans_that_have_it(client):
    put_on_plan(client, "tiny7", TINY)
    with system_session() as s:
        assert not billing.needs_watermark(s, org_id(client))
    put_on_plan(client, "tiny8", {**TINY, "watermark": True})
    with system_session() as s:
        assert billing.needs_watermark(s, org_id(client))
    make_admin(client)  # the platform owner's workspace is never watermarked
    with system_session() as s:
        assert not billing.needs_watermark(s, org_id(client))
        s.execute(update(User).where(User.email == client.get("/api/auth/me").json()["email"])
                  .values(is_superadmin=False))
