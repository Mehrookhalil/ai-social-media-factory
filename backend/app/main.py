"""FastAPI application entry point.  uvicorn app.main:app"""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .api import accounts, auth, billing, channels, content, insights, integrations, publishing, system, team, videos
from .api.deps import COOKIE_NAME
from .core.config import get_settings
from .core.security import ConfigError

log = logging.getLogger("factory.api")
settings = get_settings()
app = FastAPI(title=settings.app_name, version="1.0.0", docs_url="/api/docs", openapi_url="/api/openapi.json")

app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
                   allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


@app.middleware("http")
async def security(request: Request, call_next):
    # CSRF defence for cookie sessions: browsers cannot add this header cross-site without a CORS preflight.
    if (request.method in UNSAFE and request.cookies.get(COOKIE_NAME)
            and not request.headers.get("authorization") and request.headers.get("x-factory-client") != "web"):
        return JSONResponse({"detail": "Missing X-Factory-Client header"}, status_code=403)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


@app.exception_handler(ConfigError)
async def config_error(_: Request, exc: ConfigError):
    return JSONResponse({"detail": str(exc)}, status_code=500)


for r in (auth.router, channels.router, content.router, videos.router, publishing.router, accounts.router, system.router,
          insights.router, team.router, billing.router, integrations.router):
    app.include_router(r, prefix="/api")


@app.get("/api/ping")
def ping():
    return {"ok": True, "app": settings.app_name}
