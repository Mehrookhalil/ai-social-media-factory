"""Voice selection: Kokoro first, downloads on first use, and every fallback is reported (never silent)."""
import os
import shutil
import wave
from pathlib import Path

import pytest

from app.providers.tts import engine as tts
from app.providers.tts.catalog import DEFAULT_VOICE_BY_LANG, KOKORO_VOICES, all_voices, engine_of


@pytest.fixture
def no_kokoro(monkeypatch):
    monkeypatch.setattr(tts, "kokoro_installed", lambda: False)


@pytest.fixture
def fake_kokoro(monkeypatch):
    monkeypatch.setattr(tts, "kokoro_installed", lambda: True)


def test_catalog_kokoro_is_commercial_and_default_for_english():
    assert DEFAULT_VOICE_BY_LANG["en"] == "kokoro:af_heart"
    assert len(KOKORO_VOICES) >= 20
    for vid, v in KOKORO_VOICES.items():
        assert v["commercial"] == "ok" and "Apache-2.0" in v["license"] and v["lang"] == "en"
        assert engine_of(vid) == "kokoro" and all_voices()[vid]["engine"] == "kokoro"
    assert engine_of("espeak:en-us") == "espeak" and engine_of("en_US-ljspeech-medium") == "piper"


def test_channel_kokoro_voice_used_when_installed(fake_kokoro):
    c = tts.pick_voice({"voice_id": "kokoro:am_michael"}, "en", [], auto_download=False)
    assert (c.voice_id, c.engine, c.fallback_reason) == ("kokoro:am_michael", "kokoro", None)
    assert not c.robotic


def test_kokoro_downloads_on_first_use(monkeypatch):
    state = {"installed": False, "calls": 0}
    monkeypatch.setattr(tts, "kokoro_installed", lambda: state["installed"])

    def fake_download():
        state["calls"] += 1
        state["installed"] = True
    monkeypatch.setattr(tts, "download_kokoro", fake_download)
    c = tts.pick_voice({"voice_id": "kokoro:bf_emma"}, "en", [], auto_download=True)
    assert c.voice_id == "kokoro:bf_emma" and c.fallback_reason is None and state["calls"] == 1


def test_failed_download_falls_back_loudly_and_only_tries_once(monkeypatch, no_kokoro):
    calls = []

    def boom():
        calls.append(1)
        raise tts.TTSError("network down")
    monkeypatch.setattr(tts, "download_kokoro", boom)
    monkeypatch.setattr(tts, "espeak_available", lambda: True)
    monkeypatch.setattr(tts, "installed_piper_voices", lambda: [])
    monkeypatch.setattr(tts, "download_piper_voice", lambda v: (_ for _ in ()).throw(tts.TTSError("offline")))
    c = tts.pick_voice({"voice_id": "kokoro:af_heart"}, "en", [], auto_download=True)
    assert c.engine == "espeak" and c.robotic
    assert "kokoro:af_heart" in c.fallback_reason and "network down" in c.fallback_reason
    assert len(calls) == 1  # one failed Kokoro attempt, not one per Kokoro voice
    assert c.as_dict()["requested"] == "kokoro:af_heart"


def test_non_commercial_voice_is_never_used(monkeypatch, fake_kokoro):
    c = tts.pick_voice({"voice_id": "en_US-ryan-high"}, "en", [], auto_download=False)
    assert c.voice_id != "en_US-ryan-high" and "non-commercial" in c.fallback_reason


def test_deliberate_espeak_choice_is_not_a_fallback(monkeypatch):
    monkeypatch.setattr(tts, "espeak_available", lambda: True)
    c = tts.pick_voice({"voice_id": "espeak:ur"}, "ur", [], auto_download=False)
    assert c.voice_id == "espeak:ur" and c.fallback_reason is None
    assert not tts.natural_voice_exists("ur") and tts.natural_voice_exists("en")


def test_kokoro_status_reports_stale_download(tmp_path, monkeypatch, no_kokoro):
    monkeypatch.setattr(tts, "kokoro_dir", lambda: tmp_path)
    assert tts.kokoro_status()["state"] == "missing"
    tts._write_status(state="downloading", done=10, total=100)
    assert tts.kokoro_status()["state"] == "downloading"
    import json
    p = tmp_path / "status.json"
    p.write_text(json.dumps({"state": "downloading", "updated": 0}))
    assert tts.kokoro_status()["state"] == "failed"


KOKORO_FILES = os.environ.get("KOKORO_TEST_DIR")


@pytest.mark.skipif(not KOKORO_FILES, reason="set KOKORO_TEST_DIR to a folder with the Kokoro model files")
def test_real_kokoro_synthesis(tmp_path, monkeypatch):
    d = tmp_path / "kokoro"
    d.mkdir()
    for f in ("kokoro-v1.0.onnx", "voices-v1.0.bin"):
        (d / f).symlink_to(Path(KOKORO_FILES) / f)
    monkeypatch.setattr(tts, "kokoro_dir", lambda: d)
    tts._load_kokoro.cache_clear()
    out = tmp_path / "n.wav"
    dur = tts.synthesize("Interest rates shape every loan you take. Here is how.", "kokoro:af_heart", out, 1.0)
    assert 2 < dur < 10
    with wave.open(str(out)) as w:
        assert w.getframerate() == 24000 and w.getnchannels() == 1 and w.getsampwidth() == 2
    tts._load_kokoro.cache_clear()
