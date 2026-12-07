from pathlib import Path

import pytest


@pytest.mark.unit
def test_repository_scaffold_exists(repo_root: Path) -> None:
    """Verify core top-level directories and runbooks exist."""
    for rel in [
        "services",
        "mcp_servers",
        "sentinel_agent",
        "evals",
        "runbooks",
        "observability",
        "frontend",
        "infra/terraform",
        "tests/unit",
    ]:
        assert (repo_root / rel).is_dir(), f"Missing directory: {rel}"

    runbooks = list((repo_root / "runbooks").glob("*.md"))
    assert len(runbooks) == 6
