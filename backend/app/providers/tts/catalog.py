"""Voice catalog. Every voice carries its licence status so the factory never produces
commercial content with a non-commercial voice by accident.

commercial: "ok"        licence verified as allowing commercial use
            "verify"    licence unclear: blocked until the operator acknowledges it in settings
            "no"        non-commercial licence: always blocked
Piper voice files download from https://huggingface.co/rhasspy/piper-voices (MIT repo; each
voice's MODEL_CARD names its training dataset licence).
Kokoro-82M (https://huggingface.co/hexgrad/Kokoro-82M) is Apache-2.0: weights and voice packs may be
used commercially. The ONNX export and voice pack download from the kokoro-onnx GitHub release.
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

# Kokoro-82M: the most natural-sounding free voices here. One model + one voice pack serve all voices.
KOKORO_RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
KOKORO_LICENSE = "Kokoro-82M: Apache-2.0 (commercial use allowed)"
# id -> (label, language code for the phonemizer, gender, recommended)
_KOKORO = {
    "af_heart": ("Heart: warm US female (best overall)", "en-us", "female", True),
    "af_bella": ("Bella: expressive US female", "en-us", "female", True),
    "af_nicole": ("Nicole: soft, calm US female", "en-us", "female", False),
    "af_sarah": ("Sarah: clear US female", "en-us", "female", False),
    "af_aoede": ("Aoede: bright US female", "en-us", "female", False),
    "af_kore": ("Kore: neutral US female", "en-us", "female", False),
    "af_nova": ("Nova: friendly US female", "en-us", "female", False),
    "af_sky": ("Sky: light US female", "en-us", "female", False),
    "af_alloy": ("Alloy: even US female", "en-us", "female", False),
    "am_michael": ("Michael: steady US male (news style)", "en-us", "male", True),
    "am_fenrir": ("Fenrir: deep US male", "en-us", "male", True),
    "am_puck": ("Puck: energetic US male", "en-us", "male", True),
    "am_echo": ("Echo: relaxed US male", "en-us", "male", False),
    "am_eric": ("Eric: plain US male", "en-us", "male", False),
    "am_liam": ("Liam: young US male", "en-us", "male", False),
    "am_onyx": ("Onyx: low US male", "en-us", "male", False),
    "am_adam": ("Adam: US male", "en-us", "male", False),
    "bf_emma": ("Emma: polished British female", "en-gb", "female", True),
    "bf_isabella": ("Isabella: British female", "en-gb", "female", False),
    "bf_alice": ("Alice: British female", "en-gb", "female", False),
    "bf_lily": ("Lily: British female", "en-gb", "female", False),
    "bm_george": ("George: mature British male", "en-gb", "male", True),
    "bm_fable": ("Fable: storyteller British male", "en-gb", "male", True),
    "bm_lewis": ("Lewis: British male", "en-gb", "male", False),
    "bm_daniel": ("Daniel: British male", "en-gb", "male", False),
}
KOKORO_VOICES: dict[str, dict] = {
    f"kokoro:{k}": {"lang": "en", "gender": g, "voice": k, "phoneme_lang": pl, "label": label,
                    "recommended": rec, "commercial": "ok", "license": KOKORO_LICENSE}
    for k, (label, pl, g, rec) in _KOKORO.items()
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

DEFAULT_VOICE_BY_LANG = {"en": "kokoro:af_heart", "ar": "espeak:ar", "ur": "espeak:ur"}


def all_voices() -> dict[str, dict]:
    out = {k: {**v, "engine": "kokoro"} for k, v in KOKORO_VOICES.items()}
    out.update({k: {**v, "engine": "piper"} for k, v in PIPER_VOICES.items()})
    out.update({k: {**v, "engine": "espeak"} for k, v in ESPEAK_VOICES.items()})
    return out


def engine_of(voice_id: str) -> str:
    if voice_id in KOKORO_VOICES:
        return "kokoro"
    if voice_id in ESPEAK_VOICES or voice_id.startswith("espeak:"):
        return "espeak"
    return "piper"


def piper_urls(voice_id: str) -> tuple[str, str]:
    v = PIPER_VOICES[voice_id]
    base = f"{HF_BASE}/{v['path']}/{voice_id}"
    return base + ".onnx", base + ".onnx.json"
