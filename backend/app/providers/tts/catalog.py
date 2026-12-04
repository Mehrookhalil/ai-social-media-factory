"""Voice catalog. Every voice carries its licence status so the factory never produces
commercial content with a non-commercial voice by accident.

commercial: "ok"        licence verified as allowing commercial use
            "verify"    licence unclear: blocked until the operator acknowledges it in settings
            "no"        non-commercial licence: always blocked
Piper voice files download from https://huggingface.co/rhasspy/piper-voices (MIT repo; each
voice's MODEL_CARD names its training dataset licence).
"""
from __future__ import annotations

HF_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"

PIPER_VOICES: dict[str, dict] = {
    "en_US-ljspeech-medium": {"lang": "en", "gender": "female", "path": "en/en_US/ljspeech/medium",
                              "commercial": "ok", "license": "LJ Speech dataset: public domain"},
    "en_US-ljspeech-high": {"lang": "en", "gender": "female", "path": "en/en_US/ljspeech/high",
                            "commercial": "ok", "license": "LJ Speech dataset: public domain"},
    "en_GB-northern_english_male-medium": {"lang": "en", "gender": "male",
                                           "path": "en/en_GB/northern_english_male/medium", "commercial": "ok",
                                           "license": "OpenSLR 83 crowdsourced UK English: CC BY-SA 4.0 (attribution)"},
    "en_US-lessac-medium": {"lang": "en", "gender": "female", "path": "en/en_US/lessac/medium",
                            "commercial": "verify", "license": "Blizzard 2013 Lessac licence: check terms"},
    "en_US-ryan-high": {"lang": "en", "gender": "male", "path": "en/en_US/ryan/high",
                        "commercial": "no", "license": "RyanSpeech: CC BY-NC-SA 4.0 (non-commercial)"},
    "ar_JO-kareem-medium": {"lang": "ar", "gender": "male", "path": "ar/ar_JO/kareem/medium",
                            "commercial": "verify",
                            "license": "arabicttstrain dataset + fine-tuned from Lessac: check both licences"},
    "ar_JO-kareem-low": {"lang": "ar", "gender": "male", "path": "ar/ar_JO/kareem/low",
                         "commercial": "verify",
                         "license": "arabicttstrain dataset + fine-tuned from Lessac: check both licences"},
}

# espeak-ng: GPL-3 engine, the audio you generate is yours. Robotic but licence-safe and offline;
# covers Urdu, which Piper does not ship.
ESPEAK_VOICES: dict[str, dict] = {
    "espeak:en-us": {"lang": "en", "gender": "male", "voice": "en-us", "commercial": "ok", "license": "espeak-ng (GPL-3 engine)"},
    "espeak:en-us+f3": {"lang": "en", "gender": "female", "voice": "en-us+f3", "commercial": "ok", "license": "espeak-ng (GPL-3 engine)"},
    "espeak:ar": {"lang": "ar", "gender": "male", "voice": "ar", "commercial": "ok", "license": "espeak-ng (GPL-3 engine)"},
    "espeak:ar+f3": {"lang": "ar", "gender": "female", "voice": "ar+f3", "commercial": "ok", "license": "espeak-ng (GPL-3 engine)"},
    "espeak:ur": {"lang": "ur", "gender": "male", "voice": "ur", "commercial": "ok", "license": "espeak-ng (GPL-3 engine)"},
    "espeak:ur+f3": {"lang": "ur", "gender": "female", "voice": "ur+f3", "commercial": "ok", "license": "espeak-ng (GPL-3 engine)"},
    "espeak:hi": {"lang": "hi", "gender": "male", "voice": "hi", "commercial": "ok", "license": "espeak-ng (GPL-3 engine)"},
    "espeak:fr": {"lang": "fr", "gender": "male", "voice": "fr", "commercial": "ok", "license": "espeak-ng (GPL-3 engine)"},
    "espeak:es": {"lang": "es", "gender": "male", "voice": "es", "commercial": "ok", "license": "espeak-ng (GPL-3 engine)"},
}

DEFAULT_VOICE_BY_LANG = {"en": "en_GB-northern_english_male-medium", "ar": "espeak:ar", "ur": "espeak:ur"}


def all_voices() -> dict[str, dict]:
    out = {k: {**v, "engine": "piper"} for k, v in PIPER_VOICES.items()}
    out.update({k: {**v, "engine": "espeak"} for k, v in ESPEAK_VOICES.items()})
    return out


def piper_urls(voice_id: str) -> tuple[str, str]:
    v = PIPER_VOICES[voice_id]
    base = f"{HF_BASE}/{v['path']}/{voice_id}"
    return base + ".onnx", base + ".onnx.json"
