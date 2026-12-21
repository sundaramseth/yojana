# Yojana Sahayak — Isolated Playwright Cloud Browser Worker
# Runs separately from the main FastAPI backend on an INTERNAL private network only.
# NEVER expose port 8090 or any Chromium remote debugging port publicly.

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    BROWSER_WORKER_HOST=0.0.0.0 \
    BROWSER_WORKER_PORT=8090

WORKDIR /worker

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    fonts-noto-core \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

# Create non-root runtime user
RUN groupadd --system worker && useradd --system --gid worker --create-home worker \
    && chown -R worker:worker /worker /ms-playwright

COPY __init__.py config.py security.py form_engine.py manager.py server.py ./browser_worker/

USER worker

# Internal service port ONLY (do not publish to public internet)
EXPOSE 8090

CMD ["sh", "-c", "uvicorn browser_worker.server:app --host ${BROWSER_WORKER_HOST:-0.0.0.0} --port ${BROWSER_WORKER_PORT:-8090} --workers 1"]
