"""Legally usable stock media: Pexels and Pixabay (free API keys), plus optional local Stable Diffusion.

Pexels: 200 requests/hour, 20,000/month by default; contributors must be credited.
Pixabay: 100 requests/60s; results must be cached 24h; no permanent hotlinking (we download).
Both licences allow commercial use of the footage inside your own videos. Credits are written
into video descriptions automatically.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass, field
from pathlib import Path

import httpx


class VisualError(RuntimeError):
    pass


@dataclass
class Clip:
    provider: str
    external_id: str
    kind: str              # video | photo | image
    url: str
    width: int
    height: int
    duration: float | None = None
    author: str | None = None
    author_url: str | None = None
    page_url: str | None = None
    license: str = ""
    extra: dict = field(default_factory=dict)


def _orientation(aspect: str) -> str:
    return {"9:16": "portrait", "16:9": "landscape", "1:1": "square"}[aspect]


class PexelsProvider:
    name = "pexels"
    LICENSE = "Pexels License (free for commercial use, credit appreciated)"

    def __init__(self, api_key: str):
        self.h = {"Authorization": api_key}

    def search_videos(self, query: str, aspect: str, min_duration: float = 3) -> list[Clip]:
        r = httpx.get("https://api.pexels.com/videos/search", headers=self.h, timeout=20,
                      params={"query": query, "orientation": _orientation(aspect), "per_page": 15, "size": "medium"})
        if r.status_code == 429:
            raise VisualError("Pexels rate limit reached (200/hour)")
        r.raise_for_status()
        out = []
        for v in r.json().get("videos", []):
            if v.get("duration", 0) < min_duration:
                continue
            files = [f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4" and f.get("width")]
            if not files:
                continue
            target = 1080
            files.sort(key=lambda f: abs(min(f["width"], f["height"]) - target))
            f = files[0]
            out.append(Clip("pexels", str(v["id"]), "video", f["link"], f["width"], f["height"], v.get("duration"),
                            v.get("user", {}).get("name"), v.get("user", {}).get("url"), v.get("url"), self.LICENSE))
        return out

    def search_photos(self, query: str, aspect: str) -> list[Clip]:
        r = httpx.get("https://api.pexels.com/v1/search", headers=self.h, timeout=20,
                      params={"query": query, "orientation": _orientation(aspect), "per_page": 15})
        r.raise_for_status()
        return [Clip("pexels", f"p{p['id']}", "photo", p["src"]["large2x"], p["width"], p["height"], None,
                     p.get("photographer"), p.get("photographer_url"), p.get("url"), self.LICENSE)
                for p in r.json().get("photos", [])]


class PixabayProvider:
    name = "pixabay"
    LICENSE = "Pixabay Content License (free for commercial use)"

    def __init__(self, api_key: str):
        self.key = api_key

    def search_videos(self, query: str, aspect: str, min_duration: float = 3) -> list[Clip]:
        r = httpx.get("https://pixabay.com/api/videos/", timeout=20,
                      params={"key": self.key, "q": query[:100], "per_page": 20, "safesearch": "true"})
        if r.status_code == 429:
            raise VisualError("Pixabay rate limit reached")
        r.raise_for_status()
        out = []
        want_portrait = aspect == "9:16"
        for h in r.json().get("hits", []):
            if h.get("duration", 0) < min_duration:
                continue
            vids = h.get("videos", {})
            f = vids.get("large") or vids.get("medium")
            if not f or not f.get("url"):
                continue
            if want_portrait != (f.get("height", 0) > f.get("width", 0)) and aspect != "1:1":
                continue
            out.append(Clip("pixabay", str(h["id"]), "video", f["url"], f.get("width", 0), f.get("height", 0),
                            h.get("duration"), h.get("user"), f"https://pixabay.com/users/{h.get('user')}-{h.get('user_id')}/",
                            h.get("pageURL"), self.LICENSE))
        return out

    def search_photos(self, query: str, aspect: str) -> list[Clip]:
        r = httpx.get("https://pixabay.com/api/", timeout=20,
                      params={"key": self.key, "q": query[:100], "per_page": 20, "image_type": "photo",
                              "orientation": "vertical" if aspect == "9:16" else "horizontal", "safesearch": "true"})
        r.raise_for_status()
        return [Clip("pixabay", f"p{h['id']}", "photo", h.get("largeImageURL"), h.get("imageWidth", 0),
                     h.get("imageHeight", 0), None, h.get("user"), None, h.get("pageURL"), self.LICENSE)
                for h in r.json().get("hits", []) if h.get("largeImageURL")]


class LocalStableDiffusion:
    """AUTOMATIC1111 / Forge WebUI compatible API (run locally with --api). Free, needs a capable GPU."""
    name = "local_sd"

    def __init__(self, url: str, steps: int = 20):
        self.url, self.steps = url.rstrip("/"), steps

    def generate(self, prompt: str, width: int, height: int, out: Path) -> Path:
        # Generate at a GPU-friendly size with the right aspect; the renderer scales it.
        scale = 768 / max(width, height)
        w, h = int(width * scale) // 8 * 8, int(height * scale) // 8 * 8
        try:
            r = httpx.post(f"{self.url}/sdapi/v1/txt2img", timeout=600, json={
                "prompt": prompt + ", cinematic lighting, highly detailed, photorealistic",
                "negative_prompt": "text, watermark, logo, signature, blurry, deformed",
                "steps": self.steps, "width": w, "height": h})
        except httpx.HTTPError as exc:
            raise VisualError(f"Local Stable Diffusion not reachable at {self.url}: {exc}") from exc
        if r.status_code != 200:
            raise VisualError(f"Stable Diffusion error {r.status_code}")
        out.write_bytes(base64.b64decode(r.json()["images"][0]))
        return out


def download(url: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with httpx.stream("GET", url, follow_redirects=True, timeout=120,
                      headers={"User-Agent": "AI-Social-Media-Factory/1.0"}) as r:
        if r.status_code != 200:
            raise VisualError(f"Download failed ({r.status_code})")
        with open(tmp, "wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
    tmp.replace(dest)
    return dest
