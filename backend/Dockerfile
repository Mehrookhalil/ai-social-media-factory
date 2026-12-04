# API + worker image (same image, different command).
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
# ffmpeg: rendering/QC · espeak-ng: Arabic/Urdu/fallback voices · Noto fonts: Latin, Arabic, Nastaliq Urdu
# libraqm0/libfribidi0: correct right-to-left text shaping in Pillow
RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg espeak-ng fonts-noto-core fontconfig libraqm0 libfribidi0 ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/backend
COPY backend/requirements.txt .
RUN pip install -r requirements.txt
COPY backend/ .
COPY supabase/ /app/supabase/

RUN useradd --create-home --uid 10001 factory && mkdir -p /app/storage && chown factory /app/storage
USER factory
ENV STORAGE_DIR=/app/storage
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
