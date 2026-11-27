# Build context: the PARENT folder that holds both sixthai-app/ and sixthai-spike/.
FROM python:3.12-slim

ARG PREFETCH_WHISPER=0
ARG WHISPER_MODEL=small

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/opt/hf \
    DATA_DIR=/data

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg libgl1 libegl1 libglib2.0-0 libgles2 libsm6 libxext6 libxrender1 curl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /srv

# The analysis engine. It has no pyproject, so it is installed as requirements plus PYTHONPATH.
COPY sixthai-spike/requirements.txt /tmp/spike-requirements.txt
RUN grep -v -E '^(pytest|ruff|mypy)' /tmp/spike-requirements.txt > /tmp/spike-runtime.txt \
 && pip install -r /tmp/spike-runtime.txt

# Exact versions, taken from the venv the tests ran in. requirements.txt stays the loose list
# the lock is made from.
COPY sixthai-app/api/requirements.lock /tmp/api-requirements.lock
RUN pip install -r /tmp/api-requirements.lock

COPY sixthai-spike/sixthai /srv/spike/sixthai
COPY sixthai-app/api /srv/api
ENV PYTHONPATH=/srv/spike:/srv/api

# Optional: bake the Whisper model into the image (docker build --build-arg PREFETCH_WHISPER=1).
RUN if [ "$PREFETCH_WHISPER" = "1" ]; then \
      python -c "from faster_whisper import WhisperModel; WhisperModel('${WHISPER_MODEL}', device='cpu', compute_type='int8')"; \
    fi

RUN useradd --create-home --uid 10001 app \
 && mkdir -p /data/uploads /data/clips /data/backups \
 && chown -R app:app /data /opt/hf 2>/dev/null || true
USER app

WORKDIR /srv/api
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
