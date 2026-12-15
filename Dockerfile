# Stage 1: Build the React + Vite frontend
FROM node:22-alpine AS builder
WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY index.html tsconfig.json vite.config.ts ./
COPY src ./src
RUN npm run build

# Stage 2: Python FastAPI runtime serving API + built SPA
FROM python:3.12-slim AS runtime
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

COPY fastapi_service/requirements.txt ./fastapi_service/requirements.txt
RUN pip install --no-cache-dir -r fastapi_service/requirements.txt

COPY fastapi_service ./fastapi_service
COPY --from=builder /app/dist ./dist

RUN groupadd --system appgroup \
    && useradd --system --gid appgroup --create-home --home-dir /home/appuser appuser \
    && chown -R appuser:appgroup /app /home/appuser

USER appuser

EXPOSE 8000

CMD ["uvicorn", "fastapi_service.main:app", "--host", "0.0.0.0", "--port", "8000"]
