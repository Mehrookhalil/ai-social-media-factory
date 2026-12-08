"""Pencil-sketch preset, live render progress and one-click scheduling for a later time."""
import datetime as dt
import subprocess
import uuid as _uuid

import pytest

from app.pipeline import doodle


@pytest.fixture
def client_factory(uid):
    from test_api_flow import H, make_channel, new_client
    return new_client(uid), make_channel, H


def test_pencil_sketch_preset_sets_style_length_format_and_voice(client_factory):
    c, make_channel, H = client_factory
    ch = make_channel(c, video_style="faceless")
    r = c.put(f"/api/channels/{ch['id']}/preset", json={"preset": "pencil_sketch"}, headers=H)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["video_style"] == "doodle" and out["default_voice"]["voice_id"] == "kokoro:am_michael"
    st = out["settings"]
    assert (st["aspect_ratio"], st["duration_min_sec"], st["duration_max_sec"], st["thumbnail_template"]) == \
        ("16:9", 180, 300, "cartoon")


def test_long_videos_get_fewer_fuller_chapters():
    from app.services.doodle_script import section_count
    assert 6 <= section_count(240) <= 9 and section_count(45) <= 3


def test_progress_is_saved_on_the_video(client_factory):
    from app.db.models import Video
    from app.db.session import system_session
    from app.services.progress import Progress

    c, make_channel, H = client_factory
    ch = make_channel(c, video_style="doodle")
    with system_session() as s:
        v = Video(org_id=_uuid.UUID(ch["org_id"]), channel_id=_uuid.UUID(ch["id"]), status="rendering")
        s.add(v)
        s.flush()
        vid = v.id
    p = Progress(vid, min_interval=0)
    p("drawing", 0.5)
    got = c.get(f"/api/videos/{vid}").json()["progress"]
    assert got["stage"] == "drawing" and got["label"] == "Drawing the sketches" and 55 <= got["pct"] <= 70


def test_schedule_for_later_runs_on_the_server_at_that_time(client_factory, uid):
    from app.db.models import SocialAccount, Video
    from app.db.session import system_session
    from app.services.common import org_dir, rel
    from app.services.publishing import claim_due_jobs

    c, make_channel, H = client_factory
    ch = make_channel(c, video_style="doodle")
    org = _uuid.UUID(ch["org_id"])
    out = org_dir(org, "videos") / f"{uid()}.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=white:s=1920x1080:d=5:r=30",
                    "-f", "lavfi", "-i", "sine=frequency=300:duration=5", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(out)], check=True)
    with system_session() as s:
        v = Video(org_id=org, channel_id=_uuid.UUID(ch["id"]), status="ready", aspect_ratio="16:9",
                  production_mode="doodle", file_path=rel(out), width=1920, height=1080, title="T",
                  qc={"passed": True, "errors": [], "platforms": {}})
        yt = SocialAccount(org_id=org, platform="youtube", external_id=uid(), name="YT")
        fb = SocialAccount(org_id=org, platform="facebook", external_id=uid(), name="Page")
        s.add_all([v, yt, fb])
        s.flush()
        vid, ids = str(v.id), [str(yt.id), str(fb.id)]
    past = (dt.datetime.now(dt.UTC) - dt.timedelta(hours=1)).isoformat()
    assert c.post(f"/api/videos/{vid}/schedule", json={"account_ids": ids, "scheduled_at": past},
                  headers=H).status_code == 422
    later = dt.datetime.now(dt.timezone(dt.timedelta(hours=3))) + dt.timedelta(hours=2)
    r = c.post(f"/api/videos/{vid}/schedule", json={"account_ids": ids, "scheduled_at": later.isoformat()}, headers=H)
    assert r.status_code == 200, r.text
    jobs = r.json()["jobs"]
    assert {j["platform"] for j in jobs} == {"youtube", "facebook"} and all(j["status"] == "scheduled" for j in jobs)
    assert r.json()["video"]["status"] == "scheduled"
    due = claim_due_jobs(limit=50)
    assert not any(_uuid.UUID(j["id"]) in due for j in jobs)   # not before its time
    with system_session() as s:
        from app.db.models import PublishingJob
        for j in jobs:
            s.get(PublishingJob, _uuid.UUID(j["id"])).scheduled_at = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)
    due = claim_due_jobs(limit=50)
    assert all(_uuid.UUID(j["id"]) in due for j in jobs)


def test_hand_glides_between_drawings():
    a = doodle.El(0.1, 0.5, "wipe", (100, 100), tile=doodle.Image.new("RGBA", (200, 40)), hand=True)
    b = doodle.El(1.0, 0.5, "wipe", (600, 400), tile=doodle.Image.new("RGBA", (100, 40)), hand=True)
    mid = doodle.hand_glide([a, b], 0.8, (1500, 1500))
    assert mid and 300 < mid[0] < 600            # travelling from the end of a to the start of b
    assert doodle.hand_glide([a, b], 3.0, (1500, 1500)) is None   # gone after the last drawing
