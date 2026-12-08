"""3D fitness mannequin style: exercise library, script writer, renderer, thumbnails and channel preset."""
import httpx
import pytest
from PIL import Image

from app.pipeline import exercises as X
from app.pipeline import fitness3d, mannequin
from app.pipeline.media import media_duration, probe
from app.pipeline.thumbnails import KINDS
from test_doodle import fake_synth

PLAN = {
    "title": "Wider Shoulders With 3 Home Moves",
    "hook_text": "Wider shoulders at home",
    "hook_say": ["Your shirt hides your body?", "Fix your shoulders with three moves."],
    "exercises": [
        {"exercise": "pike_push_up", "name": "Pike Push-Up", "muscles": ["shoulders", "triceps"], "reps": "3 x 10",
         "cue": "Hips high, lower your head toward the floor.", "tips": ["Hips high"]},
        {"exercise": "lateral_raise", "name": "Lateral Raise", "muscles": ["shoulders"], "reps": "3 x 15",
         "cue": "Lift water bottles to shoulder height, slowly.", "tips": ["Slow on the way down"]},
        {"exercise": "something odd", "name": "Bent-Over Reverse Fly", "muscles": ["rear delts"], "reps": "",
         "cue": "Hinge forward and open your arms.", "tips": []},
    ],
    "outro_text": "Save this workout",
    "outro_say": "Save this workout and follow for more.",
    "thumbnail_text": "WIDER SHOULDERS FAST",
}


def test_every_exercise_places_without_errors_and_planted_hands_stay_put():
    for key, ex in X.EX.items():
        pl = X.Placer(ex)
        x0, y0, x1, y1 = X.bounds(ex)
        assert x1 > x0 and y1 > y0, key
        for i in range(12):
            pose, reps = X.pose_at(ex, ex.tempo * i / 6)
            j = pl.place(pose)
            for limb, _ in ex.plant:
                end = "wrist_" + limb.split("_")[1] if limb.startswith("arm") else "ankle_" + limb.split("_")[1]
                tx, ty = pl.targets[limb]
                assert abs(j.pts[end][0] - tx) < 0.02 and abs(j.pts[end][1] - ty) < 0.02, (key, limb)


def test_exercise_names_resolve_to_animations():
    assert X.resolve("diamond_push_up", "Diamond Push-Up") == "push_up"
    assert X.resolve("", "Bulgarian split squat") == "lunge"
    assert X.resolve("", "Hip thrust") == "glute_bridge"
    assert X.resolve("", "Arnold press") == "shoulder_press"
    assert X.resolve("", "Something new") == "showcase"
    assert mannequin.norm_muscles(["Lats", "core", "quadriceps", "nope"]) == ["back", "abs", "quads"]


def test_short_script_is_a_punchy_numbered_list():
    from types import SimpleNamespace

    from app.providers.llm.base import LLMResult
    from app.services import fitness_script

    calls = []

    def call(system, prompt, schema, op):
        calls.append(op)
        return LLMResult(data=PLAN, provider="ollama", model="llama3.2")

    d = fitness_script.generate(call, SimpleNamespace(name="Fit", niche="Fitness", target_audience=""),
                                SimpleNamespace(cta=""), SimpleNamespace(title="Wider shoulders", angle=""),
                                "English", "(none)", 45)
    kinds = [s["kind"] for s in d["scenes"]]
    assert kinds == ["hook", "exercise", "exercise", "exercise", "outro"] and calls == ["script_outline"]
    ex = d["scenes"][1]
    assert ex["narration"].startswith("Number one. Pike Push-Up.") and ex["exercise"] == "pike_push_up"
    third = d["scenes"][3]
    assert third["exercise"] == "bent_over_row" and third["muscles"] == ["shoulders"] and third["reps"] == "3 x 12"
    assert d["meta"] == {"style": "fitness3d", "thumbnail": {"text": "WIDER SHOULDERS FAST"}}


def test_long_script_explains_each_exercise():
    from types import SimpleNamespace

    from app.providers.llm.base import LLMResult
    from app.services import fitness_script

    detail = {"say": ["Start in a downward dog.", "Bend your elbows and lower your head.", "Press back up."]}

    def call(system, prompt, schema, op):
        return LLMResult(data=PLAN if op == "script_outline" else detail, provider="ollama", model="m")

    d = fitness_script.generate(call, SimpleNamespace(name="Fit", niche="Fitness", target_audience=""),
                                SimpleNamespace(cta="Subscribe for more."), SimpleNamespace(title="x", angle=""),
                                "English", "(none)", 300)
    ex = d["scenes"][1]
    assert ex["narration"].startswith("Exercise one: Pike Push-Up. Start in a downward dog.")
    assert d["scenes"][-1]["narration"] == "Subscribe for more."


@pytest.mark.parametrize("aspect", ["9:16", "16:9"])
def test_fitness_render_makes_video_with_audio(tmp_path, monkeypatch, aspect):
    monkeypatch.setattr(fitness3d, "synthesize", fake_synth)
    from app.pipeline.render import RenderSpec, render_video

    scenes = [{"kind": "hook", "narration": "Wider shoulders at home.", "on_screen_text": "Wider shoulders"},
              {"kind": "exercise", "exercise": "push_up", "name": "Push-Up", "muscles": ["chest"], "reps": "3 x 12",
               "tips": ["Straight body"], "narration": "Number one. Push-up. Keep your body straight."},
              {"kind": "exercise", "exercise": "plank", "name": "Plank", "narration": "Number two. Plank. Hold it."},
              {"kind": "outro", "narration": "Save this workout.", "on_screen_text": "Save this workout"}]
    spec = RenderSpec(scenes=scenes, language="en", aspect=aspect, mode="fitness3d", voice_id="x",
                      brand={"name": "Fit"}, synth_music=True, seed=3, disclaimer="Educational only")
    out = tmp_path / "v.mp4"
    res = render_video(spec, tmp_path / "work", out)
    info = probe(out)
    assert {s["codec_type"] for s in info["streams"]} == {"video", "audio"}
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"]) == ((1920, 1080) if aspect == "16:9" else (1080, 1920))
    assert abs(media_duration(out) - sum(res.scene_durations)) < 0.5
    assert [c["layout"] for c in res.chapters] == ["hook", "exercise", "exercise", "outro"]
    assert res.srt_path.exists() and "-->" in res.srt_path.read_text()


@pytest.mark.parametrize("kind", list(KINDS))
def test_fitness_thumbnail(tmp_path, kind):
    scenes = [{"kind": "exercise", "exercise": "push_up", "name": "Push-Up", "muscles": ["chest"], "narration": "x"}]
    out = fitness3d.render_thumbnail(KINDS[kind], "Full chest at home", scenes, tmp_path / "t.jpg")
    assert Image.open(out).size == KINDS[kind]


@pytest.fixture
def client_factory(uid):
    from test_api_flow import H, make_channel, new_client
    return new_client(uid), make_channel, H


def test_fitness_preset_and_script_via_ollama(client_factory, monkeypatch):
    c, make_channel, H = client_factory
    ch = make_channel(c, niche="Fitness", video_style="faceless")
    r = c.put(f"/api/channels/{ch['id']}/preset", json={"preset": "fitness_3d"}, headers=H)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["video_style"] == "fitness3d" and out["video_template"] == "fitness_3d_short"
    assert out["settings"]["aspect_ratio"] == "9:16" and out["settings"]["thumbnail_template"] == "fitness3d"
    assert out["default_voice"]["voice_id"] == "kokoro:am_michael"
    tpl = {t["key"]: t for t in c.get("/api/channels/templates/list", headers=H).json()}
    assert tpl["fitness_3d_long"]["aspect"] == "16:9" and tpl["fitness_3d_long"]["available"]

    replies = iter([{"topics": [{"title": "Wider shoulders at home", "angle": "3 moves", "source_ids": []}]}, PLAN])

    def fake_post(url, json=None, timeout=None, **kw):
        body = {"message": {"content": __import__("json").dumps(next(replies))}, "prompt_eval_count": 50,
                "eval_count": 80}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr("app.providers.llm.ollama.httpx.post", fake_post)
    topics = c.post("/api/topics/generate", json={"channel_id": ch["id"], "count": 1}, headers=H).json()
    r = c.post("/api/scripts/generate", json={"topic_id": topics[0]["id"]}, headers=H)
    assert r.status_code == 200, r.text
    sc = r.json()
    assert [s["kind"] for s in sc["scenes"]][:2] == ["hook", "exercise"]
    assert sc["scenes"][1]["exercise"] == "pike_push_up"
