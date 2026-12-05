"""Whiteboard "doodle" explainer style: script format, icon lookup, renderer and cartoon thumbnails."""
import json
import subprocess
from pathlib import Path

import httpx
import pytest
from PIL import Image

from app.pipeline import doodle, doodle_art
from app.pipeline.media import media_duration, probe
from app.pipeline.thumbnails import KINDS, render_cartoon_thumbnail

OUTLINE = {
    "title": "What Happens When You Sleep Only 4 Hours",
    "hook": {"small_text": "Only", "big_text": "4 HOURS", "icon": "clock",
             "say": ["What happens when you sleep only four hours?", "It starts in your brain."]},
    "sections": [
        {"kicker": "THE NIGHT SHIFT", "title": "Your brain's night shift", "icon": "brain",
         "point": "Sleep lets the brain clean itself and store memories."},
        {"kicker": "IMMUNE", "title": "Weaker defences", "icon": "shield", "point": "Short sleep weakens immunity."},
    ],
    "recap": ["Brain: foggy, moody", "Immunity: weaker"],
    "takeaway": "Sleep 7-9 hours",
    "thumbnail": {"text": "YOUR BRAIN ON...", "icon": "brain", "good_label": "8 HOURS", "bad_label": "4 HOURS"},
}
SECTION = {"lines": [{"say": "While you sleep, your brain runs a cleaning crew.", "bullet": ""},
                     {"say": "Fluid washes through it and clears waste.", "bullet": "waste gets cleared"},
                     {"say": "And the day's memories get saved.", "bullet": "memories get saved"}],
           "icons": ["brain", "moon"], "label": "clean + save"}


def fake_synth(text, voice, wav, speed=1.0):
    dur = max(0.6, len(text.split()) / 4)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency=200:duration={dur}",
                    "-ar", "24000", str(wav)], check=True)
    return dur


def test_icon_lookup_never_fails():
    assert doodle_art.find_icon("brain") == "brain"
    assert doodle_art.find_icon("Steering wheel") == "steering-wheel"
    assert doodle_art.find_icon("junk food") == "burger"
    assert doodle_art.find_icon("character:tired") == "character:tired"
    assert doodle_art.find_icon("zxqv") == "bulb"
    assert doodle_art.find_icon("") == "bulb"
    shape = doodle_art.icon_shape("brain")
    assert shape.strokes and shape.length() > 0


def test_scenes_from_plain_narration_get_bullets_title_and_icons():
    scenes = doodle.normalize_scenes([
        {"narration": "Your heart never rests. It beats about once a second. Sleep gives it a break."},
        {"narration": "Money saved early grows the most. Start small and stay steady."},
        {"narration": "Coffee late in the day keeps you awake."},
    ])
    assert [s.layout for s in scenes] == ["hook", "section", "section"]
    sec = scenes[1]
    assert sec.title == "Money saved early grows" and sec.icons[0] == "cash"
    assert all(ln.bullet for ln in sec.lines[1:])
    assert scenes[0].icons[0].startswith("character")


def test_edited_narration_rebuilds_lines():
    sc = {"layout": "section", "title": "T", "lines": [{"say": "Old line.", "bullet": "old"}],
          "narration": "A new first line. A new second line."}
    out = doodle.normalize_scenes([sc])[0]
    assert [ln.say for ln in out.lines] == ["A new first line.", "A new second line."]


def test_doodle_script_generation_structure():
    from types import SimpleNamespace

    from app.providers.llm.base import LLMResult
    from app.services import doodle_script

    calls = []

    def call(system, prompt, schema, op):
        calls.append((op, schema))
        return LLMResult(data=OUTLINE if op == "script_outline" else SECTION, provider="ollama", model="llama3.2")

    ch = SimpleNamespace(name="Body Basics", niche="Health", target_audience="adults")
    cs = SimpleNamespace(cta="Share this with a friend. Subscribe for more.")
    topic = SimpleNamespace(title="Sleeping 4 hours", angle="")
    d = doodle_script.generate(call, ch, cs, topic, "English", "(none)", 50)
    layouts = [s["layout"] for s in d["scenes"]]
    assert layouts[0] == "hook" and layouts[-1] == "cta" and "recap" in layouts and layouts.count("section") == 2
    assert all(c[1] for c in calls)  # every call carries a JSON schema
    assert calls[0][0] == "script_outline" and len(calls) == 3
    sec = d["scenes"][1]
    assert sec["kicker"] == "THE NIGHT SHIFT" and sec["icons"][0] == "brain" and len(sec["lines"]) == 3
    assert sec["narration"] == " ".join(ln["say"] for ln in sec["lines"])
    assert d["meta"]["thumbnail"]["bad_label"] == "4 HOURS"
    recap = d["scenes"][-2]
    assert recap["lines"][-1]["bullet"] == "Sleep 7-9 hours"


@pytest.mark.parametrize("aspect", ["16:9", "9:16"])
def test_doodle_render_makes_video_with_audio(tmp_path, monkeypatch, aspect):
    monkeypatch.setattr(doodle, "synthesize", fake_synth)
    from app.pipeline.render import RenderSpec, render_video

    scenes = [{"layout": "hook", "kicker": "Only", "title": "4 hours", "icons": ["character:shocked", "clock"],
               "lines": [{"say": "What happens on four hours of sleep?", "bullet": ""}]},
              {**SECTION, "layout": "section", "kicker": "BRAIN", "title": "Night shift", "stat": "3x"},
              {"layout": "cta", "title": "Liked it?", "lines": [{"say": "Share it with a friend.", "bullet": ""}]}]
    for sc in scenes:
        sc["narration"] = " ".join(ln["say"] for ln in sc["lines"])
    spec = RenderSpec(scenes=scenes, language="en", aspect=aspect, mode="doodle", voice_id="x",
                      brand={"name": "Body Basics"}, synth_music=True, seed=5, disclaimer="Educational only")
    out = tmp_path / "v.mp4"
    res = render_video(spec, tmp_path / "work", out)
    info = probe(out)
    kinds = {s["codec_type"] for s in info["streams"]}
    assert kinds == {"video", "audio"}
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"]) == ((1920, 1080) if aspect == "16:9" else (1080, 1920))
    assert abs(media_duration(out) - sum(res.scene_durations)) < 0.5
    assert res.srt_path.exists() and "-->" in res.srt_path.read_text()


@pytest.mark.parametrize("kind", list(KINDS))
def test_cartoon_thumbnail(tmp_path, kind):
    out = render_cartoon_thumbnail(kind, "Your brain on...", "brain", "8 hours", "4 hours", tmp_path / "t.jpg")
    assert Image.open(out).size == KINDS[kind]
    out2 = render_cartoon_thumbnail(kind, "Where money goes", "cash", "", "", tmp_path / "t2.jpg", variant=1)
    assert Image.open(out2).size == KINDS[kind]


def test_doodle_channel_script_via_ollama(client_factory, monkeypatch):
    c, make_channel, H = client_factory
    ch = make_channel(c, niche="Health", video_style="doodle")
    replies = iter([{"topics": [{"title": "Sleeping only four hours", "angle": "what it does", "source_ids": []}]},
                    OUTLINE, SECTION, SECTION])

    def fake_post(url, json=None, timeout=None, **kw):
        if json["messages"][1]["content"].startswith("Channel:") and "whiteboard" in json["messages"][1]["content"]:
            assert isinstance(json["format"], dict)  # schema-constrained output
        body = {"message": {"content": __import__("json").dumps(next(replies))}, "prompt_eval_count": 50,
                "eval_count": 80}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr("app.providers.llm.ollama.httpx.post", fake_post)
    topics = c.post("/api/topics/generate", json={"channel_id": ch["id"], "count": 1}, headers=H).json()
    r = c.post("/api/scripts/generate", json={"topic_id": topics[0]["id"]}, headers=H)
    assert r.status_code == 200, r.text
    sc = r.json()
    assert sc["scenes"][0]["layout"] == "hook" and sc["scenes"][-1]["layout"] == "cta"
    assert sc["meta"]["thumbnail"]["text"] == "YOUR BRAIN ON..."


@pytest.fixture
def client_factory(uid):
    from test_api_flow import H, make_channel, new_client
    return new_client(uid), make_channel, H


def test_icon_library_is_bundled():
    p = Path(doodle_art.ASSETS / "icons" / "doodle_icons.json.gz")
    assert p.exists() and len(doodle_art.library()) > 5000
    assert json.loads(json.dumps(doodle_art.library()["brain"]))["s"]


def test_quick_style_switch_turns_on_cartoon_thumbnail(client_factory):
    c, make_channel, H = client_factory
    ch = make_channel(c, video_style="faceless")
    r = c.put(f"/api/channels/{ch['id']}/style", json={"video_style": "doodle"}, headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["video_style"] == "doodle"
    assert r.json()["settings"]["thumbnail_template"] == "cartoon"
    assert c.put(f"/api/channels/{ch['id']}/style", json={"video_style": "sketchy"}, headers=H).status_code == 422


def test_short_sections_get_topped_up_to_reach_length():
    from types import SimpleNamespace

    from app.providers.llm.base import LLMResult
    from app.services import doodle_script

    n = {"section": 0}

    def call(system, prompt, schema, op):
        if op == "script_outline":
            return LLMResult(data=OUTLINE, provider="ollama", model="m")
        n["section"] += 1
        k = n["section"]
        return LLMResult(data={"lines": [{"say": f"Fact number {k} about sleep and the body.", "bullet": f"fact {k}"}],
                               "icons": ["brain"], "label": ""}, provider="ollama", model="m")

    ch = SimpleNamespace(name="B", niche="Health", target_audience="")
    d = doodle_script.generate(call, ch, SimpleNamespace(cta=""), SimpleNamespace(title="t", angle=""), "English",
                               "(none)", 300)
    assert n["section"] == 4  # one top-up call per short section
    assert all(len(sc["lines"]) == 2 for sc in d["scenes"] if sc["layout"] == "section")


def test_held_format_mismatch_can_be_approved_and_posted_now(client_factory, uid, tmp_path):
    """The user's case: tagged 9:16, rendered 1920x1080. Approve re-checks the real file; Post now
    creates a due job for the connected YouTube account."""
    import uuid as _uuid

    from app.db.models import SocialAccount, Video
    from app.db.session import system_session
    from app.services.common import org_dir, rel

    c, make_channel, H = client_factory
    ch = make_channel(c, video_style="doodle")
    org_id = ch["org_id"]
    out = org_dir(_uuid.UUID(org_id), "videos") / f"{uid()}.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=white:s=1920x1080:d=40:r=30",
                    "-f", "lavfi", "-i", "sine=frequency=300:duration=40", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(out)], check=True)
    with system_session() as s:
        v = Video(org_id=_uuid.UUID(org_id), channel_id=_uuid.UUID(ch["id"]), status="held", aspect_ratio="9:16",
                  production_mode="doodle", file_path=rel(out), width=1920, height=1080, title="Test",
                  qc={"passed": False, "errors": ["Resolution 1920x1080 does not match 9:16 target (1080, 1920)"]},
                  hold_reasons=["Quality: Resolution 1920x1080 does not match 9:16 target (1080, 1920)"])
        acc = SocialAccount(org_id=_uuid.UUID(org_id), platform="youtube", external_id=uid(), name="Yotube khan")
        s.add_all([v, acc])
        s.flush()
        vid, acc_id = str(v.id), str(acc.id)

    targets = c.get(f"/api/videos/{vid}/targets").json()
    assert targets[0]["platform"] == "youtube" and targets[0]["name"] == "Yotube khan"
    r = c.post(f"/api/videos/{vid}/approve", headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["video"]["aspect_ratio"] == "16:9" and r.json()["video"]["qc"]["passed"]
    assert r.json()["jobs_created"] >= 1
    r = c.post(f"/api/videos/{vid}/post-now", json={"account_ids": [acc_id]}, headers=H)
    assert r.status_code == 200, r.text
    job = r.json()["jobs"][0]
    assert job["platform"] == "youtube" and job["status"] == "scheduled"
    from app.services.publishing import claim_due_jobs
    assert _uuid.UUID(job["id"]) in claim_due_jobs(limit=50)
