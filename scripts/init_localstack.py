#!/usr/bin/env python3
"""Deterministic LocalStack initialization entrypoint (alias for bootstrap_cli)."""

from __future__ import annotations

from sentinel_agent.aws.bootstrap_cli import main

if __name__ == "__main__":
    raise SystemExit(main())
