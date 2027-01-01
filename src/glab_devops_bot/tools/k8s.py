"""Kubernetes and Argo CD read-only tools (+ gated write actions)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException

from ..redaction import redact_emails_in_text

logger = logging.getLogger(__name__)


class KubernetesTools:
    """Read-only Kubernetes & Argo CD inspection plus optional gated write actions."""

    def __init__(
        self,
        platform_namespace: str = "glab-platform",
        argocd_namespace: str = "argocd",
        write_actions_enabled: bool = False,
        core_v1: Any | None = None,
        apps_v1: Any | None = None,
        custom_api: Any | None = None,
    ) -> None:
        self.platform_namespace = platform_namespace
        self.argocd_namespace = argocd_namespace
        self.write_actions_enabled = write_actions_enabled
        self._core = core_v1
        self._apps = apps_v1
        self._custom = custom_api

    def _init_clients(self) -> None:
        if self._core is not None:
            return
        try:
            config.load_incluster_config()
        except config.ConfigException:
            config.load_kube_config()
        self._core = client.CoreV1Api()
        self._apps = client.AppsV1Api()
        self._custom = client.CustomObjectsApi()

    @property
    def core(self) -> Any:
        self._init_clients()
        return self._core

    @property
    def apps(self) -> Any:
        self._init_clients()
        return self._apps

    @property
    def custom(self) -> Any:
        self._init_clients()
        return self._custom

    def list_pods(self, namespace: str | None = None, only_unhealthy: bool = False) -> list[dict[str, Any]]:
        ns = namespace or self.platform_namespace
        pods = self.core.list_pod_for_all_namespaces().items if ns == "all" else self.core.list_namespaced_pod(ns).items
        results: list[dict[str, Any]] = []
        for p in pods:
            phase = p.status.phase or "Unknown"
            statuses = p.status.container_statuses or []
            restarts = sum(cs.restart_count or 0 for cs in statuses)
            ready = all(cs.ready for cs in statuses) if statuses else False
            if only_unhealthy and phase == "Running" and ready and restarts == 0:
                continue
            results.append(
                {
                    "namespace": p.metadata.namespace,
                    "name": p.metadata.name,
                    "phase": phase,
                    "ready": ready,
                    "restarts": restarts,
                    "node": p.spec.node_name or "",
                }
            )
        return results[:50]

    def list_events(self, namespace: str | None = None, warnings_only: bool = True) -> list[dict[str, Any]]:
        ns = namespace or self.platform_namespace
        events = (
            self.core.list_event_for_all_namespaces().items
            if ns == "all"
            else self.core.list_namespaced_event(ns).items
        )
        out: list[dict[str, Any]] = []
        for ev in events:
            if warnings_only and ev.type != "Warning":
                continue
            out.append(
                {
                    "namespace": ev.metadata.namespace,
                    "type": ev.type,
                    "reason": ev.reason,
                    "object": f"{ev.involved_object.kind}/{ev.involved_object.name}",
                    "count": ev.count or 1,
                    "message": redact_emails_in_text(str(ev.message or ""))[:300],
                }
            )
        return out[-30:]

    def list_nodes(self) -> list[dict[str, Any]]:
        nodes = self.core.list_node().items
        out: list[dict[str, Any]] = []
        for n in nodes:
            conds = {c.type: c.status for c in (n.status.conditions or [])}
            labels = n.metadata.labels or {}
            out.append(
                {
                    "name": n.metadata.name,
                    "ready": conds.get("Ready", "Unknown"),
                    "compute_class": labels.get("cloud.google.com/compute-class", ""),
                    "spot": labels.get("cloud.google.com/gke-spot", "false"),
                    "arch": labels.get("kubernetes.io/arch", ""),
                }
            )
        return out

    def list_deployments(self, namespace: str | None = None) -> list[dict[str, Any]]:
        ns = namespace or self.platform_namespace
        deps = self.apps.list_namespaced_deployment(ns).items
        return [
            {
                "namespace": d.metadata.namespace,
                "name": d.metadata.name,
                "desired": d.spec.replicas or 0,
                "ready": d.status.ready_replicas or 0,
                "available": d.status.available_replicas or 0,
            }
            for d in deps
        ]

    def list_labsessions(self, namespace: str | None = None) -> list[dict[str, Any]]:
        ns = namespace or self.platform_namespace
        try:
            resp = self.custom.list_namespaced_custom_object(
                group="lab.glab.io",
                version="v1alpha1",
                namespace=ns,
                plural="labsessions",
            )
        except ApiException as exc:
            if exc.status == 404:
                return []
            raise
        items = resp.get("items") or []
        out: list[dict[str, Any]] = []
        for item in items:
            meta = item.get("metadata") or {}
            spec = item.get("spec") or {}
            status = item.get("status") or {}
            out.append(
                {
                    "name": meta.get("name", ""),
                    "namespace": meta.get("namespace", ns),
                    "user": redact_emails_in_text(str(spec.get("user", ""))),
                    "scenario": spec.get("scenario", ""),
                    "phase": status.get("phase", "Pending"),
                    "lab_namespace": status.get("namespace", ""),
                    "expires_at": status.get("expiresAt", ""),
                    "message": str(status.get("message", ""))[:200],
                }
            )
        return out[:50]

    def list_argocd_apps(self) -> list[dict[str, Any]]:
        try:
            resp = self.custom.list_namespaced_custom_object(
                group="argoproj.io",
                version="v1alpha1",
                namespace=self.argocd_namespace,
                plural="applications",
            )
        except ApiException as exc:
            if exc.status == 404:
                return []
            raise
        items = resp.get("items") or []
        out: list[dict[str, Any]] = []
        for item in items:
            meta = item.get("metadata") or {}
            status = item.get("status") or {}
            sync = status.get("sync") or {}
            health = status.get("health") or {}
            out.append(
                {
                    "name": meta.get("name", ""),
                    "sync": sync.get("status", "Unknown"),
                    "health": health.get("status", "Unknown"),
                    "revision": str(sync.get("revision", ""))[:12],
                }
            )
        return out

    def restart_deployment(self, name: str, namespace: str | None = None) -> dict[str, Any]:
        if not self.write_actions_enabled:
            raise PermissionError("Write actions are disabled (WRITE_ACTIONS_ENABLED=false)")
        ns = namespace or self.platform_namespace
        ts = datetime.now(UTC).isoformat()
        body = {"spec": {"template": {"metadata": {"annotations": {"kubectl.kubernetes.io/restartedAt": ts}}}}}
        self.apps.patch_namespaced_deployment(name=name, namespace=ns, body=body)
        logger.info(
            "Restarted deployment %s/%s",
            ns,
            name,
            extra={"event": "write_action", "action": "restart_deployment", "status": "ok"},
        )
        return {"action": "restart_deployment", "namespace": ns, "name": name, "restarted_at": ts}

    def delete_labsession(self, name: str, namespace: str | None = None) -> dict[str, Any]:
        if not self.write_actions_enabled:
            raise PermissionError("Write actions are disabled (WRITE_ACTIONS_ENABLED=false)")
        ns = namespace or self.platform_namespace
        self.custom.delete_namespaced_custom_object(
            group="lab.glab.io",
            version="v1alpha1",
            namespace=ns,
            plural="labsessions",
            name=name,
        )
        logger.info(
            "Deleted LabSession %s/%s",
            ns,
            name,
            extra={"event": "write_action", "action": "delete_labsession", "status": "ok"},
        )
        return {"action": "delete_labsession", "namespace": ns, "name": name, "status": "deleted"}
