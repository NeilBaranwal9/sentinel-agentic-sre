from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

import httpx


@dataclass
class SimulatedDeploymentState:
    """In-memory Kubernetes Deployment simulation for dev/testing without a live cluster."""

    name: str
    namespace: str = "sentinel"
    replicas: int = 2
    revision: int = 3
    image: str = "sentinel/service:v0.1.0"
    pod_restarts: int = 0
    applied_patches: list[dict[str, Any]] = field(default_factory=list)
    healthy: bool = True
    health_url: str = ""
    latency_seconds: float = 0.0
    fail_health_check: bool = False


class SimulatedKubernetesCluster:
    """Simulated Kubernetes control-plane & health probe environment."""

    def __init__(self) -> None:
        self.deployments: dict[str, SimulatedDeploymentState] = {
            "sentinel/api-gateway": SimulatedDeploymentState(
                name="api-gateway",
                image="sentinel/api-gateway:v0.1.0",
                health_url="http://api-gateway:8001/health",
            ),
            "sentinel/order-service": SimulatedDeploymentState(
                name="order-service",
                image="sentinel/order-service:v0.1.0",
                health_url="http://order-service:8002/health",
            ),
            "sentinel/inventory-service": SimulatedDeploymentState(
                name="inventory-service",
                image="sentinel/inventory-service:v0.1.0",
                health_url="http://inventory-service:8003/health",
            ),
        }
        self.workflow_runs: list[dict[str, Any]] = []
        self.reverted_changes: list[dict[str, Any]] = []

    def _get_or_init(self, namespace: str, deployment: str) -> SimulatedDeploymentState:
        key = f"{namespace}/{deployment}"
        if key not in self.deployments:
            self.deployments[key] = SimulatedDeploymentState(name=deployment, namespace=namespace)
        return self.deployments[key]

    def snapshot(self) -> dict[str, Any]:
        return {
            "mode": "simulated_kubernetes",
            "deployments": {
                key: {
                    "name": dep.name,
                    "namespace": dep.namespace,
                    "replicas": dep.replicas,
                    "revision": dep.revision,
                    "image": dep.image,
                    "pod_restarts": dep.pod_restarts,
                    "applied_patches_count": len(dep.applied_patches),
                    "healthy": dep.healthy and not dep.fail_health_check,
                }
                for key, dep in sorted(self.deployments.items())
            },
            "workflow_runs": list(self.workflow_runs),
            "reverted_changes": list(self.reverted_changes),
        }

    async def execute_action(
        self,
        *,
        action_type: str,
        target_service: str,
        parameters: dict[str, Any],
        dry_run: bool,
    ) -> str:
        ns = str(parameters.get("namespace", "sentinel"))
        dep_name = str(parameters.get("deployment") or target_service)
        dep = self._get_or_init(ns, dep_name)
        if dep.latency_seconds > 0:
            await asyncio.sleep(dep.latency_seconds)

        if dry_run:
            return (
                f"[DRY-RUN] Validated '{action_type}' on {ns}/{dep_name} "
                f"with parameters={parameters}; no live mutation applied."
            )

        if action_type == "k8s_pod_restart":
            dep.pod_restarts += 1
            return f"Restarted pods for {ns}/{dep_name} (pod_restarts={dep.pod_restarts})."

        if action_type == "k8s_deployment_rollback":
            rev = int(parameters.get("revision") or max(1, dep.revision - 1))
            dep.revision = rev
            return f"Rolled back deployment {ns}/{dep_name} to revision {dep.revision}."

        if action_type == "k8s_scale_replicas":
            replicas = int(parameters.get("replicas", 2))
            dep.replicas = replicas
            return f"Scaled {ns}/{dep_name} to {dep.replicas} replicas."

        if action_type == "k8s_apply_patch":
            dep.applied_patches.append(dict(parameters))
            dep.revision += 1
            return (
                f"Applied Kubernetes manifest patch {parameters.get('manifest_path')} "
                f"to {ns}/{dep_name} (revision={dep.revision})."
            )

        if action_type == "revert_app_change":
            entry = {
                "service": target_service,
                "commit_sha": str(parameters.get("commit_sha", "HEAD~1")),
            }
            self.reverted_changes.append(entry)
            dep.revision = max(1, dep.revision - 1)
            return (
                f"Reverted application change {entry['commit_sha']} on {target_service} "
                f"(revision={dep.revision})."
            )

        if action_type == "trigger_github_workflow":
            run = {
                "repo": str(parameters.get("repo")),
                "workflow_id": str(parameters.get("workflow_id")),
                "ref": str(parameters.get("ref", "main")),
            }
            self.workflow_runs.append(run)
            return f"Dispatched workflow {run['workflow_id']} on {run['repo']}@{run['ref']}."

        raise ValueError(f"Unsupported action_type: {action_type}")

    async def verify_health(
        self,
        *,
        action_type: str,
        target_service: str,
        parameters: dict[str, Any],
        http_client: httpx.AsyncClient | None = None,
    ) -> tuple[bool, str]:
        ns = str(parameters.get("namespace", "sentinel"))
        dep_name = str(parameters.get("deployment") or target_service)
        dep = self._get_or_init(ns, dep_name)
        if dep.fail_health_check or not dep.healthy:
            return (
                False,
                f"Post-action readiness check FAILED on {ns}/{dep_name} "
                f"(healthy={dep.healthy}, fail_flag={dep.fail_health_check}).",
            )
        probe_url = str(parameters.get("health_check_url") or "")
        if probe_url and http_client is not None:
            try:
                resp = await http_client.get(probe_url, timeout=3.0)
                if resp.status_code != 200:
                    return False, f"Health probe {probe_url} returned HTTP {resp.status_code}."
                return True, f"Live health probe {probe_url} returned 200 OK."
            except httpx.HTTPError as exc:
                return False, f"Health probe {probe_url} failed: {exc}"
        return (
            True,
            f"Simulated readiness passed for {ns}/{dep_name} ({action_type}, "
            f"replicas={dep.replicas}, revision={dep.revision}).",
        )


class KubernetesAdapter:
    """Adapter switching between SimulatedKubernetesCluster and real Kubernetes API."""

    def __init__(
        self,
        *,
        api_url: str = "",
        bearer_token: str = "",
        simulator: SimulatedKubernetesCluster | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_url = api_url.rstrip("/")
        self._token = bearer_token.strip()
        self.simulator = simulator or SimulatedKubernetesCluster()
        self._client = http_client

    @property
    def is_live_cluster(self) -> bool:
        return bool(self._api_url and self._token)

    async def execute_action(
        self,
        *,
        action_type: str,
        target_service: str,
        parameters: dict[str, Any],
        dry_run: bool,
    ) -> str:
        if not self.is_live_cluster or action_type in (
            "revert_app_change",
            "trigger_github_workflow",
        ):
            return await self.simulator.execute_action(
                action_type=action_type,
                target_service=target_service,
                parameters=parameters,
                dry_run=dry_run,
            )

        ns = str(parameters.get("namespace", "sentinel"))
        dep_name = str(parameters.get("deployment") or target_service)
        headers = {"Authorization": f"Bearer {self._token}"}
        params = {"dryRun": "All"} if dry_run else {}
        url = f"{self._api_url}/apis/apps/v1/namespaces/{ns}/deployments/{dep_name}"
        if action_type == "k8s_scale_replicas":
            url += "/scale"
            body: dict[str, Any] = {"spec": {"replicas": int(parameters.get("replicas", 2))}}
        else:
            body = {"metadata": {"annotations": {"sentinel.remediation/action": action_type}}}

        if self._client is not None:
            resp = await self._client.patch(url, headers=headers, params=params, json=body)
            resp.raise_for_status()
        else:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.patch(url, headers=headers, params=params, json=body)
                resp.raise_for_status()
        return f"Kubernetes API {action_type} succeeded on {ns}/{dep_name} (dry_run={dry_run})."

    async def verify_health(
        self,
        *,
        action_type: str,
        target_service: str,
        parameters: dict[str, Any],
    ) -> tuple[bool, str]:
        if not self.is_live_cluster:
            return await self.simulator.verify_health(
                action_type=action_type,
                target_service=target_service,
                parameters=parameters,
                http_client=self._client,
            )
        ns = str(parameters.get("namespace", "sentinel"))
        dep_name = str(parameters.get("deployment") or target_service)
        headers = {"Authorization": f"Bearer {self._token}"}
        url = f"{self._api_url}/apis/apps/v1/namespaces/{ns}/deployments/{dep_name}/status"
        try:
            if self._client is not None:
                resp = await self._client.get(url, headers=headers, timeout=5.0)
            else:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    resp = await client.get(url, headers=headers)
            resp.raise_for_status()
            status = resp.json().get("status", {})
            ready = int(status.get("readyReplicas", 0))
            desired = int(status.get("replicas", 1))
            ok = ready >= desired and desired > 0
            return ok, f"Live K8s deployment {ns}/{dep_name}: readyReplicas={ready}/{desired}"
        except httpx.HTTPError as exc:
            return False, f"Live K8s verification failed: {exc}"
