"""Local text-to-speech: Piper (neural, offline) with espeak-ng as the always-available fallback."""
from __future__ import annotations

import shutil
import subprocess
import threading
import wave
from functools import lru_cache
from pathlib import Path

import httpx

from ...core.config import get_settings
from .catalog import ESPEAK_VOICES, PIPER_VOICES, all_voices, piper_urls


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
    if voice_id in PIPER_VOICES or (not voice_id.startswith("espeak:") and piper_model_path(voice_id).exists()):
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


def pick_voice(channel_voice: dict, language: str, acknowledged: list[str]) -> str:
    """Channel's voice if usable, else the best licence-safe installed voice for the language."""
    from .catalog import DEFAULT_VOICE_BY_LANG

    candidates = [channel_voice.get("voice_id"), DEFAULT_VOICE_BY_LANG.get(language)]
    candidates += [k for k, v in all_voices().items() if v["lang"] == language]
    candidates += [f"espeak:{language}", "espeak:en-us"]
    installed = set(installed_piper_voices())
    for c in candidates:
        if not c:
            continue
        ok, _ = voice_allowed(c, acknowledged)
        if not ok:
            continue
        if c in PIPER_VOICES and c not in installed:
            continue
        if c.startswith("espeak:") and (c not in ESPEAK_VOICES or not espeak_available()):
            continue
        return c
    raise TTSError(f"No usable voice for language '{language}'. Install espeak-ng or download a Piper voice.")
