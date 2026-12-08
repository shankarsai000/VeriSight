FROM node:22-bookworm-slim AS ui-build

WORKDIR /app/ui
COPY ui/package.json ui/package-lock.json ./
RUN npm ci
COPY ui/ ./
RUN npm run build

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

WORKDIR /app
COPY pyproject.toml ./
COPY verisight/ ./verisight/
COPY assets/fonts/ ./assets/fonts/
COPY data/golden_bundle/ ./data/golden_bundle/
COPY scripts/railway_start.sh ./scripts/railway_start.sh
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && python -m pip install --no-cache-dir . \
    && python -m playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ui-build /app/ui/dist/ ./ui/dist/

EXPOSE 8000
CMD ["sh", "scripts/railway_start.sh"]
