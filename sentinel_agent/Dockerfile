FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --shell /bin/bash appuser

RUN pip install --no-cache-dir \
    "fastapi>=0.115.0,<1.0.0" \
    "uvicorn[standard]>=0.32.0,<1.0.0" \
    "pydantic>=2.9.0,<3.0.0" \
    "pydantic-settings>=2.6.0,<3.0.0" \
    "httpx>=0.27.2,<1.0.0" \
    "sqlalchemy[asyncio]>=2.0.35,<3.0.0" \
    "psycopg[binary]>=3.2.3,<4.0.0" \
    "mcp>=1.3.0,<2.0.0" \
    "PyYAML>=6.0,<7.0" \
    "PyJWT>=2.9.0,<3.0.0" \
    "cryptography>=43.0.0" \
    "boto3>=1.35.0,<2.0.0" \
    "pytest>=8.3.0,<9.0.0"

COPY sentinel_agent /app/sentinel_agent
COPY mcp_servers/__init__.py /app/mcp_servers/__init__.py
COPY mcp_servers/common /app/mcp_servers/common
COPY remediation_executor /app/remediation_executor
COPY evals/results /app/evals/results
COPY runbooks /app/runbooks
RUN mkdir -p /app/evals/results /tmp/sentinel_postmortems /tmp/sentinel_worktrees \
    && chown -R appuser:appuser /app /tmp \
    && su - appuser -c "git config --global --add safe.directory '*'"

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=5s --start-period=15s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["uvicorn", "sentinel_agent.main:app", "--host", "0.0.0.0", "--port", "8000"]
