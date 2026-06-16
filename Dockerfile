# ============================================================
# Reverie App 镜像（单容器：api.py 同时托管 /api/* 与打包后的前端）
# Reverie app image — one container serves the REST API + built React UI.
#
# Build: docker build -t reverie-app .
# Run:   docker run -p 8080:8080 --env-file .env -v reverie-buckets:/app/buckets reverie-app
# 推荐用 docker compose（见 docker-compose.yml）
# ============================================================

# ---- Stage 1: 构建前端 / build the React frontend ----
FROM node:20-slim AS frontend-build
WORKDIR /app/frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
# 同源部署：API base 留空，前端调用自身域名
# Same-origin deploy: empty base so the UI calls its own host.
# 若前端要指向独立后端域名，在 build 时传 --build-arg VITE_API_BASE=https://...
ARG VITE_API_BASE=""
ENV VITE_API_BASE=$VITE_API_BASE
RUN npm run build

# ---- Stage 2: Python API 服务 / Python API server ----
FROM python:3.12-slim
WORKDIR /app

# 先装依赖，利用缓存 / install deps first for layer caching
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 复制后端源码（含 routers/ 等子目录）/ copy backend source (incl. routers/)
COPY . .

# 若镜像内没有 config.yaml，则用示例生成（环境变量仍可覆盖）
# Provide a default config if none is baked in (env vars still override).
RUN cp -n config.example.yaml config.yaml 2>/dev/null || true

# 用构建好的前端覆盖 / drop in the built frontend
COPY --from=frontend-build /app/frontend/dist ./frontend/dist

ENV REVERIE_BUCKETS_DIR=/app/buckets
VOLUME ["/app/buckets"]

EXPOSE 8080
CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8080"]
