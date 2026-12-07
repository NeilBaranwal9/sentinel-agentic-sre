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
    "sqlalchemy[asyncio]>=2.0.35,<3.0.0"

COPY sentinel_agent/__init__.py /app/sentinel_agent/__init__.py
COPY sentinel_agent/schemas.py /app/sentinel_agent/schemas.py
COPY sentinel_agent/sanitizer.py /app/sentinel_agent/sanitizer.py
COPY remediation_executor /app/remediation_executor

RUN chown -R appuser:appuser /app

USER appuser

EXPOSE 8104

HEALTHCHECK --interval=10s --timeout=5s --start-period=10s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8104/health', timeout=3)"

CMD ["uvicorn", "remediation_executor.service:app", "--host", "0.0.0.0", "--port", "8104"]
