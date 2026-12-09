# QA Studio + Playwright tests, for Render (or any Docker host).
# Image version must match the pinned playwright version in requirements.txt.
FROM mcr.microsoft.com/playwright/python:v1.65.3-noble

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --break-system-packages -r requirements.txt

COPY . .

# Server settings (Render injects PORT). Demo: no login, so private addresses are blocked.
ENV HOST=0.0.0.0 \
    HEADLESS=true \
    HEADLESS_ONLY=1 \
    BLOCK_PRIVATE_URLS=1 \
    LOW_MEMORY=1 \
    SEED_PROJECTS=1 \
    AUTOGEN_TIME_CAP=2400 \
    AUTOGEN_LIGHT_TEMPLATES=1 \
    BASE_URL=https://pdlc-staging.xccelera.ai/ \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1

EXPOSE 10000
CMD ["python", "studio/server.py"]
