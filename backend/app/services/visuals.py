"""DB-backed visual source: searches enabled stock/AI providers, downloads once, caches in media_assets."""
from __future__ import annotations

import random
import time
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import MediaAsset
from ..providers.visuals.stock import (Clip, LocalStableDiffusion, PexelsProvider, PixabayProvider, VisualError,
                                       download)
from .platform import org_is_trusted
from .common import abs_path, org_dir, record_usage, rel
from .providers import get_provider_row, provider_secret


def _attr(asset: MediaAsset) -> dict:
    return {"id": f"{asset.provider}:{asset.external_id}", "provider": asset.provider, "kind": asset.kind,
            "author": asset.author, "author_url": asset.author_url, "page_url": asset.page_url,
            "license": asset.license}


class DBVisualSource:
    def __init__(self, s: Session, org_id, seed: int = 0):
        self.s, self.org_id = s, org_id
        self.rnd = random.Random(seed)
        self.stock = []
        for name, cls in (("pexels", PexelsProvider), ("pixabay", PixabayProvider)):
            key = provider_secret(s, org_id, "stock", name)
            if key:
                self.stock.append(cls(key))
        sd_row = get_provider_row(s, org_id, "image", "local_sd")
        self.sd = (LocalStableDiffusion(sd_row.config.get("url", "http://localhost:7860"),
                                        int(sd_row.config.get("steps", 20)))
                   if sd_row and sd_row.enabled and org_is_trusted(s, org_id) else None)
        self.errors: list[str] = []

    def _cached(self, query: str, kind: str) -> list[MediaAsset]:
        rows = self.s.scalars(select(MediaAsset).where(MediaAsset.org_id == self.org_id, MediaAsset.kind == kind,
                                                       MediaAsset.query == query.lower())).all()
        return [r for r in rows if r.local_path and abs_path(r.local_path).exists()]

    def _store(self, clip: Clip, query: str) -> MediaAsset:
        asset = self.s.scalar(select(MediaAsset).where(MediaAsset.org_id == self.org_id,
                                                       MediaAsset.provider == clip.provider,
                                                       MediaAsset.external_id == clip.external_id))
        if asset and asset.local_path and abs_path(asset.local_path).exists():
            return asset
        ext = ".mp4" if clip.kind == "video" else ".jpg"
        dest = org_dir(self.org_id, "media", clip.provider) / f"{clip.external_id}{ext}"
        t0 = time.monotonic()
        download(clip.url, dest)
        record_usage(self.s, self.org_id, clip.provider, "stock", f"download_{clip.kind}", seconds=time.monotonic() - t0,
                     nbytes=dest.stat().st_size)
        if not asset:
            asset = MediaAsset(org_id=self.org_id, provider=clip.provider, external_id=clip.external_id)
            self.s.add(asset)
        asset.kind, asset.source_url, asset.page_url = clip.kind, clip.url, clip.page_url
        asset.local_path, asset.width, asset.height = rel(dest), clip.width, clip.height
        asset.duration_sec, asset.author, asset.author_url = clip.duration, clip.author, clip.author_url
        asset.license, asset.query = clip.license, query.lower()
        self.s.flush()
        return asset

    def _find(self, query: str, aspect: str, kind: str, min_duration: float = 3) -> tuple[Path, dict] | None:
        query = (query or "").strip()[:80]
        if not query or not self.stock:
            return None
        cached = self._cached(query, kind)
        if cached and self.rnd.random() < 0.5:   # reuse cache half the time; otherwise look for fresh footage
            a = self.rnd.choice(cached)
            return abs_path(a.local_path), _attr(a)
        for prov in self.stock:
            try:
                results = (prov.search_videos(query, aspect, min_duration) if kind == "video"
                           else prov.search_photos(query, aspect))
                record_usage(self.s, self.org_id, prov.name, "stock", f"search_{kind}")
            except (VisualError, Exception) as exc:  # noqa: BLE001 - provider failures must not stop a render
                self.errors.append(f"{prov.name}: {exc}")
                continue
            if results:
                clip = self.rnd.choice(results[:6])
                try:
                    a = self._store(clip, query)
                    return abs_path(a.local_path), _attr(a)
                except Exception as exc:  # noqa: BLE001
                    self.errors.append(f"{prov.name} download: {exc}")
        if cached:
            a = self.rnd.choice(cached)
            return abs_path(a.local_path), _attr(a)
        return None

    def find_video(self, query: str, aspect: str, min_duration: float):
        return self._find(query, aspect, "video", min_duration)

    def find_image(self, query: str, aspect: str):
        return self._find(query, aspect, "photo")

    def generate_image(self, prompt: str, size: tuple[int, int]):
        if not self.sd or not prompt:
            return None
        dest = org_dir(self.org_id, "media", "local_sd") / f"{abs(hash((prompt, time.time())))}.png"
        try:
            t0 = time.monotonic()
            self.sd.generate(prompt, size[0], size[1], dest)
            record_usage(self.s, self.org_id, "local_sd", "image", "txt2img", seconds=time.monotonic() - t0)
        except VisualError as exc:
            self.errors.append(str(exc))
            return None
        return dest, {"id": f"local_sd:{dest.stem}", "provider": "local_sd", "kind": "image",
                      "author": None, "license": "Generated locally (Stable Diffusion; check your model licence)"}
