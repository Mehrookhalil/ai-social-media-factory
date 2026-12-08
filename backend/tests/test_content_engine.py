"""Stage 5: niches and languages, topic research (sources stubbed), structured scripts with length and tone,
regenerate with an instruction, whiteboard scene editing, bulk generation on the worker, plan gate on
schedule-for-later."""
import uuid

import pytest
from sqlalchemy import delete

from app.db.models import SystemSetting, Task
from app.db.session import system_session
from app.providers import research as free_sources
from app.providers.llm.base import LLMResult
from app.services import content, niches, research
from test_api_flow import H, client, make_channel, new_client  # noqa: F401 (fixture)
from test_billing import TINY, make_admin, put_on_plan

WIKI = {"title": "Sleep (Wikipedia)", "url": "https://en.wikipedia.org/wiki/Sleep",
        "summary": "Adults need 7 to 9 hours of sleep per night. Sleep is regulated by the circadian rhythm "
                   "and by sleep pressure from adenosine.", "published_at": None, "kind": "wikipedia"}


class FakeLLM:
    """Answers by operation and records every prompt."""

    def __init__(self):
        self.prompts: list[tuple[str, str]] = []
        self.n = 0

    def __call__(self, s, org, cs, system, prompt, operation, schema=None):
        self.prompts.append((operation, prompt))
        self.n += 1
        if operation == "research":
            data = {"audience_interest": "Tired adults who want better sleep.",
                    "faqs": [{"question": "how much sleep do adults need"}, {"question": "Why do I wake at 3am?"}],
                    "angles": ["The adenosine clock nobody explains", "Why lie-ins backfire"],
                    "key_facts": [{"fact": "Adults need 7 to 9 hours of sleep per night.", "source_id": 0},
                                  {"fact": "83% of people sleep badly.", "source_id": 0},  # figure not in source
                                  {"fact": "Something with no source.", "source_id": 5}]}
        elif operation == "topics":
            data = {"topics": [{"title": f"Sleep topic {uuid.uuid4().hex[:6]} {k}", "angle": "a", "source_ids": []}
                               for k in range(4)]}
        else:
            data = {"title": f"Better Sleep {self.n}", "hook": "You are tired for a reason.",
                    "scenes": [{"section": "hook", "narration": f"You are tired for a reason {self.n}.", "visual_query": "bed"},
                               {"section": "main", "narration": f"Adenosine builds up all day, version {self.n} {uuid.uuid4().hex}.", "visual_query": "clock"},
                               {"section": "weird", "narration": "Adults need 7 to 9 hours of sleep per night.", "visual_query": "night"},
                               {"section": "engagement", "narration": "What time do you go to bed?", "visual_query": "phone"}],
                    "cta": "Follow for more."}
        return LLMResult(data=data, provider="fake", model="fake")


@pytest.fixture
def llm(monkeypatch):
    fake = FakeLLM()
    monkeypatch.setattr(content, "_llm_call", fake)
    return fake


@pytest.fixture
def sources_online(monkeypatch):
    monkeypatch.setattr(research, "wikipedia", lambda q, lang="en", limit=3: [dict(WIKI)])
    monkeypatch.setattr(free_sources, "youtube_suggestions",
                        lambda q, lang="en", country="US": [f"{q} at night", "how much sleep do adults need"])


def topic(c, ch, title="How sleep pressure works"):
    r = c.post("/api/topics", json={"channel_id": ch["id"], "title": title}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------------------------------------- options
def test_options_and_custom_niches_are_per_workspace(uid):
    a, b = new_client(uid, "A"), new_client(uid, "B")
    opts = a.get("/api/content/options").json()
    names = [n["name"] for n in opts["niches"]]
    assert len(names) == 17 and "Health and Fitness" in names and "News and Current Affairs" in names
    assert {"en", "ar", "ur", "hi", "es", "fr"} <= {x["code"] for x in opts["languages"]}
    assert opts["durations"] and opts["tones"] and "engagement" in opts["sections"]

    r = a.post("/api/niches", json={"name": "Islamic Finance Basics", "sub_niches": ["Sukuk", " "]}, headers=H)
    assert r.status_code == 200 and r.json()["sub_niches"] == ["Sukuk"]
    assert a.post("/api/niches", json={"name": "finance"}, headers=H).status_code == 409
    assert a.post("/api/niches", json={"name": "islamic finance basics"}, headers=H).status_code == 409
    assert "Islamic Finance Basics" in [n["name"] for n in a.get("/api/content/options").json()["niches"]]
    assert "Islamic Finance Basics" not in [n["name"] for n in b.get("/api/content/options").json()["niches"]]
    assert b.delete(f"/api/niches/{r.json()['id']}", headers=H).status_code == 404  # not B's
    assert a.delete(f"/api/niches/{r.json()['id']}", headers=H).status_code == 200


def test_channel_keeps_sub_niche_country_and_tone(client):
    body = {"name": f"Ch {uuid.uuid4().hex[:5]}", "niche": "Health and Fitness", "sub_niche": "Sleep",
            "country": "SA", "tone": "Calm and reassuring", "language": "ar"}
    ch = client.post("/api/channels", json=body, headers=H).json()
    assert (ch["sub_niche"], ch["country"], ch["tone"]) == ("Sleep", "SA", "Calm and reassuring")
    assert client.post("/api/channels", json={**body, "name": "x2", "country": "sa"}, headers=H).status_code == 422


def test_admin_adds_languages(uid):
    with system_session() as s:
        s.execute(delete(SystemSetting).where(SystemSetting.key == niches.LANG_SETTING))
    c = new_client(uid)
    body = {"languages": [{"code": "de", "name": "German", "wps": 2.4}]}
    assert c.put("/api/admin/content-languages", json=body, headers=H).status_code == 403
    make_admin(c)
    r = c.put("/api/admin/content-languages", json=body, headers=H)
    assert r.status_code == 200 and any(x["code"] == "de" and not x["builtin"] for x in r.json())
    assert content.LANG_NAMES.get("de", "de") == "German" and niches.words_per_second("de") == 2.4
    with system_session() as s:
        s.execute(delete(SystemSetting).where(SystemSetting.key == niches.LANG_SETTING))


# ---------------------------------------------------------------------------------------------- research
def test_parse_wikipedia_skips_stubs_and_disambiguation():
    data = {"query": {"pages": [
        {"index": 2, "title": "Sleep", "fullurl": "https://en.wikipedia.org/wiki/Sleep", "extract": "Sleep is " * 20},
        {"index": 1, "title": "Sleep (disambiguation)", "fullurl": "u", "extract": "Sleep may refer to: " + "x " * 50},
        {"index": 3, "title": "Stub", "fullurl": "u", "extract": "Too short."}]}}
    out = research.parse_wikipedia(data)
    assert [x["title"] for x in out] == ["Sleep (Wikipedia)"] and out[0]["kind"] == "wikipedia"


def test_research_keeps_only_facts_found_in_their_source(client, llm, sources_online):
    ch = make_channel(client, niche="Health and Fitness")
    t = topic(client, ch)
    r = client.post(f"/api/topics/{t['id']}/research", headers=H)
    assert r.status_code == 200, r.text
    brief = r.json()["research"]
    assert [f["fact"] for f in brief["key_facts"]] == ["Adults need 7 to 9 hours of sleep per night."]
    assert brief["key_facts"][0]["url"] == WIKI["url"]
    assert any(f["from_search"] for f in brief["faqs"]) and len(brief["angles"]) == 2
    assert brief["sources_checked"]["wikipedia"].startswith("1 article")
    assert r.json()["sources"][0]["url"] == WIKI["url"]
    research_prompt = llm.prompts[-1][1]
    assert "how much sleep do adults need" in research_prompt and "[0] Sleep (Wikipedia)" in research_prompt


def test_no_sources_means_no_invented_brief(client, llm):
    ch = make_channel(client)
    t = topic(client, ch, "Why habits stick")
    r = client.post(f"/api/topics/{t['id']}/research", headers=H).json()
    assert r["research"]["note"].startswith("No research source") and "key_facts" not in r["research"]
    assert llm.prompts == []  # nothing real to build on, so the model was not asked


def test_script_uses_research_length_tone_and_sections(client, llm, sources_online):
    ch = make_channel(client, niche="Health and Fitness")
    t = topic(client, ch)
    r = client.post("/api/scripts/generate", headers=H,
                    json={"topic_id": t["id"], "duration_sec": 180, "tone": "Calm and reassuring"})
    assert r.status_code == 200, r.text
    sc = r.json()
    ops = [op for op, _ in llm.prompts]
    assert ops == ["research", "script"]  # research first, once
    prompt = llm.prompts[-1][1]
    assert "Verified facts you may use" in prompt and "Tone of voice: Calm and reassuring" in prompt
    assert "about 450 words" in prompt and "(~180 seconds)" in prompt
    assert [x["section"] for x in sc["scenes"]] == ["hook", "main", "main", "engagement", "cta"]
    assert sc["meta"]["target_sec"] == 180 and sc["meta"]["tone"] == "Calm and reassuring"
    assert sc["sources"][0]["url"] == WIKI["url"]


def test_regenerate_follows_instruction_and_rejects_old(client, llm):
    ch = make_channel(client)
    t = topic(client, ch, "Morning routines that work")
    old = client.post("/api/scripts/generate", json={"topic_id": t["id"]}, headers=H).json()
    r = client.post(f"/api/scripts/{old['id']}/regenerate", json={"instruction": "Make the hook funnier"}, headers=H)
    assert r.status_code == 200, r.text
    new = r.json()
    assert new["id"] != old["id"] and new["meta"]["replaces"] == old["id"]
    assert "Make the hook funnier" in llm.prompts[-1][1]
    assert client.get(f"/api/scripts/{old['id']}").json()["status"] == "rejected"
    manual = client.post("/api/scripts", json={"channel_id": ch["id"], "title": "Mine",
                                               "text": "A script I wrote myself, with enough words."}, headers=H).json()
    assert client.post(f"/api/scripts/{manual['id']}/regenerate", json={}, headers=H).status_code == 422


def test_editing_whiteboard_scenes_keeps_their_lines(client):
    ch = make_channel(client)
    sc = client.post("/api/scripts", json={"channel_id": ch["id"], "title": "Doodle", "text": "One two three four five six."},
                     headers=H).json()
    scenes = [{"layout": "section", "kicker": "WHY", "title": "Sleep pressure", "icons": ["clock"], "label": "",
               "lines": [{"say": "Adenosine builds all day.", "bullet": "Adenosine"},
                         {"say": "Coffee blocks it.", "bullet": "Coffee"}], "on_screen_text": "Sleep pressure"}]
    r = client.put(f"/api/scripts/{sc['id']}", json={"title": "Doodle", "scenes": scenes}, headers=H)
    assert r.status_code == 200, r.text
    out = r.json()["scenes"][0]
    assert out["lines"][1]["bullet"] == "Coffee" and out["layout"] == "section"
    assert out["narration"] == "Adenosine builds all day. Coffee blocks it."
    bad = client.put(f"/api/scripts/{sc['id']}", json={"title": "D", "scenes": [{"narration": " "}]}, headers=H)
    assert bad.status_code == 422


# ---------------------------------------------------------------------------------------------- batch
def run_batches():
    from app.workers.run import claim_task, finish_task, run_task
    for _ in range(20):
        t = claim_task("light")
        if not t:
            return
        err = None
        try:
            if t.kind == "content_batch":
                run_task(t)
        except Exception as exc:  # noqa: BLE001
            err = str(exc)
        finish_task(t, err)


def test_bulk_generation_runs_on_worker(client, llm):
    ch = make_channel(client)
    r = client.post("/api/content/batch", json={"channel_id": ch["id"], "count": 3, "duration_sec": 60}, headers=H)
    assert r.status_code == 200 and r.json()["status"] == "queued"
    run_batches()
    b = client.get(f"/api/content/batches?channel_id={ch['id']}").json()[0]
    assert b["status"] == "done" and b["done"] == 3 and b["failed"] == 0, b
    scripts = client.get(f"/api/scripts?channel_id={ch['id']}").json()
    assert {s["id"] for s in scripts} == set(b["script_ids"])
    assert any(n["title"] == "Scripts ready" for n in client.get("/api/notifications").json()["items"])


def test_bulk_generation_respects_ai_quota(client, llm):
    ch = make_channel(client)
    put_on_plan(client, "tiny5", {**TINY, "ai_generations_per_month": 2})
    assert client.post("/api/content/batch", json={"channel_id": ch["id"], "count": 3}, headers=H).status_code == 402
    assert client.post("/api/content/batch", json={"channel_id": ch["id"], "count": 2}, headers=H).status_code == 200
    # Used elsewhere meanwhile: the worker stops instead of going over the plan.
    t = topic(client, ch, "A quota eater")
    client.post("/api/scripts/generate", json={"topic_id": t["id"]}, headers=H)
    run_batches()
    b = client.get("/api/content/batches").json()[0]
    assert b["done"] == 1 and "used up" in b["stopped"]


def test_schedule_for_later_needs_plan_feature(client):
    put_on_plan(client, "tiny6", TINY)
    r = client.post(f"/api/videos/{uuid.uuid4()}/schedule", headers=H,
                    json={"account_ids": [str(uuid.uuid4())], "scheduled_at": "2030-01-01T10:00:00+03:00"})
    assert r.status_code == 402 and "Scheduled publishing" in r.json()["detail"]
