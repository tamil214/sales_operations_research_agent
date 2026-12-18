# Sales Ops Research — single-image full-stack build.
# Stage 1 builds the React client; stage 2 serves API + client from FastAPI.

# --- Stage 1: build the web client ---
FROM node:22-alpine AS web-build
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# --- Stage 2: API + static client ---
FROM python:3.12-slim

WORKDIR /app

# Install uv from its official image
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# Copy dependency manifests first so this layer is cached across code changes
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

# Copy application source and the built client
COPY src/ ./src/
COPY --from=web-build /web/dist ./web/dist

ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8000

CMD ["uvicorn", "sales_ops.api:app", "--host", "0.0.0.0", "--port", "8000"]
