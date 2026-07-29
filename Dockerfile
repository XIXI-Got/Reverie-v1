# ============================================================
# Reverie App 镜像（单容器：Ember/api.py 托管 /api/* 与打包后的前端）
# Reverie app image — Ember REST API + built React UI.
#
# Build: docker build -t reverie-app .
# Run:   docker run -p 8080:8080 --env-file .env -v reverie-buckets:/app/Ember/buckets reverie-app
# Prefer: docker compose up -d
# ============================================================

# ---- Stage 1: build frontend ----
FROM node:20-slim AS frontend-build
WORKDIR /app/frontend

COPY Ember/frontend/package.json Ember/frontend/package-lock.json ./
RUN npm ci

COPY Ember/frontend/ ./
ARG VITE_API_BASE=""
ENV VITE_API_BASE=$VITE_API_BASE
RUN npm run build

# ---- Stage 2: Python API ----
FROM python:3.12-slim
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Ember is the canonical backend; root api.py is a shim for local `python api.py`
COPY Ember/ ./Ember/
COPY api.py server.py ./
COPY config.example.yaml ./config.example.yaml

COPY --from=frontend-build /app/frontend/dist ./Ember/frontend/dist

WORKDIR /app/Ember
ENV REVERIE_BUCKETS_DIR=/app/Ember/buckets
ENV API_PORT=8080
VOLUME ["/app/Ember/buckets"]

EXPOSE 8080
CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8080"]
