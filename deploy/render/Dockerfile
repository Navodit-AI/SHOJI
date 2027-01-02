# Rules-only public demo for small free hosts (Render's free web service: 512 MB RAM).
# Same as the root Dockerfile minus PyTorch and the NER model: structured formats (Aadhaar,
# PAN, GSTIN, IFSC, UPI, phones, emails, cards, PIN-anchored addresses) are detected; names
# and organisations need the full image. Build from the repo root:
#   docker build -f deploy/render/Dockerfile -t shoji-rules . && docker run -p 7860:7860 shoji-rules

# 1. The React dashboard.
FROM node:22-slim AS dashboard
WORKDIR /build/dashboard
COPY dashboard/package.json dashboard/package-lock.json ./
RUN npm ci
COPY dashboard/ ./
RUN npm run build -- --outDir /build/static

# 2. The proxy, rules only.
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    SHOJI_HOST=0.0.0.0 \
    SHOJI_PORT=7860 \
    SHOJI_DEMO=true \
    SHOJI_ML=false \
    SHOJI_DEFAULT_MODEL=openai/gpt-oss-20b \
    SHOJI_AUDIT_DB=/tmp/shoji_audit.db \
    SHOJI_DASHBOARD_DIR=/opt/dashboard

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src/ src/
RUN pip install .
COPY --from=dashboard /build/static /opt/dashboard

RUN useradd --uid 1000 --create-home shoji
USER shoji
EXPOSE 7860
CMD ["python", "-m", "shoji"]
