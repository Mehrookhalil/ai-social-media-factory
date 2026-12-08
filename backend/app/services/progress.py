"""Live render progress for the Studio: which step a video is on, percent done and when it started.

Each step owns a slice of the 0-100 bar. Writes are throttled (at most every ~2 s unless the step
changes) and use their own short transaction, so a long render never holds a database connection.
"""
from __future__ import annotations

import datetime as dt
import time

from ..db.models import Video
from ..db.session import system_session

# step -> (start %, end %, label shown in the Studio)
STAGES: dict[str, tuple[float, float, str]] = {
    "queued": (0, 0, "Waiting for the worker"),
    "script": (1, 12, "Writing the script"),
    "voice": (12, 32, "Recording the voice"),
    "drawing": (32, 92, "Drawing the sketches"),
    "mixing": (92, 95, "Mixing voice and music"),
    "thumbnails": (95, 98, "Making thumbnails"),
    "checks": (98, 100, "Quality check and titles"),
    "done": (100, 100, "Done"),
}
ORDER = list(STAGES)


class Progress:
    def __init__(self, video_id, min_interval: float = 2.0):
        self.video_id = video_id
        self.min_interval = min_interval
        self.stage = None
        self.pct = -1.0
        self.last = 0.0
        self.started = dt.datetime.now(dt.UTC).isoformat()

    def __call__(self, stage: str, frac: float = 0.0, detail: str | None = None) -> None:
        a, b, label = STAGES.get(stage, (self.pct, self.pct, stage))
        pct = round(a + (b - a) * max(0.0, min(1.0, frac)), 1)
        now = time.monotonic()
        changed = stage != self.stage
        if not changed and (pct - self.pct < 0.5 or now - self.last < self.min_interval):
            return
        self.stage, self.pct, self.last = stage, max(pct, self.pct if not changed else pct), now
        self._write({"stage": stage, "label": label, "pct": self.pct, "detail": detail,
                     "step": ORDER.index(stage) if stage in ORDER else None,
                     "started_at": self.started, "updated_at": dt.datetime.now(dt.UTC).isoformat()})

    def _write(self, data: dict) -> None:
        try:
            with system_session() as s:
                v = s.get(Video, self.video_id)
                if v is not None:
                    v.progress = data
        except Exception:  # noqa: BLE001 - progress is cosmetic and must never break a render
            pass
