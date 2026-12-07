FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY services ./services

RUN pip install --no-cache-dir \
    "fastapi>=0.115.0" \
    "uvicorn[standard]>=0.32.0" \
    "pydantic>=2.9.0" \
    "pydantic-settings>=2.6.0" \
    "httpx>=0.27.2" \
    "sqlalchemy[asyncio]>=2.0.35" \
    "psycopg[binary]>=3.2.3" \
    "prometheus-client>=0.21.0" \
    "opentelemetry-api>=1.28.0" \
    "opentelemetry-sdk>=1.28.0" \
    "opentelemetry-exporter-otlp-proto-http>=1.28.0" \
    "opentelemetry-instrumentation-fastapi>=0.49b0" \
    "opentelemetry-instrumentation-httpx>=0.49b0" \
    "opentelemetry-instrumentation-sqlalchemy>=0.49b0"

RUN useradd --create-home --shell /bin/bash appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8003

HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=6 \
    CMD curl -fsS http://127.0.0.1:8003/health || exit 1

CMD ["uvicorn", "services.inventory_service.main:app", "--host", "0.0.0.0", "--port", "8003"]
