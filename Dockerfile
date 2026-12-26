# Public demo image (Hugging Face Spaces, or any Docker host): dashboard + playground with
# rules + ML detection, in demo mode (see src/shoji/demo.py). Build and run locally:
#   docker build -t shoji . && docker run -p 7860:7860 -e GROQ_API_KEY=... shoji

# 1. The React dashboard.
FROM node:22-slim AS dashboard
WORKDIR /build/dashboard
COPY dashboard/package.json dashboard/package-lock.json ./
RUN npm ci
COPY dashboard/ ./
RUN npm run build -- --outDir /build/static

# 2. The proxy, CPU-only PyTorch, and the NER model baked in so start-up needs no download.
FROM python:3.12-slim
ARG SHOJI_ML_MODEL=urchade/gliner_multi_pii-v1
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/opt/hf \
    SHOJI_HOST=0.0.0.0 \
    SHOJI_PORT=7860 \
    SHOJI_DEMO=true \
    SHOJI_ML=true \
    SHOJI_ML_MODEL=${SHOJI_ML_MODEL} \
    SHOJI_DEFAULT_MODEL=openai/gpt-oss-20b \
    SHOJI_AUDIT_DB=/tmp/shoji_audit.db \
    SHOJI_DASHBOARD_DIR=/opt/dashboard

WORKDIR /app
RUN pip install torch --index-url https://download.pytorch.org/whl/cpu
COPY pyproject.toml README.md ./
COPY src/ src/
RUN pip install ".[ml]"
RUN python -c "from gliner import GLiNER; GLiNER.from_pretrained('${SHOJI_ML_MODEL}')" \
    && chmod -R a+rX /opt/hf
COPY --from=dashboard /build/static /opt/dashboard

# Spaces runs the container as user 1000.
RUN useradd --uid 1000 --create-home shoji
USER shoji
EXPOSE 7860
CMD ["python", "-m", "shoji"]
