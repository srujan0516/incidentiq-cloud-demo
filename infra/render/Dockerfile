FROM node:22-bookworm-slim AS frontend
WORKDIR /web
ENV NEXT_TELEMETRY_DISABLED=1 NEXT_PUBLIC_PRIVATE_DEMO=true
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY apps/web/tsconfig.json apps/web/postcss.config.mjs ./
COPY infra/render/next.config.mjs ./
COPY apps/web/app ./app
COPY apps/web/public ./public
RUN npm run build -- --webpack

FROM python:3.11-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1
WORKDIR /api
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 ca-certificates \
    && rm -rf /var/lib/apt/lists/* && useradd -m demo
COPY apps/api/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --from=frontend /usr/local/bin/node /usr/local/bin/node
COPY --from=frontend --chown=demo:demo /web/.next/standalone /web
COPY --from=frontend /web/.next/static /web/.next/static
COPY --from=frontend /web/public /web/public
COPY apps/api/app ./app
COPY apps/api/alembic.ini infra/render/launch.py ./
USER demo
EXPOSE 10000
CMD ["python", "launch.py"]
