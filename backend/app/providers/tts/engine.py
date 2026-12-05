"""Local text-to-speech, all free and offline once downloaded:
Kokoro-82M (most natural) -> Piper (neural) -> espeak-ng (robotic, always available).
"""
from __future__ import annotations

import fcntl
import json
import shutil
import subprocess
import threading
import time
import wave
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import httpx

from ...core.config import get_settings
from .catalog import (ESPEAK_VOICES, KOKORO_RELEASE, KOKORO_VOICES, PIPER_VOICES, all_voices, engine_of,
                      piper_urls)


class TTSError(RuntimeError):
    pass


_lock = threading.Lock()


def voices_dir() -> Path:
    d = get_settings().voices_dir
    d.mkdir(parents=True, exist_ok=True)
    return d


def piper_model_path(voice_id: str) -> Path:
    return voices_dir() / f"{voice_id}.onnx"


def installed_piper_voices() -> list[str]:
    return sorted(p.stem for p in voices_dir().glob("*.onnx") if (p.parent / f"{p.name}.json").exists())


def espeak_available() -> bool:
    return shutil.which(get_settings().espeak_bin) is not None


def download_piper_voice(voice_id: str) -> Path:
    if voice_id not in PIPER_VOICES:
        raise TTSError(f"Unknown voice {voice_id}")
    onnx_url, json_url = piper_urls(voice_id)
    dest = piper_model_path(voice_id)
    for url, path in ((json_url, Path(str(dest) + ".json")), (onnx_url, dest)):
        tmp = path.with_suffix(path.suffix + ".part")
        with httpx.stream("GET", url, follow_redirects=True, timeout=120) as r:
            if r.status_code != 200:
                raise TTSError(f"Download failed ({r.status_code}) for {url}")
            with open(tmp, "wb") as f:
                for chunk in r.iter_bytes(1 << 20):
                    f.write(chunk)
        tmp.replace(path)
    _load_piper.cache_clear()
    return dest


@lru_cache(maxsize=4)
def _load_piper(voice_id: str):
    from piper import PiperVoice  # imported lazily: onnxruntime is heavy

    path = piper_model_path(voice_id)
    if not path.exists():
        raise TTSError(f"Piper voice {voice_id} is not installed. Download it in AI Provider Settings.")
    return PiperVoice.load(str(path))


# ------------------------------------------------------------------------------ Kokoro
KOKORO_VOICEPACK = "voices-v1.0.bin"


def kokoro_dir() -> Path:
    d = voices_dir() / "kokoro"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _kokoro_files() -> list[str]:
    return [get_settings().kokoro_model_file, KOKORO_VOICEPACK]


def kokoro_installed() -> bool:
    return all((kokoro_dir() / f).exists() for f in _kokoro_files())


def _status_path() -> Path:
    return kokoro_dir() / "status.json"


def _write_status(**kw) -> None:
    tmp = _status_path().with_suffix(".tmp")
    tmp.write_text(json.dumps({**kw, "updated": time.time()}))
    tmp.replace(_status_path())


def kokoro_status() -> dict:
    """Shared by API and worker through the storage volume."""
    if kokoro_installed():
        return {"state": "installed", "model": get_settings().kokoro_model_file}
    try:
        st = json.loads(_status_path().read_text())
    except (OSError, ValueError):
        return {"state": "missing"}
    if st.get("state") == "downloading" and time.time() - st.get("updated", 0) > 120:
        return {"state": "failed", "error": "Download stopped (app restarted?). Try again."}
    return st


def download_kokoro() -> None:
    """Fetch the Kokoro model and voice pack (about 350 MB, once). Safe to call from API and worker at
    the same time: the second caller waits for the first and then finds the files present."""
    d = kokoro_dir()
    with open(d / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            if kokoro_installed():
                return
            todo = [f for f in _kokoro_files() if not (d / f).exists()]
            done, total = 0, 0
            _write_status(state="downloading", done=0, total=0)
            for name in todo:
                tmp = d / f"{name}.part"
                with httpx.stream("GET", f"{KOKORO_RELEASE}/{name}", follow_redirects=True,
                                  timeout=httpx.Timeout(60, read=300)) as r:
                    if r.status_code != 200:
                        raise TTSError(f"Kokoro download failed ({r.status_code}) for {name}")
                    total += int(r.headers.get("content-length") or 0)
                    last = 0.0
                    with open(tmp, "wb") as f:
                        for chunk in r.iter_bytes(1 << 20):
                            f.write(chunk)
                            done += len(chunk)
                            if time.time() - last > 1:
                                _write_status(state="downloading", done=done, total=total, file=name)
                                last = time.time()
                tmp.replace(d / name)
            _write_status(state="installed")
            _load_kokoro.cache_clear()
        except Exception as exc:
            _write_status(state="failed", error=str(exc)[:300])
            raise TTSError(f"Kokoro download failed: {exc}") from exc


def start_kokoro_download() -> bool:
    """Start the download in the background. False if already installed or running."""
    if kokoro_installed() or kokoro_status().get("state") == "downloading":
        return False
    _write_status(state="downloading", done=0, total=0)
    threading.Thread(target=lambda: _quiet(download_kokoro), daemon=True, name="kokoro-download").start()
    return True


def _quiet(fn) -> None:
    try:
        fn()
    except TTSError:
        pass  # recorded in status.json


@lru_cache(maxsize=1)
def _load_kokoro():
    from kokoro_onnx import Kokoro  # imported lazily: onnxruntime is heavy

    if not kokoro_installed():
        raise TTSError("Kokoro voices are not downloaded. Click 'Download Kokoro' in AI Provider Settings.")
    d = kokoro_dir()
    return Kokoro(str(d / get_settings().kokoro_model_file), str(d / KOKORO_VOICEPACK))


def _kokoro_wav(text: str, voice_id: str, out_wav: Path, speed: float) -> None:
    import numpy as np

    v = KOKORO_VOICES[voice_id]
    with _lock:
        samples, sr = _load_kokoro().create(text, voice=v["voice"], speed=speed, lang=v["phoneme_lang"])
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
    with wave.open(str(out_wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def ensure_installed(voice_id: str) -> None:
    """Download what a voice needs on first use (Kokoro model or Piper voice file)."""
    eng = engine_of(voice_id)
    if eng == "kokoro" and not kokoro_installed():
        download_kokoro()
    elif eng == "piper" and voice_id in PIPER_VOICES and voice_id not in installed_piper_voices():
        download_piper_voice(voice_id)


def is_installed(voice_id: str) -> bool:
    eng = engine_of(voice_id)
    if eng == "kokoro":
        return voice_id in KOKORO_VOICES and kokoro_installed()
    if eng == "espeak":
        return voice_id in ESPEAK_VOICES and espeak_available()
    return voice_id in installed_piper_voices()


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / float(w.getframerate())


def voice_allowed(voice_id: str, acknowledged: list[str]) -> tuple[bool, str]:
    v = all_voices().get(voice_id)
    if not v:
        return False, f"Unknown voice {voice_id}"
    if v["commercial"] == "no":
        return False, f"{voice_id} has a non-commercial licence ({v['license']})"
    if v["commercial"] == "verify" and voice_id not in acknowledged:
        return False, (f"{voice_id}: licence must be checked and acknowledged in AI Provider Settings "
                       f"({v['license']})")
    return True, ""


def synthesize(text: str, voice_id: str, out_wav: Path, speed: float = 1.0) -> float:
    """Write narration to out_wav (mono) and return its duration in seconds."""
    text = text.strip()
    if not text:
        raise TTSError("Nothing to synthesize")
    speed = max(0.5, min(2.0, speed or 1.0))
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    if voice_id in KOKORO_VOICES:
        _kokoro_wav(text, voice_id, out_wav, speed)
    elif voice_id in PIPER_VOICES or (not voice_id.startswith("espeak:") and piper_model_path(voice_id).exists()):
        from piper import SynthesisConfig

        voice = _load_piper(voice_id)
        with _lock, wave.open(str(out_wav), "wb") as w:
            voice.synthesize_wav(text, w, syn_config=SynthesisConfig(length_scale=1.0 / speed))
    elif voice_id in ESPEAK_VOICES:
        if not espeak_available():
            raise TTSError("espeak-ng is not installed (apt install espeak-ng)")
        v = ESPEAK_VOICES[voice_id]["voice"]
        r = subprocess.run([get_settings().espeak_bin, "-v", v, "-s", str(int(165 * speed)), "-w", str(out_wav),
                            "--", text], capture_output=True, timeout=120)
        if r.returncode != 0:
            raise TTSError(f"espeak-ng failed: {r.stderr.decode()[:200]}")
    else:
        raise TTSError(f"Voice {voice_id} is not available")
    dur = wav_duration(out_wav)
    if dur < 0.2:
        raise TTSError("TTS produced empty audio")
    return dur


@dataclass
class VoiceChoice:
    voice_id: str
    engine: str
    requested: str | None = None
    fallback_reason: str | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def robotic(self) -> bool:
        return self.engine == "espeak"

    def as_dict(self) -> dict:
        return {"voice_id": self.voice_id, "engine": self.engine, "requested": self.requested,
                "fallback_reason": self.fallback_reason}


def natural_voice_exists(language: str) -> bool:
    return any(v["lang"] == language and v["engine"] in ("kokoro", "piper") and v["commercial"] == "ok"
               for v in all_voices().values())


def pick_voice(channel_voice: dict, language: str, acknowledged: list[str],
               auto_download: bool | None = None) -> VoiceChoice:
    """The channel's voice if usable (downloading it on first use), else the best licence-safe voice for the
    language. Any fallback is reported, never silent."""
    from .catalog import DEFAULT_VOICE_BY_LANG

    if auto_download is None:
        auto_download = get_settings().tts_auto_download
    requested = channel_voice.get("voice_id") or None
    default = DEFAULT_VOICE_BY_LANG.get(language)
    candidates = [requested, default]
    candidates += [k for k, v in all_voices().items() if v["lang"] == language and v.get("recommended")]
    candidates += [k for k, v in all_voices().items() if v["lang"] == language]
    candidates += [f"espeak:{language}", "espeak:en-us"]
    notes: list[str] = []
    seen: set[str] = set()
    failed_engines: set[str] = set()
    for c in candidates:
        if not c or c in seen:
            continue
        seen.add(c)
        ok, why = voice_allowed(c, acknowledged)
        if not ok:
            if c == requested:
                notes.append(why)
            continue
        # download on first use only the voice the channel chose and the language default
        if (not is_installed(c) and auto_download and c in (requested, default)
                and engine_of(c) not in ("espeak", *failed_engines)):
            try:
                ensure_installed(c)
            except (TTSError, httpx.HTTPError, OSError) as exc:
                failed_engines.add(engine_of(c))
                notes.append(f"{c}: {exc}")
        if not is_installed(c):
            if c == requested and not notes:
                notes.append(f"{c} is not downloaded")
            continue
        fallback = None
        if requested and c != requested:
            fallback = f"Chosen voice {requested} unavailable ({'; '.join(notes) or 'unknown reason'}); used {c}"
        elif notes:
            fallback = "; ".join(notes)
        return VoiceChoice(c, engine_of(c), requested, fallback, notes)
    raise TTSError(f"No usable voice for language '{language}'. Install espeak-ng or download a voice. "
                   + "; ".join(notes))
