import os
import sys
import tempfile
from pathlib import Path

import pytest

# Prevent module-level app imports from locking OTel or reading host .env overrides
os.environ.setdefault("DISABLE_TELEMETRY", "1")
os.environ.setdefault("LLM_PROVIDER", "mock_replay")
os.environ.setdefault("LLM_MODEL", "mock-sentinel-v1")
os.environ.setdefault("SENTINEL_DATABASE_URL", "")
os.environ.setdefault(
    "SENTINEL_DB_PATH",
    os.path.join(tempfile.gettempdir(), "sentinel_agent_test.db"),
)

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@pytest.fixture(scope="session")
def repo_root() -> Path:
    """Return the repository root path."""
    return REPO_ROOT
