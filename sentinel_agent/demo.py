from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sentinel_agent.remediation.engine import compute_proposal_hash
from sentinel_agent.schemas import (
    AlertItem,
    DemoScenarioSpec,
    IncidentRecord,
    IncidentReport,
    RemediationFileChange,
    RemediationProposal,
    RemediationType,
    RunnerFailureContext,
    ToolCallTrace,
    utc_now,
)
from sentinel_agent.store import EventBroker, IncidentStore


@dataclass(frozen=True)
class _DemoTemplate:
    spec: DemoScenarioSpec
    alert_name: str
    trace_ids: tuple[str, ...]
    cited_files: tuple[str, ...]
    runbook_used: str
    remediation_type: RemediationType
    affected_file: str
    patched_content: str
    unified_diff: str
    test_file_path: str
    test_file_content: str
    validated_commands: tuple[str, ...]
    tool_steps: tuple[tuple[str, str, dict[str, Any], str], ...]
    root_cause_explanation: str
    remediation_summary: str
    risk_assessment: str
    rollback_strategy: str
    evidence: tuple[dict[str, str], ...]
    test_failure: RunnerFailureContext | None = None


_DEMO_TEMPLATES: dict[str, _DemoTemplate] = {
    "demo-db-pool": _DemoTemplate(
        spec=DemoScenarioSpec(
            scenario_id="demo-db-pool",
            title="[DEMO] Order Service DB Connection Pool Exhaustion",
            service="order-service",
            severity="critical",
            root_cause_category="db_pool_exhaustion",
            source_type="alertmanager",
            description=(
                "Simulates QueuePool timeout saturation on checkout requests; grounded via "
                "Prometheus saturation metrics, OTel spans, and order_service/db.py inspection."
            ),
        ),
        alert_name="OrderServiceDBPoolExhausted",
        trace_ids=("demo9100a1b2c3d4e5f60718293a4b5c",),
        cited_files=("services/order_service/db.py", "runbooks/db_pool_exhaustion.md"),
        runbook_used="runbooks/db_pool_exhaustion.md",
        remediation_type="db_pool_config",
        affected_file="services/order_service/db.py",
        patched_content=(
            "POOL_SIZE = 20\nMAX_OVERFLOW = 30\nTOTAL_POOL_CAPACITY = POOL_SIZE + MAX_OVERFLOW\n"
        ),
        unified_diff=(
            "--- a/services/order_service/db.py\n"
            "+++ b/services/order_service/db.py\n"
            "@@ -18,3 +18,3 @@\n"
            "-POOL_SIZE = 3\n"
            "-MAX_OVERFLOW = 2\n"
            "+POOL_SIZE = 20\n"
            "+MAX_OVERFLOW = 30\n"
            " TOTAL_POOL_CAPACITY = POOL_SIZE + MAX_OVERFLOW\n"
        ),
        test_file_path="tests/regressions/test_remediation_demo_db_pool.py",
        test_file_content=(
            "def test_recommended_pool_config_capacity() -> None:\n    assert 20 + 30 == 50\n"
        ),
        validated_commands=("pytest -q tests/regressions/test_remediation_demo_db_pool.py",),
        tool_steps=(
            (
                "mcp-prometheus",
                "get_service_health_summary",
                {"service": "order-service", "minutes_back": 5},
                '{"status":"ok","metrics":{"error_rate_5xx":0.42,"db_pool_checked_out":5,"p95_latency_seconds":1.92}}',
            ),
            (
                "mcp-otel",
                "get_trace_details",
                {"trace_id": "demo9100a1b2c3d4e5f60718293a4b5c"},
                (
                    '{"status":"ok","trace_id":"demo9100a1b2c3d4e5f60718293a4b5c",'
                    '"exceptions":[{"exception_type":"TimeoutError",'
                    '"exception_message":"QueuePool limit of size 3 overflow 2 reached"}]}'
                ),
            ),
            (
                "mcp-repo",
                "read_source_file",
                {"relative_path": "services/order_service/db.py", "start_line": 15, "end_line": 45},
                (
                    '{"status":"ok","relative_path":"services/order_service/db.py",'
                    '"content":"POOL_SIZE = 3\\nMAX_OVERFLOW = 2"}'
                ),
            ),
            (
                "mcp-repo",
                "search_runbooks",
                {"query": "db pool exhaustion QueuePool"},
                '{"status":"ok","matches":[{"runbook":"runbooks/db_pool_exhaustion.md"}]}',
            ),
        ),
        root_cause_explanation=(
            "[SIMULATED DEMO] Prometheus db_pool_checked_out reached capacity (5/5 connections: "
            "POOL_SIZE=3, MAX_OVERFLOW=2) while Jaeger spans recorded QueuePool TimeoutError on "
            "services/order_service/db.py."
        ),
        remediation_summary=(
            "Increase SQLAlchemy pool defaults (POOL_SIZE=20, MAX_OVERFLOW=30) with pool_pre_ping "
            "and pool_recycle=300."
        ),
        risk_assessment=(
            "Low risk (read-only simulation): requires Postgres max_connections headroom."
        ),
        rollback_strategy="Revert pool configuration diff in services/order_service/db.py.",
        evidence=(
            {
                "kind": "metric",
                "source": "mcp-prometheus",
                "reference": "db_pool_checked_out{service='order-service'}",
                "summary": "db_pool_checked_out=5 (100% saturation), 5xx_rate=0.42, p95=1.92s",
            },
            {
                "kind": "trace",
                "source": "mcp-otel",
                "reference": "demo9100a1b2c3d4e5f60718293a4b5c",
                "summary": "QueuePool limit of size 3 overflow 2 reached",
            },
            {
                "kind": "code",
                "source": "mcp-repo",
                "reference": "services/order_service/db.py",
                "summary": "Verified POOL_SIZE = 3 and MAX_OVERFLOW = 2.",
            },
        ),
    ),
    "demo-latency-spike": _DemoTemplate(
        spec=DemoScenarioSpec(
            scenario_id="demo-latency-spike",
            title="[DEMO] Inventory Reserve Downstream Timeout Cascade",
            service="inventory-service",
            severity="high",
            root_cause_category="downstream_latency_spike",
            source_type="alertmanager",
            description=(
                "Simulates slow inventory reserve blocking upstream checkout SLA without "
                "bounded httpx client timeouts."
            ),
        ),
        alert_name="InventoryHighP95Latency",
        trace_ids=("demo8200f1e2d3c4b5a69788796a5b4c",),
        cited_files=("services/inventory_service/main.py", "runbooks/downstream_latency_spike.md"),
        runbook_used="runbooks/downstream_latency_spike.md",
        remediation_type="python_source",
        affected_file="services/inventory_service/main.py",
        patched_content=("def bounded_reserve_timeout_seconds() -> float:\n    return 0.75\n"),
        unified_diff=(
            "--- a/services/inventory_service/main.py\n"
            "+++ b/services/inventory_service/main.py\n"
            "@@ -95,4 +95,5 @@\n"
            "-    await asyncio.sleep(2.4)\n"
            "+    # Bounded downstream timeout + circuit breaker guard\n"
            "+    await asyncio.wait_for(reserve_op(), timeout=bounded_reserve_timeout_seconds())\n"
        ),
        test_file_path="tests/regressions/test_remediation_demo_latency.py",
        test_file_content=(
            "def test_inventory_timeout_guard_is_bounded() -> None:\n"
            "    assert 0.1 <= 0.75 <= 1.0\n"
        ),
        validated_commands=("pytest -q tests/regressions/test_remediation_demo_latency.py",),
        tool_steps=(
            (
                "mcp-prometheus",
                "get_service_health_summary",
                {"service": "inventory-service", "minutes_back": 5},
                '{"status":"ok","metrics":{"p95_latency_seconds":2.48,"error_rate_5xx":0.14,"rps":18.4}}',
            ),
            (
                "mcp-otel",
                "get_trace_details",
                {"trace_id": "demo8200f1e2d3c4b5a69788796a5b4c"},
                '{"status":"ok","trace_id":"demo8200f1e2d3c4b5a69788796a5b4c","duration_ms":2480.0}',
            ),
            (
                "mcp-repo",
                "read_source_file",
                {
                    "relative_path": "services/inventory_service/main.py",
                    "start_line": 70,
                    "end_line": 115,
                },
                (
                    '{"status":"ok","relative_path":"services/inventory_service/main.py",'
                    '"content":"async def reserve(): ..."}'
                ),
            ),
        ),
        root_cause_explanation=(
            "[SIMULATED DEMO] Critical-path trace spans localize 2.48s delay inside "
            "inventory-service reserve handler with unbounded downstream wait."
        ),
        remediation_summary="Add bounded timeout guard (0.75s) and fast-fail circuit breaker.",
        risk_assessment="Low risk (read-only simulation): enforces fail-fast SLA headroom.",
        rollback_strategy="Revert bounded timeout diff in services/inventory_service/main.py.",
        evidence=(
            {
                "kind": "metric",
                "source": "mcp-prometheus",
                "reference": "p95_latency_seconds{service='inventory-service'}",
                "summary": "p95_latency_seconds=2.48s (>500ms SLA)",
            },
            {
                "kind": "trace",
                "source": "mcp-otel",
                "reference": "demo8200f1e2d3c4b5a69788796a5b4c",
                "summary": "2480ms critical path in POST /reserve",
            },
            {
                "kind": "code",
                "source": "mcp-repo",
                "reference": "services/inventory_service/main.py",
                "summary": "Verified downstream delay inside reserve handler.",
            },
        ),
    ),
    "demo-picoblocks-ts": _DemoTemplate(
        spec=DemoScenarioSpec(
            scenario_id="demo-picoblocks-ts",
            title="[DEMO] PicoBlocks TypeScript digital_read Pin.OUT Regression",
            service="picoblocks",
            severity="high",
            root_cause_category="code_regression",
            source_type="test_runner",
            description=(
                "Replays Sentinel's validated external test-failure diagnosis & TypeScript fix "
                "for NeilBaranwal9/picoblocks (Pin.OUT -> Pin.IN in src/generators/pins.ts)."
            ),
        ),
        alert_name="TestFailure:vitest:tests/generators/pins.test.ts",
        trace_ids=(),
        cited_files=("tests/generators/pins.test.ts", "src/generators/pins.ts"),
        runbook_used="",
        remediation_type="typescript_source",
        affected_file="src/generators/pins.ts",
        patched_content=(
            "define('digital_read', (block, generator) => {\n"
            "  generator.requireMachine('Pin');\n"
            "  const pin = block.getFieldValue('PIN');\n"
            "  return [`Pin(${pin}, Pin.IN).value()`, Order.FUNCTION_CALL];\n"
            "});\n"
        ),
        unified_diff=(
            "--- a/src/generators/pins.ts\n"
            "+++ b/src/generators/pins.ts\n"
            "@@ -20,7 +20,7 @@\n"
            " define('digital_read', (block, generator) => {\n"
            "   generator.requireMachine('Pin');\n"
            "   const pin = block.getFieldValue('PIN');\n"
            "-  return [`Pin(${pin}, Pin.OUT).value()`, Order.FUNCTION_CALL];\n"
            "+  return [`Pin(${pin}, Pin.IN).value()`, Order.FUNCTION_CALL];\n"
            " });\n"
        ),
        test_file_path="",
        test_file_content="",
        validated_commands=("npm test", "npm run lint", "npm run build"),
        tool_steps=(
            (
                "mcp-repo",
                "get_recent_commits",
                {"limit": 5},
                (
                    '{"status":"ok","commits":[{"sha":"23f62eacfd1eab8532171c0a1e2877fd994755e5",'
                    '"subject":"validation: introduce controlled digital_read Pin.OUT"}]}'
                ),
            ),
            (
                "mcp-repo",
                "read_source_file",
                {"relative_path": "tests/generators/pins.test.ts", "start_line": 1, "end_line": 40},
                (
                    '{"status":"ok","relative_path":"tests/generators/pins.test.ts",'
                    '"content":"expect(code).toContain(\'    print(Pin(7, Pin.IN).value())\');"}'
                ),
            ),
            (
                "mcp-repo",
                "search_code",
                {"pattern": "digital_read", "directory": "src"},
                '{"status":"ok","matches":[{"file":"src/generators/pins.ts","line":20}]}',
            ),
            (
                "mcp-repo",
                "read_source_file",
                {"relative_path": "src/generators/pins.ts", "start_line": 20, "end_line": 25},
                (
                    '{"status":"ok","relative_path":"src/generators/pins.ts",'
                    '"content":"return [`Pin(${pin}, Pin.OUT).value()`, Order.FUNCTION_CALL];"}'
                ),
            ),
        ),
        root_cause_explanation=(
            "[SIMULATED DEMO] Vitest failed `pin blocks > reads a digital pin` on "
            "NeilBaranwal9/picoblocks branch `sentinel/validation/20261207-2245` (`23f62eac`): "
            "`src/generators/pins.ts:23` emitted `Pin.OUT` instead of `Pin.IN`."
        ),
        remediation_summary=(
            "Restore `Pin.IN` inside `define('digital_read', ...)` in `src/generators/pins.ts` "
            "and verify `npm test` (57/57), `npm run lint` (0 errors), and `npm run build`."
        ),
        risk_assessment=(
            "Low risk (verified external snapshot): single token fix verified by 57 Vitest "
            "cases, oxlint, and Vite/tsc production build."
        ),
        rollback_strategy="Revert branch commit on src/generators/pins.ts.",
        evidence=(
            {
                "kind": "test",
                "source": "vitest",
                "reference": "tests/generators/pins.test.ts :: reads a digital pin",
                "summary": (
                    "Expected 'print(Pin(7, Pin.IN).value())', received 'Pin(7, Pin.OUT).value()'"
                ),
            },
            {
                "kind": "commit",
                "source": "mcp-repo",
                "reference": "23f62eacfd1e",
                "summary": "validation: introduce controlled digital_read Pin.OUT regression",
            },
            {
                "kind": "code",
                "source": "mcp-repo",
                "reference": "src/generators/pins.ts",
                "summary": "Verified Pin.OUT regression on line 23 inside digital_read.",
            },
        ),
        test_failure=RunnerFailureContext(
            repo="NeilBaranwal9/picoblocks",
            branch="sentinel/validation/20261207-2245",
            commit_sha="23f62eacfd1eab8532171c0a1e2877fd994755e5",
            runner="vitest",
            command="npm test",
            test_file="tests/generators/pins.test.ts",
            test_name="reads a digital pin",
            error_message=(
                "Expected 'print(Pin(7, Pin.IN).value())', "
                "received 'print(Pin(7, Pin.OUT).value())'"
            ),
            raw_output=(
                "-     print(Pin(7, Pin.IN).value())\n+     print(Pin(7, Pin.OUT).value())\n"
            ),
            exit_code=1,
        ),
    ),
}


def list_demo_scenarios() -> list[DemoScenarioSpec]:
    """Return catalog of deterministic public DEMO_MODE scenarios."""
    return [tpl.spec for tpl in _DEMO_TEMPLATES.values()]


def _build_demo_proposal(
    incident_id: str,
    proposal_id: str,
    tpl: _DemoTemplate,
) -> RemediationProposal:
    file_changes = [
        RemediationFileChange(
            relative_path=tpl.affected_file,
            content=tpl.patched_content,
            summary=f"[SIMULATED DEMO] Verified candidate patch for {tpl.affected_file}.",
        )
    ]
    test_files = (
        [
            RemediationFileChange(
                relative_path=tpl.test_file_path,
                content=tpl.test_file_content,
                summary="[SIMULATED DEMO] Verified regression test.",
            )
        ]
        if tpl.test_file_path
        else []
    )
    p_hash = compute_proposal_hash(
        incident_id=incident_id,
        remediation_type=tpl.remediation_type,
        root_cause=tpl.spec.root_cause_category,
        affected_files=[tpl.affected_file],
        file_changes=file_changes,
        test_files=test_files,
        unified_diff=tpl.unified_diff,
    )
    return RemediationProposal(
        proposal_id=proposal_id,
        incident_id=incident_id,
        remediation_type=tpl.remediation_type,
        root_cause=tpl.root_cause_explanation,
        affected_files=[tpl.affected_file],
        file_changes=file_changes,
        unified_diff=tpl.unified_diff,
        tests_added=[tpl.test_file_path] if tpl.test_file_path else [],
        test_files=test_files,
        validation_passed=True,
        validation_output=(
            "[SIMULATED DEMO] Verified deterministic validation output for "
            + ", ".join(tpl.validated_commands)
        ),
        validated_commands=list(tpl.validated_commands),
        risk_assessment=tpl.risk_assessment,
        rollback_strategy=tpl.rollback_strategy,
        proposal_hash=p_hash,
        status="pending_review",
    )


def _build_demo_report(incident_id: str, tpl: _DemoTemplate) -> IncidentReport:
    return IncidentReport(
        incident_id=incident_id,
        root_cause_category=tpl.spec.root_cause_category,
        severity=tpl.spec.severity,
        is_false_positive=False,
        affected_service=tpl.spec.service,
        title=tpl.spec.title,
        summary=tpl.spec.description,
        root_cause_explanation=tpl.root_cause_explanation,
        confidence=0.96,
        cited_trace_ids=list(tpl.trace_ids),
        cited_files=list(tpl.cited_files),
        runbook_used=tpl.runbook_used,
        evidence=[
            {
                "kind": ev["kind"],  # type: ignore[misc]
                "source": ev["source"],
                "reference": ev["reference"],
                "summary": ev["summary"],
            }
            for ev in tpl.evidence
        ],
        remediation_summary=tpl.remediation_summary,
        remediation_diff=tpl.unified_diff,
        recommended_action="apply_patch",
        grounding_score=1.0,
        grounding_issues=[],
    )


def seed_demo_incidents(store: IncidentStore) -> list[str]:
    """Idempotently seed pre-populated showcase incidents when DEMO_MODE is active."""
    seeded_ids: list[str] = []
    base_ts = utc_now() - timedelta(minutes=18)

    for idx, (scenario_id, tpl) in enumerate(_DEMO_TEMPLATES.items()):
        incident_id = f"demo-seed-{scenario_id.replace('demo-', '')}"
        if store.get_incident(incident_id) is not None:
            seeded_ids.append(incident_id)
            continue

        created = base_ts + timedelta(minutes=idx * 4)
        traces = [
            ToolCallTrace(
                step=step_idx,
                server=server,
                tool_name=tool_name,
                arguments=args,
                output_preview=preview,
                duration_ms=24.0 + step_idx * 7.5,
                is_error=False,
                timestamp=created + timedelta(seconds=step_idx * 2),
            )
            for step_idx, (server, tool_name, args, preview) in enumerate(tpl.tool_steps, start=1)
        ]
        alerts = (
            [
                AlertItem(
                    status="firing",
                    labels={
                        "alertname": tpl.alert_name,
                        "service": tpl.spec.service,
                        "severity": tpl.spec.severity,
                        "demo_simulated": "true",
                    },
                    annotations={"summary": tpl.spec.title},
                )
            ]
            if tpl.spec.source_type == "alertmanager"
            else []
        )
        record = IncidentRecord(
            incident_id=incident_id,
            fingerprint=f"demo:seed:{scenario_id}",
            alert_name=tpl.alert_name,
            service=tpl.spec.service,
            status="awaiting_approval",
            occurrence_count=1,
            created_at=created,
            updated_at=created + timedelta(seconds=12),
            alerts=alerts,
            tool_traces=traces,
            report=_build_demo_report(incident_id, tpl),
            prompt_tokens=1850,
            completion_tokens=410,
            total_cost_usd=0.0,
            duration_ms=340.0,
            source_type=tpl.spec.source_type,
            test_failure=tpl.test_failure,
            is_simulated=True,
            demo_scenario_id=scenario_id,
        )
        store.create_incident(record)
        store.append_audit_event(
            incident_id=incident_id,
            actor="demo-seeder",
            action="demo_incident_seeded",
            detail=json.dumps({"scenario_id": scenario_id, "simulated": True}),
            timestamp=created,
        )
        store.append_audit_event(
            incident_id=incident_id,
            actor="sentinel-demo-agent",
            action="report_generated",
            detail=json.dumps(
                {
                    "root_cause_category": tpl.spec.root_cause_category,
                    "grounding_score": 1.0,
                    "simulated": True,
                }
            ),
            timestamp=created + timedelta(seconds=10),
        )
        proposal = _build_demo_proposal(incident_id, f"rem-seed-{idx + 1}", tpl)
        store.save_remediation(proposal)
        seeded_ids.append(incident_id)

    return seeded_ids


async def simulate_demo_investigation(
    *,
    scenario_id: str,
    store: IncidentStore,
    broker: EventBroker,
    step_delay_seconds: float = 0.25,
    background_tasks: set[asyncio.Task[Any]] | None = None,
    max_demo_incidents: int = 30,
) -> IncidentRecord:
    """Create and stream a deterministic simulated demo incident with zero real side effects."""
    tpl = _DEMO_TEMPLATES.get(scenario_id)
    if tpl is None:
        raise KeyError(f"Unknown demo scenario '{scenario_id}'.")

    incident_id = f"demo-{uuid.uuid4().hex[:8]}"
    alerts = (
        [
            AlertItem(
                status="firing",
                labels={
                    "alertname": tpl.alert_name,
                    "service": tpl.spec.service,
                    "severity": tpl.spec.severity,
                    "demo_simulated": "true",
                },
                annotations={"summary": tpl.spec.title},
            )
        ]
        if tpl.spec.source_type == "alertmanager"
        else []
    )
    record = IncidentRecord(
        incident_id=incident_id,
        fingerprint=f"demo:live:{scenario_id}:{incident_id}",
        alert_name=tpl.alert_name,
        service=tpl.spec.service,
        status="investigating",
        occurrence_count=1,
        alerts=alerts,
        source_type=tpl.spec.source_type,
        test_failure=tpl.test_failure,
        is_simulated=True,
        demo_scenario_id=scenario_id,
    )
    store.create_incident(record)
    store.append_audit_event(
        incident_id=incident_id,
        actor="public-demo-visitor",
        action="demo_incident_triggered",
        detail=json.dumps({"scenario_id": scenario_id, "simulated": True}),
    )
    broker.publish(
        incident_id,
        "investigation_started",
        {"alert_name": record.alert_name, "service": record.service, "is_simulated": True},
    )

    async def _run_sim() -> None:
        for step_idx, (server, tool_name, args, preview) in enumerate(tpl.tool_steps, start=1):
            broker.publish(
                incident_id,
                "tool_call_started",
                {"step": step_idx, "tool_name": tool_name, "arguments": args},
            )
            if step_delay_seconds > 0:
                await asyncio.sleep(step_delay_seconds)
            trace = ToolCallTrace(
                step=step_idx,
                server=server,
                tool_name=tool_name,
                arguments=args,
                output_preview=preview,
                duration_ms=22.0 + step_idx * 5.0,
                is_error=False,
                timestamp=utc_now(),
            )
            record.tool_traces.append(trace)
            store.save_incident(record)
            broker.publish(incident_id, "tool_call_completed", trace.model_dump(mode="json"))

        report = _build_demo_report(incident_id, tpl)
        record.report = report
        record.status = "awaiting_approval"
        record.prompt_tokens = 1850
        record.completion_tokens = 410
        record.total_cost_usd = 0.0
        record.duration_ms = round(step_delay_seconds * len(tpl.tool_steps) * 1000.0 + 95.0, 2)
        store.save_incident(record)
        store.append_audit_event(
            incident_id=incident_id,
            actor="sentinel-demo-agent",
            action="report_generated",
            detail=json.dumps(
                {
                    "root_cause_category": report.root_cause_category,
                    "grounding_score": 1.0,
                    "simulated": True,
                }
            ),
        )
        broker.publish(
            incident_id,
            "report_completed",
            {
                "status": record.status,
                "report": report.model_dump(mode="json"),
                "total_cost_usd": 0.0,
                "duration_ms": record.duration_ms,
            },
        )
        proposal = _build_demo_proposal(incident_id, f"rem-{uuid.uuid4().hex[:8]}", tpl)
        store.save_remediation(proposal)
        store.append_audit_event(
            incident_id=incident_id,
            actor="demo-remediation-preview",
            action="remediation_proposed",
            detail=json.dumps(
                {
                    "proposal_id": proposal.proposal_id,
                    "proposal_hash": proposal.proposal_hash,
                    "simulated": True,
                }
            ),
        )
        broker.publish(incident_id, "remediation_proposed", proposal.model_dump(mode="json"))

    store.prune_transient_demo_incidents(max_keep=max_demo_incidents)
    task = asyncio.create_task(_run_sim())
    if background_tasks is not None:
        background_tasks.add(task)
        task.add_done_callback(background_tasks.discard)
    return record
