from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import httpx


class PublishError(RuntimeError):
    retryable = True


class RetryableError(PublishError):
    retryable = True


class FatalError(PublishError):
    retryable = False


class AuthError(FatalError):
    """Token invalid/revoked: account must be reconnected."""


@dataclass
class PublishContext:
    platform: str
    account_external_id: str
    account_meta: dict
    access_token: str
    video_path: Path
    title: str
    description: str
    tags: list[str]
    hashtags: list[str]
    category: str | None
    language: str
    thumbnail_path: Path | None
    aspect_ratio: str
    duration: float
    state: dict = field(default_factory=dict)       # persisted between attempts (resumable sessions)
    options: dict = field(default_factory=dict)     # per-job choices (e.g. TikTok privacy)


@dataclass
class PublishOutcome:
    status: str                    # "published" (platform confirmed) | "processing" (check again later)
                                   # | "awaiting_user" (the creator must finish it in the platform's app)
    external_id: str | None = None
    url: str | None = None
    state: dict = field(default_factory=dict)
    check_after_sec: int = 60
    note: str = ""


def raise_for(resp: httpx.Response, platform: str) -> None:
    if resp.status_code < 400:
        return
    text = resp.text[:600]
    if resp.status_code in (401,):
        raise AuthError(f"{platform}: authorization rejected ({text})")
    if resp.status_code == 403 and any(k in text.lower() for k in ("insufficient", "permission", "scope")):
        raise FatalError(f"{platform}: missing permission ({text})")
    if resp.status_code in (408, 429) or resp.status_code >= 500:
        raise RetryableError(f"{platform}: temporary error {resp.status_code} ({text})")
    if resp.status_code == 403 and "quota" in text.lower():
        raise RetryableError(f"{platform}: quota exceeded, will retry later ({text})")
    raise FatalError(f"{platform}: error {resp.status_code} ({text})")


def file_chunks(path: Path, start: int, size: int):
    with open(path, "rb") as f:
        f.seek(start)
        return f.read(size)
