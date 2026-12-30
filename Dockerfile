# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm AS sandbox
WORKDIR /src
COPY frontend/requirements.txt frontend/
RUN pip install --no-cache-dir -r frontend/requirements.txt
COPY backend/ backend/
COPY tests/golden/ tests/golden/
COPY frontend/scripts/ frontend/scripts/
RUN python frontend/scripts/sandbox.py

FROM node:22-bookworm-slim AS web-build
WORKDIR /src/frontend
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
COPY --from=sandbox /src/tests/golden/ /src/tests/golden/
COPY --from=sandbox /src/frontend/public/sandbox/ public/sandbox/
ARG VITE_SITE_URL
RUN npm run build

FROM nginx:stable-alpine AS web
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=web-build /src/frontend/dist/ /usr/share/nginx/html/
EXPOSE 8080

FROM eclipse-temurin:25-jdk-jammy AS audiveris
RUN apt-get update && apt-get install -y --no-install-recommends git
WORKDIR /src
RUN git clone --depth 1 --branch 5.11.0 https://github.com/Audiveris/audiveris.git . \
    && chmod +x gradlew && ./gradlew --no-daemon --max-workers=2 :app:installDist \
    && launcher="$(find app/build/install -type f -path '*/bin/Audiveris' -print -quit)" \
    && test -n "$launcher" && cp -a "$(dirname "$(dirname "$launcher")")" /opt/audiveris

FROM eclipse-temurin:25-jre-jammy AS java

FROM python:3.12-slim-bookworm AS python-base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 libglib2.0-0 libgl1 libfreetype6 fontconfig fonts-dejavu-core \
    libxrender1 libxtst6 libxi6 tesseract-ocr tesseract-ocr-vie \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app

FROM python-base AS packages
RUN apt-get update && apt-get install -y --no-install-recommends build-essential
COPY scripts/build_partitura.py scripts/
COPY backend/requirements*.txt backend/prohibited.txt backend/
RUN python -m venv /opt/venv && /opt/venv/bin/python scripts/build_partitura.py \
    && /opt/venv/bin/pip install -r backend/requirements-core.txt -r backend/requirements-omr.txt \
       -r backend/requirements-cloud.txt && /opt/venv/bin/pip check

FROM python-base AS homr
RUN python -m venv /opt/.venv-homr && /opt/.venv-homr/bin/pip install 'homr[cpu]==1.0.0' \
    && /opt/.venv-homr/bin/python -c 'from homr.main import download_weights; download_weights(False,False,False)'

FROM python-base AS api
ENV JAVA_HOME=/opt/java/openjdk PATH=/opt/venv/bin:/opt/java/openjdk/bin:$PATH \
    AUDIVERIS_CLI_PATH=/opt/audiveris/bin/Audiveris HOMR_PYTHON_PATH=/opt/.venv-homr/bin/python \
    TESSERACT_CLI_PATH=/usr/bin/tesseract DATA_DIR=/data APP_MODE=local
COPY --from=java /opt/java/openjdk /opt/java/openjdk
COPY --from=audiveris /opt/audiveris /opt/audiveris
COPY --from=homr /opt/.venv-homr /opt/.venv-homr
COPY --from=packages /opt/venv /opt/venv
COPY backend/ backend/
RUN useradd -u 10001 -m worker && mkdir /data && chown worker /data
USER worker
RUN python -c "from backend.api.main import app" && "$AUDIVERIS_CLI_PATH" -help
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"]
CMD ["uvicorn", "backend.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
