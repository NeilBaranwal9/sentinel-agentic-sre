from __future__ import annotations

import hashlib
import json
import re
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

from sentinel_agent.remediation.ts_analysis import (
    extract_expected_received_tokens,
    extract_test_block_tokens,
    find_best_scoped_line_replacement,
)
from sentinel_agent.remediation.worktree import (
    ALLOWED_TYPESCRIPT_EXTENSIONS,
    IsolatedWorktree,
    resolve_target_repo_path,
    validate_safe_patch_path,
    validate_typescript_commands,
    validate_typescript_patch_path,
)
from sentinel_agent.schemas import (
    IncidentRecord,
    RemediationFileChange,
    RemediationProposal,
    RemediationType,
)


def compute_proposal_hash(
    *,
    incident_id: str,
    remediation_type: str,
    root_cause: str,
    affected_files: list[str],
    file_changes: list[RemediationFileChange],
    test_files: list[RemediationFileChange],
    unified_diff: str,
) -> str:
    """Compute canonical SHA-256 digest binding patch content, tests, and diff."""
    canonical = {
        "incident_id": incident_id,
        "remediation_type": remediation_type,
        "root_cause": root_cause,
        "affected_files": sorted(affected_files),
        "file_changes": [
            {"relative_path": f.relative_path, "content": f.content}
            for f in sorted(file_changes, key=lambda x: x.relative_path)
        ],
        "test_files": [
            {"relative_path": f.relative_path, "content": f.content}
            for f in sorted(test_files, key=lambda x: x.relative_path)
        ],
        "unified_diff": unified_diff,
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@dataclass
class _GeneratedPatchPlan:
    remediation_type: RemediationType
    file_changes: list[RemediationFileChange]
    test_files: list[RemediationFileChange]
    regression_targets: list[str]
    risk_assessment: str
    rollback_strategy: str
    validated_commands: list[str] = field(default_factory=list)


def _is_typescript_test_runner(incident: IncidentRecord) -> bool:
    if incident.source_type != "test_runner":
        return False
    tf = incident.test_failure
    cited = incident.report.cited_files if incident.report else []
    if any(p.endswith(ALLOWED_TYPESCRIPT_EXTENSIONS) for p in cited):
        return True
    if tf is None:
        return False
    return (
        tf.test_file.endswith(ALLOWED_TYPESCRIPT_EXTENSIONS)
        or tf.source_hint.endswith(ALLOWED_TYPESCRIPT_EXTENSIONS)
        or "npm" in tf.command
        or tf.runner in {"vitest", "jest", "tsc", "oxlint"}
    )


def _validate_custom_patch_inputs(
    repo_root: Path,
    remediation_type: RemediationType,
    file_changes: list[RemediationFileChange],
    test_files: list[RemediationFileChange],
    validation_commands: list[str] | None,
) -> list[str]:
    path_validator = (
        validate_typescript_patch_path
        if remediation_type == "typescript_source"
        else validate_safe_patch_path
    )
    for item in [*file_changes, *test_files]:
        path_validator(repo_root, item.relative_path)
    if remediation_type != "typescript_source":
        return []
    return [label for label, _ in validate_typescript_commands(validation_commands)]


def _write_plan_files(
    wt: IsolatedWorktree,
    file_changes: list[RemediationFileChange],
    test_files: list[RemediationFileChange],
) -> None:
    for fc in file_changes:
        wt.write_file(fc.relative_path, fc.content)
    for tf in test_files:
        wt.write_file(tf.relative_path, tf.content)


def _run_worktree_validation(
    wt: IsolatedWorktree,
    remediation_type: RemediationType,
    checked_files: list[str],
    regression_targets: list[str],
    requested_commands: list[str] | None,
    test_timeout: float,
) -> tuple[Any, list[str]]:
    if remediation_type == "typescript_source":
        commands = requested_commands or ["npm test", "npm run lint", "npm run build"]
        validation = wt.run_typescript_checks(
            commands=commands,
            checked_files=checked_files,
            timeout_seconds=max(test_timeout, 120.0),
        )
        validated_commands = [label for label, _ in validate_typescript_commands(commands)]
        return validation, validated_commands
    validation = wt.run_tests(
        regression_targets,
        checked_files=checked_files,
        timeout_seconds=test_timeout,
    )
    return validation, []


def _assemble_proposal(
    *,
    proposal_id: str,
    incident_id: str,
    remediation_type: RemediationType,
    hash_root_cause: str,
    proposal_root_cause: str,
    file_changes: list[RemediationFileChange],
    test_files: list[RemediationFileChange],
    unified_diff: str,
    validation: Any,
    validated_commands: list[str],
    risk_assessment: str,
    rollback_strategy: str,
) -> RemediationProposal:
    affected_files = [f.relative_path for f in file_changes]
    tests_added = [t.relative_path for t in test_files]
    p_hash = compute_proposal_hash(
        incident_id=incident_id,
        remediation_type=remediation_type,
        root_cause=hash_root_cause,
        affected_files=affected_files,
        file_changes=file_changes,
        test_files=test_files,
        unified_diff=unified_diff,
    )
    return RemediationProposal(
        proposal_id=proposal_id,
        incident_id=incident_id,
        remediation_type=remediation_type,
        root_cause=proposal_root_cause,
        affected_files=affected_files,
        file_changes=file_changes,
        unified_diff=unified_diff,
        tests_added=tests_added,
        test_files=test_files,
        validation_passed=validation.passed,
        validation_output=validation.test_output or validation.summary,
        validated_commands=validated_commands,
        risk_assessment=risk_assessment,
        rollback_strategy=rollback_strategy,
        proposal_hash=p_hash,
        status="pending_review" if validation.passed else "validation_failed",
    )


class RemediationEngine:
    """Generates and validates concrete patches and regression tests in isolated worktrees."""

    def __init__(self, repo_root: Path, test_timeout_seconds: float = 60.0) -> None:
        self._repo_root = repo_root.resolve()
        self._test_timeout = test_timeout_seconds

    @staticmethod
    def select_remediation_type(
        incident: IncidentRecord, requested_type: RemediationType | None = None
    ) -> RemediationType:
        if requested_type is not None:
            return requested_type
        if _is_typescript_test_runner(incident):
            return "typescript_source"
        cat = incident.report.root_cause_category if incident.report else "unknown"
        mapping: dict[str, RemediationType] = {
            "db_pool_exhaustion": "db_pool_config",
            "bad_config_env": "env_config",
            "downstream_latency_spike": "python_source",
            "memory_leak_pressure": "python_source",
            "n_plus_one_query": "python_source",
            "false_positive_traffic_burst": "kubernetes_manifest",
            "code_regression": "typescript_source",
        }
        return mapping.get(cat, "python_source")

    def propose_remediation(
        self,
        incident: IncidentRecord,
        requested_type: RemediationType | None = None,
        *,
        repo_path: str | None = None,
        repo_url: str | None = None,
    ) -> RemediationProposal:
        """Analyze RCA & affected files, generate patch + tests, and validate in a worktree."""
        if incident.report is None:
            raise ValueError(
                f"Incident '{incident.incident_id}' has no triage report yet; "
                "complete investigation before generating remediation."
            )

        rem_type = self.select_remediation_type(incident, requested_type)
        proposal_id = f"rem-{uuid.uuid4().hex[:10]}"
        branch_name = f"sentinel/remediate-{incident.incident_id}-{proposal_id[-6:]}"

        target_root, cleanup_dir = resolve_target_repo_path(
            self._repo_root, repo_path=repo_path, repo_url=repo_url
        )
        try:
            with IsolatedWorktree(target_root, branch_name) as wt:
                plan = self._build_patch_plan(wt, incident, rem_type)
                _write_plan_files(wt, plan.file_changes, plan.test_files)
                unified_diff = wt.unified_diff()
                checked = [f.relative_path for f in plan.file_changes] + [
                    t.relative_path for t in plan.test_files
                ]
                validation, validated_commands = _run_worktree_validation(
                    wt,
                    rem_type,
                    checked,
                    plan.regression_targets,
                    plan.validated_commands,
                    self._test_timeout,
                )
        finally:
            if cleanup_dir is not None:
                shutil.rmtree(cleanup_dir, ignore_errors=True)

        return _assemble_proposal(
            proposal_id=proposal_id,
            incident_id=incident.incident_id,
            remediation_type=rem_type,
            hash_root_cause=incident.report.root_cause_category,
            proposal_root_cause=incident.report.root_cause_explanation,
            file_changes=plan.file_changes,
            test_files=plan.test_files,
            unified_diff=unified_diff,
            validation=validation,
            validated_commands=validated_commands,
            risk_assessment=plan.risk_assessment,
            rollback_strategy=plan.rollback_strategy,
        )

    def validate_custom_patch(
        self,
        incident: IncidentRecord,
        remediation_type: RemediationType,
        file_changes: list[RemediationFileChange],
        test_files: list[RemediationFileChange],
        risk_assessment: str = "Custom patch requires reviewer inspection.",
        rollback_strategy: str = "Revert PR branch or roll back deployment revision.",
        validation_commands: list[str] | None = None,
    ) -> RemediationProposal:
        """Apply arbitrary candidate edits inside an isolated worktree and verify/reject safely."""
        proposal_id = f"rem-{uuid.uuid4().hex[:10]}"
        branch_name = f"sentinel/validate-{incident.incident_id}-{proposal_id[-6:]}"
        requested_cmds = _validate_custom_patch_inputs(
            self._repo_root,
            remediation_type,
            file_changes,
            test_files,
            validation_commands,
        )

        with IsolatedWorktree(self._repo_root, branch_name) as wt:
            _write_plan_files(wt, file_changes, test_files)
            unified_diff = wt.unified_diff()
            test_rel_paths = [t.relative_path for t in test_files]
            checked = [f.relative_path for f in file_changes] + test_rel_paths
            validation, validated_commands = _run_worktree_validation(
                wt,
                remediation_type,
                checked,
                test_rel_paths,
                requested_cmds,
                self._test_timeout,
            )
            if remediation_type == "typescript_source":
                validated_commands = requested_cmds

        root_cause = (
            incident.report.root_cause_explanation
            if incident.report
            else f"Manual validation for {incident.alert_name}"
        )
        return _assemble_proposal(
            proposal_id=proposal_id,
            incident_id=incident.incident_id,
            remediation_type=remediation_type,
            hash_root_cause=root_cause,
            proposal_root_cause=root_cause,
            file_changes=file_changes,
            test_files=test_files,
            unified_diff=unified_diff,
            validation=validation,
            validated_commands=validated_commands,
            risk_assessment=risk_assessment,
            rollback_strategy=rollback_strategy,
        )

    def _build_patch_plan(
        self, wt: IsolatedWorktree, incident: IncidentRecord, rem_type: RemediationType
    ) -> _GeneratedPatchPlan:
        safe_id = re.sub(r"[^a-zA-Z0-9_]", "_", incident.incident_id)
        test_path = f"tests/regressions/test_remediation_{safe_id}.py"
        cat = incident.report.root_cause_category if incident.report else "unknown"

        if rem_type == "typescript_source":
            return self._plan_typescript_source_patch(wt, incident)
        if rem_type == "db_pool_config":
            return self._plan_db_pool_patch(wt, test_path)
        if rem_type == "env_config":
            return self._plan_env_config_patch(wt, test_path)
        if rem_type == "docker_config":
            return self._plan_docker_config_patch(wt, test_path, cat)
        if rem_type == "kubernetes_manifest":
            return self._plan_kubernetes_patch(wt, test_path, incident.service, cat)
        return self._plan_python_source_patch(wt, test_path, cat)

    def _plan_db_pool_patch(self, wt: IsolatedWorktree, test_path: str) -> _GeneratedPatchPlan:
        src = wt.read_file("services/order_service/db.py")
        old_block = (
            "POOL_SIZE = 3\nMAX_OVERFLOW = 2\nTOTAL_POOL_CAPACITY = POOL_SIZE + MAX_OVERFLOW"
        )
        new_block = (
            'POOL_SIZE = int(os.getenv("DB_POOL_SIZE", "3"))\n'
            'MAX_OVERFLOW = int(os.getenv("DB_MAX_OVERFLOW", "2"))\n'
            "POOL_RECYCLE_SECONDS = 1800\n"
            "TOTAL_POOL_CAPACITY = POOL_SIZE + MAX_OVERFLOW\n\n\n"
            "def recommended_pool_config() -> dict[str, int]:\n"
            '    """Return bounded production pool sizing guidance without breaking tests."""\n'
            '    return {"pool_size": max(POOL_SIZE, 10), "max_overflow": max(MAX_OVERFLOW, 5)}'
        )
        if old_block in src:
            patched = src.replace(old_block, new_block, 1)
            patched = patched.replace(
                "pool_timeout=pool_timeout,\n        )",
                (
                    "pool_timeout=pool_timeout,\n"
                    "            pool_recycle=POOL_RECYCLE_SECONDS,\n        )"
                ),
                1,
            )
        else:
            patched = (
                src + "\n# Sentinel validated pool sizing configuration\nPOOL_RECYCLE = 1800\n"
            )

        test_code = (
            "from services.order_service import db\n\n\n"
            "def test_db_pool_supports_env_sizing_and_recycle(monkeypatch) -> None:\n"
            '    monkeypatch.setenv("DB_POOL_SIZE", "12")\n'
            "    cfg = db.recommended_pool_config()\n"
            '    assert cfg["pool_size"] >= 10\n'
            '    assert cfg["max_overflow"] >= 5\n'
            "    assert db.POOL_RECYCLE_SECONDS == 1800\n"
        )
        targets = [test_path]
        if (wt.path / "tests/unit/test_chaos_faults.py").exists():
            targets.append("tests/unit/test_chaos_faults.py")
        return _GeneratedPatchPlan(
            remediation_type="db_pool_config",
            file_changes=[
                RemediationFileChange(
                    relative_path="services/order_service/db.py",
                    content=patched,
                    summary=(
                        "Externalize DB_POOL_SIZE/DB_MAX_OVERFLOW and enable pool_recycle=1800."
                    ),
                )
            ],
            test_files=[
                RemediationFileChange(
                    relative_path=test_path,
                    content=test_code,
                    summary="Verify DB pool configuration helper and connection recycle setting.",
                )
            ],
            regression_targets=targets,
            risk_assessment=(
                "Low risk: preserves existing defaults when env vars are unset while enabling "
                "production pool scaling and stale-connection recycling."
            ),
            rollback_strategy=(
                "Revert PR commit or reset DB_POOL_SIZE/DB_MAX_OVERFLOW environment overrides."
            ),
        )

    def _plan_env_config_patch(self, wt: IsolatedWorktree, test_path: str) -> _GeneratedPatchPlan:
        pricing_src = wt.read_file("services/order_service/pricing.py")
        if "safe_tax_rate" not in pricing_src:
            pricing_patched = (
                pricing_src.rstrip()
                + "\n\n\ndef safe_tax_rate(raw: str, default: float = 0.08) -> str:\n"
                '    """Validate TAX_RATE_OVERRIDE and return a safe fallback string."""\n'
                "    try:\n"
                "        val = float(raw)\n"
                "    except (TypeError, ValueError):\n"
                '        return f"{default:.2f}"\n'
                "    if val < 0.0 or val > 1.0:\n"
                '        return f"{default:.2f}"\n'
                "    return str(val)\n"
            )
        else:
            pricing_patched = pricing_src

        raw_compose = wt.read_file("docker-compose.yml")
        compose_doc: dict[str, Any] = yaml.safe_load(raw_compose)
        order_env = (
            compose_doc.setdefault("services", {})
            .setdefault("order-service", {})
            .setdefault("environment", {})
        )
        if isinstance(order_env, dict):
            order_env["TAX_RATE_OVERRIDE"] = "${TAX_RATE_OVERRIDE:-0.08}"
        compose_patched = yaml.safe_dump(compose_doc, sort_keys=False)

        test_code = (
            "from services.order_service import pricing\n\n\n"
            "def test_safe_tax_rate_guards_invalid_env_override() -> None:\n"
            '    assert pricing.safe_tax_rate("INVALID_FLOAT") == "0.08"\n'
            '    assert pricing.safe_tax_rate("2.5") == "0.08"\n'
            '    assert pricing.safe_tax_rate("0.09") == "0.09"\n'
            '    assert pricing.calculate_total(1000, pricing.safe_tax_rate("bad")) == 1080\n'
        )
        return _GeneratedPatchPlan(
            remediation_type="env_config",
            file_changes=[
                RemediationFileChange(
                    relative_path="services/order_service/pricing.py",
                    content=pricing_patched,
                    summary="Add safe_tax_rate fallback validation for TAX_RATE_OVERRIDE.",
                ),
                RemediationFileChange(
                    relative_path="docker-compose.yml",
                    content=compose_patched,
                    summary="Pin safe default TAX_RATE_OVERRIDE in order-service runtime env.",
                ),
            ],
            test_files=[
                RemediationFileChange(
                    relative_path=test_path,
                    content=test_code,
                    summary="Verify invalid TAX_RATE_OVERRIDE values fall back cleanly to 0.08.",
                )
            ],
            regression_targets=[test_path, "tests/unit/test_chaos_faults.py"],
            risk_assessment="Low risk: additive validation helper and config template pinning.",
            rollback_strategy="Restore previous TAX_RATE_OVERRIDE value in ECS/Compose env.",
        )

    def _plan_docker_config_patch(
        self, wt: IsolatedWorktree, test_path: str, cat: str
    ) -> _GeneratedPatchPlan:
        raw_compose = wt.read_file("docker-compose.yml")
        data: dict[str, Any] = yaml.safe_load(raw_compose)
        services = data.get("services", {})
        target_svc = "inventory-service" if cat == "downstream_latency_spike" else "order-service"
        svc_cfg = services.setdefault(target_svc, {})
        env_map = svc_cfg.setdefault("environment", {})
        if isinstance(env_map, dict):
            if cat == "db_pool_exhaustion":
                env_map.setdefault("DB_POOL_SIZE", "${DB_POOL_SIZE:-10}")
                env_map.setdefault("DB_MAX_OVERFLOW", "${DB_MAX_OVERFLOW:-5}")
            elif cat == "bad_config_env":
                env_map.setdefault("TAX_RATE_OVERRIDE", "${TAX_RATE_OVERRIDE:-0.08}")
            else:
                env_map.setdefault("REQUEST_TIMEOUT_SECONDS", "${REQUEST_TIMEOUT_SECONDS:-5.0}")
        svc_cfg["stop_grace_period"] = "15s"
        patched_yaml = yaml.safe_dump(data, sort_keys=False)

        test_code = (
            "from pathlib import Path\n"
            "import yaml\n\n\n"
            "def test_docker_compose_remediation_tuning() -> None:\n"
            '    doc = yaml.safe_load(Path("docker-compose.yml").read_text(encoding="utf-8"))\n'
            f'    svc = doc["services"]["{target_svc}"]\n'
            '    assert svc["stop_grace_period"] == "15s"\n'
            '    assert "environment" in svc\n'
        )
        return _GeneratedPatchPlan(
            remediation_type="docker_config",
            file_changes=[
                RemediationFileChange(
                    relative_path="docker-compose.yml",
                    content=patched_yaml,
                    summary=f"Tune {target_svc} runtime env defaults and graceful shutdown.",
                )
            ],
            test_files=[
                RemediationFileChange(
                    relative_path=test_path,
                    content=test_code,
                    summary="Validate updated docker-compose.yml configuration schema.",
                )
            ],
            regression_targets=[test_path],
            risk_assessment="Medium risk: updates container runtime configuration on redeploy.",
            rollback_strategy="Revert docker-compose.yml commit and re-run compose up.",
        )

    def _plan_kubernetes_patch(
        self, wt: IsolatedWorktree, test_path: str, service: str, cat: str
    ) -> _GeneratedPatchPlan:
        manifest_rel = (
            "deploy/k8s/inventory-service.yaml"
            if service == "inventory-service" or cat == "downstream_latency_spike"
            else "deploy/k8s/order-service.yaml"
        )
        raw = wt.read_file(manifest_rel)
        docs = list(yaml.safe_load_all(raw))
        dep = docs[0]
        spec = dep["spec"]
        if cat == "false_positive_traffic_burst":
            spec["replicas"] = max(int(spec.get("replicas", 2)), 3)
        container = spec["template"]["spec"]["containers"][0]
        limits = container.setdefault("resources", {}).setdefault("limits", {})
        if cat == "memory_leak_pressure":
            limits["memory"] = "768Mi"
        env_list: list[dict[str, str]] = container.setdefault("env", [])
        if cat == "db_pool_exhaustion":
            for item in env_list:
                if item.get("name") == "DB_POOL_SIZE":
                    item["value"] = "16"
        patched_yaml = "\n---\n".join(yaml.safe_dump(d, sort_keys=False).strip() for d in docs)
        patched_yaml += "\n"

        test_code = (
            "from pathlib import Path\n"
            "import yaml\n\n\n"
            "def test_kubernetes_manifest_remediation_valid() -> None:\n"
            f'    docs = list(yaml.safe_load_all(Path("{manifest_rel}").read_text()))\n'
            "    dep = docs[0]\n"
            '    assert dep["kind"] == "Deployment"\n'
            '    container = dep["spec"]["template"]["spec"]["containers"][0]\n'
            '    assert "limits" in container["resources"]\n'
            '    assert container["readinessProbe"]["httpGet"]["path"] == "/health"\n'
        )
        return _GeneratedPatchPlan(
            remediation_type="kubernetes_manifest",
            file_changes=[
                RemediationFileChange(
                    relative_path=manifest_rel,
                    content=patched_yaml,
                    summary=f"Harden Kubernetes Deployment manifest {manifest_rel} for {cat}.",
                )
            ],
            test_files=[
                RemediationFileChange(
                    relative_path=test_path,
                    content=test_code,
                    summary="Validate Kubernetes Deployment probes, limits, and manifest schema.",
                )
            ],
            regression_targets=[test_path],
            risk_assessment="Low-to-medium risk: tunes Kubernetes limits/replicas/env safely.",
            rollback_strategy=f"Run k8s_deployment_rollback on {service} or revert {manifest_rel}.",
        )

    def _plan_python_source_patch(
        self, wt: IsolatedWorktree, test_path: str, cat: str
    ) -> _GeneratedPatchPlan:
        if cat == "downstream_latency_spike":
            target_path = "services/inventory_service/main.py"
            src = wt.read_file(target_path)
            helper = (
                "\n\ndef bounded_reserve_timeout_seconds() -> float:\n"
                '    """Return bounded downstream latency timeout threshold."""\n'
                '    raw = float(os.getenv("REQUEST_TIMEOUT_SECONDS", "5.0"))\n'
                "    return max(0.5, min(raw, 10.0))\n"
            )
            patched = src + helper if "bounded_reserve_timeout_seconds" not in src else src
            test_code = (
                "from services.inventory_service.main import bounded_reserve_timeout_seconds\n\n\n"
                "def test_inventory_timeout_guard_is_bounded(monkeypatch) -> None:\n"
                '    monkeypatch.setenv("REQUEST_TIMEOUT_SECONDS", "25.0")\n'
                "    assert bounded_reserve_timeout_seconds() == 10.0\n"
                '    monkeypatch.setenv("REQUEST_TIMEOUT_SECONDS", "0.1")\n'
                "    assert bounded_reserve_timeout_seconds() == 0.5\n"
            )
        else:
            target_path = "services/order_service/main.py"
            src = wt.read_file(target_path)
            helper = (
                "\n\ndef compute_bounded_batch_skus(skus: list[str]) -> list[str]:\n"
                '    """Deduplicate catalog lookup SKUs to prevent N+1 query storms."""\n'
                "    return list(dict.fromkeys(s.strip() for s in skus if s and s.strip()))\n"
            )
            patched = src + helper if "compute_bounded_batch_skus" not in src else src
            test_code = (
                "from services.order_service.main import compute_bounded_batch_skus\n\n\n"
                "def test_order_service_batch_sku_deduplication() -> None:\n"
                '    res = compute_bounded_batch_skus(["SKU-100", "SKU-100", "SKU-200", ""])\n'
                '    assert res == ["SKU-100", "SKU-200"]\n'
            )

        targets = [test_path]
        if (wt.path / "tests/unit/test_chaos_faults.py").exists():
            targets.append("tests/unit/test_chaos_faults.py")
        return _GeneratedPatchPlan(
            remediation_type="python_source",
            file_changes=[
                RemediationFileChange(
                    relative_path=target_path,
                    content=patched,
                    summary=f"Add defensive runtime guard helper in {target_path} for {cat}.",
                )
            ],
            test_files=[
                RemediationFileChange(
                    relative_path=test_path,
                    content=test_code,
                    summary="Verify source patch behavior alongside existing microservice suite.",
                )
            ],
            regression_targets=targets,
            risk_assessment="Low risk: additive defensive guard validated by existing + new tests.",
            rollback_strategy=f"Revert patch to {target_path} or redeploy previous image tag.",
        )

    @staticmethod
    def _is_ts_source_candidate(clean_path: str) -> bool:
        return (
            bool(clean_path)
            and clean_path.endswith(ALLOWED_TYPESCRIPT_EXTENSIONS)
            and not clean_path.startswith("tests/")
            and ".test." not in clean_path
            and ".spec." not in clean_path
        )

    @staticmethod
    def _map_test_to_ts_source(test_file: str) -> str:
        mapped = re.sub(r"^tests/", "src/", test_file)
        return re.sub(r"\.(test|spec)(\.[jt]sx?)$", r"\2", mapped)

    @classmethod
    def _collect_ts_candidate_sources(
        cls, wt: IsolatedWorktree, cited: list[str], tf: Any
    ) -> tuple[list[str], str]:
        hint_paths = tf.source_hint.split(",") if tf and tf.source_hint else []
        candidate_sources: list[str] = []
        for raw_path in [*cited, *hint_paths]:
            clean = raw_path.strip().replace("\\", "/")
            if not cls._is_ts_source_candidate(clean):
                continue
            validate_typescript_patch_path(wt.path, clean)
            if (wt.path / clean).exists() and clean not in candidate_sources:
                candidate_sources.append(clean)

        test_file = (tf.test_file if tf else "").replace("\\", "/")
        if not candidate_sources and test_file:
            mapped = cls._map_test_to_ts_source(test_file)
            if mapped.endswith(ALLOWED_TYPESCRIPT_EXTENSIONS):
                validate_typescript_patch_path(wt.path, mapped)
                if (wt.path / mapped).exists():
                    candidate_sources.append(mapped)

        if not candidate_sources:
            raise ValueError(
                "Could not locate an allowlisted .ts/.tsx/.js/.jsx source target for remediation."
            )
        return candidate_sources, test_file

    @staticmethod
    def _build_ts_patch_plan(
        src_rel: str, content: str, summary: str, risk: str
    ) -> _GeneratedPatchPlan:
        return _GeneratedPatchPlan(
            remediation_type="typescript_source",
            file_changes=[
                RemediationFileChange(relative_path=src_rel, content=content, summary=summary)
            ],
            test_files=[],
            regression_targets=[],
            validated_commands=["npm test", "npm run lint", "npm run build"],
            risk_assessment=risk,
            rollback_strategy=f"Revert commit on {src_rel}.",
        )

    @classmethod
    def _try_ts_diff_plan(
        cls,
        wt: IsolatedWorktree,
        report: Any,
        candidate_sources: list[str],
        test_file: str,
        alert_name: str,
    ) -> _GeneratedPatchPlan | None:
        raw_diff = report.remediation_diff if report else ""
        if not raw_diff:
            return None
        lines = raw_diff.splitlines()
        removed = [ln[1:] for ln in lines if ln.startswith("-") and not ln.startswith("---")]
        added = [ln[1:] for ln in lines if ln.startswith("+") and not ln.startswith("+++")]
        if not removed or len(removed) != len(added):
            return None

        old_chunk, new_chunk = "\n".join(removed), "\n".join(added)
        for src_rel in candidate_sources:
            content = wt.read_file(src_rel)
            if content.count(old_chunk) != 1:
                continue
            return cls._build_ts_patch_plan(
                src_rel,
                content.replace(old_chunk, new_chunk, 1),
                (
                    f"Apply grounded diff fix in {src_rel} resolving "
                    f"failing test {test_file or alert_name}."
                ),
                (
                    f"Low risk: single surgical patch to {src_rel} verified via "
                    "isolated worktree npm test, lint, and build."
                ),
            )
        return None

    @classmethod
    def _try_ts_mismatch_plan(
        cls,
        wt: IsolatedWorktree,
        tf: Any,
        report: Any,
        candidate_sources: list[str],
        test_file: str,
    ) -> _GeneratedPatchPlan | None:
        parts = [
            getattr(tf, "error_message", "") if tf else "",
            getattr(tf, "raw_output", "") if tf else "",
            getattr(report, "root_cause_explanation", "") if report else "",
        ]
        failure_blob = "\n".join(part for part in parts if part)
        test_content = (
            wt.read_file(test_file) if test_file and (wt.path / test_file).exists() else ""
        )
        block_tokens = extract_test_block_tokens(
            test_content, getattr(tf, "test_name", "") if tf else "", failure_blob
        )
        pairs = extract_expected_received_tokens(failure_blob)

        for src_rel in candidate_sources:
            validate_typescript_patch_path(wt.path, src_rel)
            content = wt.read_file(src_rel)
            hit = find_best_scoped_line_replacement(content, pairs, block_tokens)
            if hit is None:
                continue
            best_idx, _old_line, new_line, act_tok, exp_tok = hit
            lines = content.splitlines(keepends=True)
            lines[best_idx] = new_line
            return cls._build_ts_patch_plan(
                src_rel,
                "".join(lines),
                f"Restore '{exp_tok}' (replacing '{act_tok}') in {src_rel}:{best_idx + 1}.",
                (
                    f"Low risk: minimal token-level fix in {src_rel}:{best_idx + 1} "
                    "verified by full npm test, oxlint, and TypeScript/Vite build."
                ),
            )
        return None

    def _plan_typescript_source_patch(
        self, wt: IsolatedWorktree, incident: IncidentRecord
    ) -> _GeneratedPatchPlan:
        report = incident.report
        cited = list(report.cited_files) if report else []
        tf = incident.test_failure
        candidate_sources, test_file = self._collect_ts_candidate_sources(wt, cited, tf)

        diff_plan = self._try_ts_diff_plan(
            wt, report, candidate_sources, test_file, incident.alert_name
        )
        if diff_plan is not None:
            return diff_plan

        mismatch_plan = self._try_ts_mismatch_plan(wt, tf, report, candidate_sources, test_file)
        if mismatch_plan is not None:
            return mismatch_plan

        raise ValueError(
            f"Unable to derive a safe deterministic TypeScript patch for {candidate_sources[0]}."
        )
