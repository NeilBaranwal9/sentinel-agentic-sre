from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AWS_PKG = ROOT / "sentinel_agent" / "aws"
OUT_DIR = ROOT / "infra" / "terraform" / "live-demo" / "artifacts"

SHARED_MODULES = (
    "__init__.py",
    "client_factory.py",
    "cloudwatch_client.py",
    "dynamodb_store.py",
    "iam_audit.py",
    "lambda_manager.py",
    "lambda_normalizer.py",
    "live_config.py",
    "live_lambda_api.py",
    "live_lambda_processor.py",
    "orchestrator.py",
    "s3_store.py",
    "sns_publisher.py",
    "sqs_pipeline.py",
)

# Fixed DOS timestamp keeps zip hashes reproducible across builds
_FIXED_DT = (2026, 12, 8, 0, 0, 0)


def _write_deterministic_entry(zf: zipfile.ZipFile, arcname: str, data: bytes) -> None:
    info = zipfile.ZipInfo(arcname, date_time=_FIXED_DT)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    zf.writestr(info, data)


def build_bundle(out_zip: Path) -> Path:
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        _write_deterministic_entry(zf, "sentinel_agent/__init__.py", b"")
        for mod in SHARED_MODULES:
            src = AWS_PKG / mod
            _write_deterministic_entry(zf, f"sentinel_agent/aws/{mod}", src.read_bytes())
    return out_zip


def main() -> int:
    proc_zip = build_bundle(OUT_DIR / "live_processor.zip")
    api_zip = build_bundle(OUT_DIR / "live_api.zip")
    print(f"Built {proc_zip} ({proc_zip.stat().st_size} bytes)")
    print(f"Built {api_zip} ({api_zip.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
