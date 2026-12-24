# KNARIS government profile images. Build context = repository root.  Targets: api, gateway
FROM python:3.12-slim AS api
RUN apt-get update && apt-get install -y --no-install-recommends openssl && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY services/api/requirements.txt services/api/requirements.txt
RUN pip install --no-cache-dir -r services/api/requirements.txt
COPY apps apps
COPY services/api/app services/api/app
COPY services/api/migrations services/api/migrations
COPY tools tools
RUN useradd --system --uid 10001 knaris && mkdir -p /backups /dr && chown knaris /backups /dr
USER knaris
WORKDIR /app/services/api
# the API is only reachable on the private compose network (never published); ALLOW_PUBLIC_API_BIND lets the profile guard accept that
ENV WEB_DIR=/app/apps/web HOST=0.0.0.0 ALLOW_PUBLIC_API_BIND=1 PORT=8001 PYTHONUNBUFFERED=1
CMD ["python", "-m", "app"]

FROM node:22-alpine AS gateway
WORKDIR /app
COPY services/gateway/package.json services/gateway/server.js services/gateway/policy.json ./
COPY apps/web /web
USER node
ENV PORT=8080 STATIC_DIR=/web
CMD ["node", "server.js"]
