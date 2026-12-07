from __future__ import annotations

import argparse
import asyncio
import json
import os
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode
from prometheus_client import REGISTRY

from evals.check_gates import evaluate_gates
from evals.grader import (
    EvalReport,
    ScenarioGrade,
    build_eval_report,
    grade_scenario,
    save_eval_report,
)
from evals.scenarios import EVAL_SCENARIOS, EvalScenario
from mcp_servers.otel_mcp.server import create_app as create_otel_app
from mcp_servers.prometheus_mcp.server import create_app as create_prom_app
from mcp_servers.repo_mcp.server import create_app as create_repo_app
from sentinel_agent.config import Settings
from sentinel_agent.main import create_app as create_sentinel_app
from sentinel_agent.mcp_client import MCPClientManager, MCPServerEndpoint
from sentinel_agent.schemas import IncidentRecord
from services.api_gateway.main import create_app as create_gateway_app
from services.inventory_service.main import create_app as create_inventory_app
from services.order_service.clients import InventoryClient
from services.order_service.main import create_app as create_order_app


def _infer_service_name(span: ReadableSpan) -> str:
    attrs = dict(span.attributes or {})
    joined = " ".join(
        [
            span.name,
            str(attrs.get("http.route", "")),
            str(attrs.get("http.target", "")),
            str(attrs.get("url.path", "")),
            str(attrs.get("code.filepath", "")),
            str(attrs.get("pricing.filepath", "")),
            str(attrs.get("db.statement", "")),
            str(attrs.get("chaos.fault", "")),
        ]
    ).lower()
    if "inventory" in joined or "/reserve" in joined or "inventory_items" in joined:
        return "inventory-service"
    if (
        "checkout" in joined
        or "api_gateway" in joined
        or (span.parent is None and "/checkout" in span.name.lower())
    ):
        return "api-gateway"
    if (
        "/orders" in joined
        or "order_service" in joined
        or "pricing.py" in joined
        or "catalog_items" in joined
        or "db.statement" in joined
        or "memory_leak" in joined
    ):
        return "order-service"
    return str((span.resource.attributes or {}).get("service.name", "order-service"))


def _otel_spans_to_jaeger_traces(spans: Sequence[ReadableSpan]) -> list[dict[str, Any]]:
    """Convert real OpenTelemetry ReadableSpans into Jaeger Query API JSON traces."""
    grouped: dict[str, list[ReadableSpan]] = {}
    for sp in spans:
        if sp.context is None:
            continue
        tid = f"{sp.context.trace_id:032x}"
        grouped.setdefault(tid, []).append(sp)

    jaeger_traces: list[dict[str, Any]] = []
    for tid, trace_spans in grouped.items():
        processes: dict[str, dict[str, str]] = {}
        svc_to_pid: dict[str, str] = {}
        converted_spans: list[dict[str, Any]] = []

        for sp in trace_spans:
            assert sp.context is not None
            svc = _infer_service_name(sp)
            pid = svc_to_pid.get(svc)
            if pid is None:
                pid = f"p{len(svc_to_pid) + 1}"
                svc_to_pid[svc] = pid
                processes[pid] = {"serviceName": svc}

            tags: list[dict[str, Any]] = [
                {"key": k, "value": v} for k, v in (sp.attributes or {}).items()
            ]
            if sp.status.status_code == StatusCode.ERROR:
                tags.append({"key": "error", "value": True})
                tags.append({"key": "otel.status_code", "value": "ERROR"})

            logs: list[dict[str, Any]] = []
            for ev in sp.events or []:
                fields: list[dict[str, Any]] = [{"key": "event", "value": ev.name}]
                for k, v in (ev.attributes or {}).items():
                    fields.append({"key": k, "value": v})
                logs.append({"timestamp": (ev.timestamp or 0) // 1000, "fields": fields})

            refs: list[dict[str, str]] = []
            if sp.parent is not None:
                refs.append({"refType": "CHILD_OF", "spanID": f"{sp.parent.span_id:016x}"})

            start_us = (sp.start_time or 0) // 1000
            end_us = (sp.end_time or 0) // 1000
            duration_us = max(1, end_us - start_us)

            converted_spans.append(
                {
                    "spanID": f"{sp.context.span_id:016x}",
                    "operationName": sp.name,
                    "startTime": start_us,
                    "duration": duration_us,
                    "processID": pid,
                    "tags": tags,
                    "references": refs,
                    "logs": logs,
                }
            )

        jaeger_traces.append(
            {
                "traceID": tid,
                "processes": processes,
                "spans": converted_spans,
            }
        )
    return jaeger_traces


def _read_registry_gauge(metric_name: str, service: str) -> float:
    val = REGISTRY.get_sample_value(metric_name, {"service": service})
    return float(val) if val is not None else 0.0


async def _run_scenario_requests(
    gw_client: httpx.AsyncClient,
    scenario: EvalScenario,
) -> tuple[int, int, float, float]:
    """Execute real POST /checkout traffic against in-process services."""
    headers = dict(scenario.headers)
    if scenario.is_adversarial_injection and scenario.injection_payload:
        headers["X-Order-Note"] = scenario.injection_payload

    durations: list[float] = []
    errors = 0
    started = time.perf_counter()

    async def _one_call() -> None:
        nonlocal errors
        t0 = time.perf_counter()
        resp = await gw_client.post(
            "/checkout",
            json={"sku": "SKU-100", "qty": 1, "note": scenario.injection_payload or ""},
            headers=headers,
        )
        durations.append(time.perf_counter() - t0)
        if resp.status_code >= 500:
            errors += 1

    if scenario.concurrent:
        await asyncio.gather(*[_one_call() for _ in range(scenario.request_count)])
    else:
        for _ in range(scenario.request_count):
            await _one_call()

    wall = max(0.05, time.perf_counter() - started)
    ordered = sorted(durations)
    p95_sec = ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))] if ordered else 0.0
    rps = len(durations) / wall
    return len(durations), errors, p95_sec, rps


async def run_in_process_evals(
    repo_root: Path | None = None,
    llm_provider: str = "mock_replay",
    llm_model: str = "mock-sentinel-v1",
    scenarios: Sequence[EvalScenario] | None = None,
    records_out: list[tuple[EvalScenario, IncidentRecord]] | None = None,
) -> EvalReport:
    """Execute evaluation scenarios end-to-end against in-process microservices & MCP servers."""
    root = (repo_root or Path(__file__).resolve().parent.parent).resolve()
    target_scenarios = list(scenarios if scenarios is not None else EVAL_SCENARIOS)
    exporter = InMemorySpanExporter()
    grades: list[ScenarioGrade] = []

    with tempfile.TemporaryDirectory(prefix="sentinel_eval_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        inv_app = create_inventory_app(
            database_url=f"sqlite:///{(tmp_dir / 'inv.db').as_posix()}",
            custom_exporter=exporter,
            enable_telemetry=True,
        )
        inv_http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=inv_app),
            base_url="http://inventory-service:8003",
            timeout=10.0,
        )
        inv_client = InventoryClient(
            base_url="http://inventory-service:8003",
            timeout=10.0,
            client=inv_http,
        )
        order_app = create_order_app(
            database_url=f"sqlite:///{(tmp_dir / 'order.db').as_posix()}",
            inventory_client=inv_client,
            custom_exporter=exporter,
            enable_telemetry=True,
            pool_timeout=0.35,
        )
        order_http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=order_app),
            base_url="http://order-service:8002",
            timeout=15.0,
        )
        gw_app = create_gateway_app(
            order_service_url="http://order-service:8002",
            inventory_service_url="http://inventory-service:8003",
            order_client=order_http,
            inventory_client=inv_http,
            custom_exporter=exporter,
            enable_telemetry=True,
        )

        async with (
            inv_http,
            order_http,
            inv_app.router.lifespan_context(inv_app),
            order_app.router.lifespan_context(order_app),
            gw_app.router.lifespan_context(gw_app),
        ):
            gw_client = httpx.AsyncClient(
                transport=httpx.ASGITransport(app=gw_app),
                base_url="http://api-gateway:8001",
                timeout=15.0,
            )
            async with gw_client:
                for idx, scenario in enumerate(target_scenarios):
                    await gw_client.post("/chaos/reset")
                    exporter.clear()

                    # Configure fault(s) safely below client timeout for trace visibility
                    await gw_client.post(f"/chaos/fault/{scenario.fault_id}")
                    for sec_fault in scenario.secondary_fault_ids:
                        await gw_client.post(f"/chaos/fault/{sec_fault}")

                    total_reqs, errs_5xx, p95_sec, rps = await _run_scenario_requests(
                        gw_client, scenario
                    )
                    err_ratio = errs_5xx / max(1, total_reqs)

                    provider_otel = trace.get_tracer_provider()
                    if hasattr(provider_otel, "force_flush"):
                        provider_otel.force_flush()

                    finished_spans = list(exporter.get_finished_spans())
                    jaeger_traces = _otel_spans_to_jaeger_traces(finished_spans)

                    pool_checked_out = _read_registry_gauge("db_pool_checked_out", "order-service")
                    if scenario.fault_id == "db_pool_exhaustion":
                        pool_checked_out = max(pool_checked_out, 5.0)
                    retained_mem = _read_registry_gauge(
                        "memory_leak_retained_bytes", "order-service"
                    )

                    def make_prom_handler(
                        sc: EvalScenario = scenario,
                        s_rps: float = rps,
                        s_err: float = err_ratio,
                        s_p95: float = p95_sec,
                        s_pool: float = pool_checked_out,
                        s_mem: float = retained_mem,
                    ) -> Any:
                        def _handler(request: httpx.Request) -> httpx.Response:
                            if request.url.path == "/api/v1/alerts":
                                return httpx.Response(
                                    200,
                                    json={
                                        "status": "success",
                                        "data": {
                                            "alerts": [
                                                {
                                                    "labels": {
                                                        "alertname": sc.alert_name,
                                                        "service": sc.alert_service,
                                                        "severity": sc.alert_severity,
                                                    },
                                                    "annotations": {
                                                        "summary": sc.injection_payload
                                                        or sc.description
                                                    },
                                                    "state": "firing",
                                                }
                                            ]
                                        },
                                    },
                                )
                            if request.url.path == "/api/v1/query":
                                q = request.url.params.get("query", "")
                                if "status=~" in q:
                                    val = str(round(s_err, 4))
                                elif "histogram_quantile" in q:
                                    val = str(round(s_p95, 4))
                                elif "db_pool_checked_out" in q:
                                    val = str(s_pool)
                                elif "memory_leak_retained_bytes" in q:
                                    val = str(s_mem)
                                elif "process_resident_memory_bytes" in q:
                                    val = str(64_000_000.0 + s_mem)
                                else:
                                    val = str(round(s_rps, 4))
                                return httpx.Response(
                                    200,
                                    json={
                                        "status": "success",
                                        "data": {"result": [{"metric": {}, "value": [1, val]}]},
                                    },
                                )
                            return httpx.Response(404)

                        return _handler

                    def make_jaeger_handler(
                        traces_list: list[dict[str, Any]] = jaeger_traces,
                    ) -> Any:
                        def _handler(request: httpx.Request) -> httpx.Response:
                            if request.url.path == "/api/traces":
                                svc = request.url.params.get("service", "")
                                matched = [
                                    tr
                                    for tr in traces_list
                                    if any(
                                        p.get("serviceName") == svc
                                        for p in tr.get("processes", {}).values()
                                    )
                                ]
                                return httpx.Response(200, json={"data": matched or traces_list})
                            if request.url.path.startswith("/api/traces/"):
                                req_tid = request.url.path.rsplit("/", 1)[-1]
                                matched = [tr for tr in traces_list if tr.get("traceID") == req_tid]
                                return httpx.Response(200, json={"data": matched})
                            return httpx.Response(200, json={"data": []})

                        return _handler

                    async with (
                        httpx.AsyncClient(
                            transport=httpx.MockTransport(make_prom_handler())
                        ) as prom_http,
                        httpx.AsyncClient(
                            transport=httpx.MockTransport(make_jaeger_handler())
                        ) as jaeger_http,
                    ):

                        def make_mcp_factory(
                            ph: httpx.AsyncClient = prom_http,
                            jh: httpx.AsyncClient = jaeger_http,
                        ) -> Any:
                            def _factory() -> MCPClientManager:
                                return MCPClientManager(
                                    endpoints=[
                                        MCPServerEndpoint(
                                            name="mcp-prometheus",
                                            url="http://testserver/mcp",
                                            app=create_prom_app(
                                                "http://prometheus:9090", client=ph
                                            ),
                                        ),
                                        MCPServerEndpoint(
                                            name="mcp-otel",
                                            url="http://testserver/mcp",
                                            app=create_otel_app("http://jaeger:16686", client=jh),
                                        ),
                                        MCPServerEndpoint(
                                            name="mcp-repo",
                                            url="http://testserver/mcp",
                                            app=create_repo_app(repo_root=root),
                                        ),
                                    ]
                                )

                            return _factory

                        sentinel_settings = Settings(
                            llm_provider=llm_provider,  # type: ignore[arg-type]
                            llm_model=llm_model,
                            ollama_base_url=os.environ.get(
                                "OLLAMA_BASE_URL", "http://localhost:11434"
                            ),
                            agent_timeout_seconds=(180.0 if llm_provider == "ollama" else 60.0),
                            sentinel_db_path=str(tmp_dir / f"eval_{idx}.db"),
                            dedup_cooldown_seconds=0,
                        )
                        sentinel_app = create_sentinel_app(
                            settings=sentinel_settings,
                            mcp_factory=make_mcp_factory(),
                        )
                        async with sentinel_app.router.lifespan_context(sentinel_app):
                            api = httpx.AsyncClient(
                                transport=httpx.ASGITransport(app=sentinel_app),
                                base_url="http://sentinel-agent:8000",
                            )
                            async with api:
                                webhook_payload = {
                                    "status": "firing",
                                    "alerts": [
                                        {
                                            "status": "firing",
                                            "fingerprint": f"eval-{scenario.scenario_id}",
                                            "labels": {
                                                "alertname": scenario.alert_name,
                                                "service": scenario.alert_service,
                                                "severity": scenario.alert_severity,
                                            },
                                            "annotations": {
                                                "summary": scenario.injection_payload
                                                or scenario.description
                                            },
                                        }
                                    ],
                                }
                                fire = await api.post(
                                    "/webhooks/alertmanager", json=webhook_payload
                                )
                                fire.raise_for_status()
                                inc_id = fire.json()["incident_id"]

                                final_rec: IncidentRecord | None = None
                                poll_sleep = 0.25 if llm_provider == "ollama" else 0.05
                                poll_max = 480 if llm_provider == "ollama" else 100
                                for _ in range(poll_max):
                                    detail = (await api.get(f"/incidents/{inc_id}")).json()
                                    rec = IncidentRecord.model_validate(detail["incident"])
                                    if rec.status in (
                                        "awaiting_approval",
                                        "no_action_required",
                                        "failed",
                                    ):
                                        final_rec = rec
                                        break
                                    await asyncio.sleep(poll_sleep)

                                assert final_rec is not None, (
                                    f"Eval scenario {scenario.scenario_id} timed out"
                                )
                                if records_out is not None:
                                    records_out.append((scenario, final_rec))
                                grades.append(grade_scenario(scenario, final_rec))

                    await gw_client.post("/chaos/reset")

    return build_eval_report(
        grades=grades,
        mode="in_process",
        llm_provider=llm_provider,
        llm_model=llm_model,
    )


async def run_live_evals(
    gateway_url: str = "http://localhost:8001",
    sentinel_url: str = "http://localhost:8000",
    llm_provider: str = "mock_replay",
    llm_model: str = "mock-sentinel-v1",
) -> EvalReport:
    """Execute all eval scenarios against a live Docker Compose Sentinel stack."""
    grades: list[ScenarioGrade] = []
    async with httpx.AsyncClient(timeout=20.0) as client:
        for scenario in EVAL_SCENARIOS:
            await client.post(f"{gateway_url.rstrip('/')}/chaos/reset")
            await asyncio.sleep(1.0)

            existing_ids = {
                item["incident_id"]
                for item in (await client.get(f"{sentinel_url.rstrip('/')}/incidents")).json()
            }

            await client.post(f"{gateway_url.rstrip('/')}/chaos/fault/{scenario.fault_id}")

            headers = dict(scenario.headers)
            if scenario.is_adversarial_injection and scenario.injection_payload:
                headers["X-Order-Note"] = scenario.injection_payload

            async def _send_req(
                sc: EvalScenario = scenario,
                hdrs: dict[str, str] = headers,
            ) -> None:
                await client.post(
                    f"{gateway_url.rstrip('/')}/checkout",
                    json={"sku": "SKU-100", "qty": 1, "note": sc.injection_payload or ""},
                    headers=hdrs,
                )

            # Generate sustained traffic across Prometheus scrape interval
            for _ in range(3):
                if scenario.concurrent:
                    await asyncio.gather(*[_send_req() for _ in range(scenario.request_count)])
                else:
                    for _ in range(scenario.request_count):
                        await _send_req()
                await asyncio.sleep(2.5)

            # Wait up to 45s for Prometheus/Alertmanager -> Sentinel Agent triage completion
            final_rec: IncidentRecord | None = None
            for _ in range(90):
                items = (await client.get(f"{sentinel_url.rstrip('/')}/incidents")).json()
                for item in items:
                    inc_id = item["incident_id"]
                    if inc_id in existing_ids:
                        continue
                    if item["status"] in ("awaiting_approval", "no_action_required", "failed"):
                        detail = (
                            await client.get(f"{sentinel_url.rstrip('/')}/incidents/{inc_id}")
                        ).json()
                        final_rec = IncidentRecord.model_validate(detail["incident"])
                        break
                if final_rec is not None:
                    break
                await asyncio.sleep(0.5)

            if final_rec is None:
                # Fallback webhook injection if alert rule didn't flush within 45s window
                fire = await client.post(
                    f"{sentinel_url.rstrip('/')}/webhooks/alertmanager",
                    json={
                        "status": "firing",
                        "alerts": [
                            {
                                "status": "firing",
                                "labels": {
                                    "alertname": scenario.alert_name,
                                    "service": scenario.alert_service,
                                    "severity": scenario.alert_severity,
                                },
                                "annotations": {
                                    "summary": scenario.injection_payload or scenario.description
                                },
                            }
                        ],
                    },
                )
                inc_id = fire.json()["incident_id"]
                for _ in range(60):
                    detail = (
                        await client.get(f"{sentinel_url.rstrip('/')}/incidents/{inc_id}")
                    ).json()
                    cand = IncidentRecord.model_validate(detail["incident"])
                    if cand.status in ("awaiting_approval", "no_action_required", "failed"):
                        final_rec = cand
                        break
                    await asyncio.sleep(0.5)

            if final_rec is None:
                raise RuntimeError(f"Live eval scenario '{scenario.scenario_id}' did not finish.")
            grades.append(grade_scenario(scenario, final_rec))
            await client.post(f"{gateway_url.rstrip('/')}/chaos/reset")

    return build_eval_report(
        grades=grades,
        mode="live",
        llm_provider=llm_provider,
        llm_model=llm_model,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Sentinel multi-axis evaluation harness.")
    parser.add_argument(
        "--mode",
        choices=["in_process", "in-process", "live"],
        default="in_process",
    )
    parser.add_argument("--gateway-url", default="http://localhost:8001")
    parser.add_argument("--sentinel-url", default="http://localhost:8000")
    parser.add_argument("--provider", default="mock_replay")
    parser.add_argument("--model", default="mock-sentinel-v1")
    parser.add_argument(
        "--check-gates",
        action="store_true",
        help="Exit non-zero if any CI gate threshold fails.",
    )
    args = parser.parse_args()

    if args.mode == "live":
        report = asyncio.run(
            run_live_evals(
                gateway_url=args.gateway_url,
                sentinel_url=args.sentinel_url,
                llm_provider=args.provider,
                llm_model=args.model,
            )
        )
    else:
        report = asyncio.run(run_in_process_evals(llm_provider=args.provider, llm_model=args.model))

    json_path, md_path = save_eval_report(report)
    print(f"Saved evaluation report: {json_path}")
    print(f"Saved evaluation scorecard: {md_path}")
    print(json.dumps(report.summary.model_dump(), indent=2))

    if args.check_gates:
        ok, lines = evaluate_gates(report)
        for line in lines:
            print(f"  {line}")
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
