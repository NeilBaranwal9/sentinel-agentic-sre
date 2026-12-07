FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN useradd --create-home --shell /bin/bash appuser

RUN pip install --no-cache-dir \
    "fastapi>=0.115.0,<1.0.0" \
    "uvicorn[standard]>=0.32.0,<1.0.0" \
    "pydantic>=2.9.0,<3.0.0" \
    "pydantic-settings>=2.6.0,<3.0.0" \
    "httpx>=0.27.2,<1.0.0" \
    "sqlalchemy[asyncio]>=2.0.35,<3.0.0" \
    "psycopg[binary]>=3.2.3,<4.0.0" \
    "mcp>=1.3.0,<2.0.0"

COPY sentinel_agent /app/sentinel_agent
RUN mkdir -p /app/evals/results /tmp && chown -R appuser:appuser /app /tmp

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=5s --start-period=15s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["uvicorn", "sentinel_agent.main:app", "--host", "0.0.0.0", "--port", "8000"]
