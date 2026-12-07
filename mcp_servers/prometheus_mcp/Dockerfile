FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY mcp_servers ./mcp_servers

RUN pip install --no-cache-dir \
    "mcp>=1.3.0,<2.0.0" \
    "httpx>=0.27.2" \
    "uvicorn[standard]>=0.32.0" \
    "starlette>=0.40.0" \
    "pydantic>=2.9.0"

RUN useradd --create-home --shell /bin/bash appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8101

HEALTHCHECK --interval=5s --timeout=3s --start-period=5s --retries=6 \
    CMD curl -fsS http://127.0.0.1:8101/health || exit 1

CMD ["uvicorn", "mcp_servers.prometheus_mcp.server:app", "--host", "0.0.0.0", "--port", "8101"]
