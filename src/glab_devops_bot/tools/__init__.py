"""Tool registry and OpenAI function-calling schemas for glab-devops-bot."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

from opentelemetry import trace

from ..config import Settings
from .grafana import GrafanaMCPClient
from .k8s import KubernetesTools
from .rag import VectorizeRAG
from .sql import CloudSQLTools

logger = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)


@dataclass
class PendingWriteAction:
    action: str
    namespace: str
    name: str
    summary: str


class ToolRegistry:
    """Dispatches LLM tool calls to Grafana MCP, Kubernetes, Cloud SQL, and Vectorize RAG."""

    def __init__(
        self,
        settings: Settings,
        grafana: GrafanaMCPClient | None = None,
        k8s: KubernetesTools | None = None,
        sql: CloudSQLTools | None = None,
        rag: VectorizeRAG | None = None,
    ) -> None:
        self.settings = settings
        self.grafana = grafana or GrafanaMCPClient(settings.mcp_grafana_url)
        self.k8s = k8s or KubernetesTools(
            platform_namespace=settings.platform_namespace,
            argocd_namespace=settings.argocd_namespace,
            write_actions_enabled=settings.write_actions_enabled,
        )
        self.sql = sql or CloudSQLTools(
            instance_connection_name=settings.cloudsql_instance,
            db_user=settings.cloudsql_db_user,
            db_name=settings.cloudsql_db_name,
            private_ip=settings.cloudsql_private_ip,
        )
        self.rag = rag or VectorizeRAG(
            account_id=settings.cloudflare_account_id,
            api_token=settings.cloudflare_api_token,
            index_name=settings.vectorize_index,
            embedding_model=settings.embedding_model,
        )

    def openai_tools(self) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = [
            {
                "type": "function",
                "function": {
                    "name": "count_active_labs",
                    "description": "Count active KubeLab labs by cross-checking Kubernetes LabSession CRs (by phase) and Prometheus kubelab_active_labs metric. Always prefer this for questions about how many or which labs are running.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "k8s_list_pods",
                    "description": "List pods in a Kubernetes namespace (default glab-platform, or 'all').",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "namespace": {"type": "string"},
                            "only_unhealthy": {"type": "boolean"},
                        },
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "k8s_list_events",
                    "description": "List recent Kubernetes warning events in a namespace (default glab-platform, or 'all').",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "namespace": {"type": "string"},
                            "warnings_only": {"type": "boolean"},
                        },
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "k8s_list_nodes",
                    "description": "List cluster nodes with Ready status, ComputeClass, Spot flag, and arch.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "k8s_list_deployments",
                    "description": "List Deployments and replica readiness in a namespace.",
                    "parameters": {
                        "type": "object",
                        "properties": {"namespace": {"type": "string"}},
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "k8s_list_labsessions",
                    "description": "List KubeLab LabSession CRs with scenario, phase, and expiry.",
                    "parameters": {
                        "type": "object",
                        "properties": {"namespace": {"type": "string"}},
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "argocd_list_apps",
                    "description": "List Argo CD Applications with sync status, health status, and revision.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "grafana_query_prometheus",
                    "description": "Run an instant PromQL query via mcp-grafana (e.g. kubelab_active_labs, kubelab_lab_start_total, kubelab_coins_debited_total).",
                    "parameters": {
                        "type": "object",
                        "properties": {"expr": {"type": "string"}},
                        "required": ["expr"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "grafana_query_loki",
                    "description": "Query logs from Loki via mcp-grafana using LogQL.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "logql": {"type": "string"},
                            "limit": {"type": "integer"},
                        },
                        "required": ["logql"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "grafana_list_dashboards",
                    "description": "Search Grafana dashboards.",
                    "parameters": {
                        "type": "object",
                        "properties": {"query": {"type": "string"}},
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "sql_platform_summary",
                    "description": "Get read-only Cloud SQL summary: user count, total coins, lab_runs by status, 24h credit ledger activity.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "sql_recent_failed_labs",
                    "description": "List recent failed or ended lab runs from Cloud SQL (emails redacted).",
                    "parameters": {
                        "type": "object",
                        "properties": {"limit": {"type": "integer"}},
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "sql_user_balances",
                    "description": "List recent user credit balances from Cloud SQL (emails redacted).",
                    "parameters": {
                        "type": "object",
                        "properties": {"limit": {"type": "integer"}},
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "sql_top_scenarios",
                    "description": "List top KubeLab scenarios by run count, pass count, and coin spend.",
                    "parameters": {
                        "type": "object",
                        "properties": {"limit": {"type": "integer"}},
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "rag_retrieve",
                    "description": "Search KubeLab runbooks, design docs, READMEs, and scenario YAMLs in Cloudflare Vectorize.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string"},
                            "top_k": {"type": "integer"},
                        },
                        "required": ["query"],
                    },
                },
            },
        ]

        if self.settings.write_actions_enabled:
            tools.extend(
                [
                    {
                        "type": "function",
                        "function": {
                            "name": "propose_restart_deployment",
                            "description": "Propose restarting a Deployment. Requires interactive Slack approval before execution.",
                            "parameters": {
                                "type": "object",
                                "properties": {
                                    "name": {"type": "string"},
                                    "namespace": {"type": "string"},
                                },
                                "required": ["name"],
                            },
                        },
                    },
                    {
                        "type": "function",
                        "function": {
                            "name": "propose_delete_labsession",
                            "description": "Propose deleting a stuck LabSession CR. Requires interactive Slack approval before execution.",
                            "parameters": {
                                "type": "object",
                                "properties": {
                                    "name": {"type": "string"},
                                    "namespace": {"type": "string"},
                                },
                                "required": ["name"],
                            },
                        },
                    },
                ]
            )
        return tools

    def count_active_labs(self) -> dict[str, Any]:
        labs = self.k8s.list_labsessions()
        by_phase: dict[str, int] = {}
        for lab in labs:
            phase = str(lab.get("phase") or "Unknown")
            by_phase[phase] = by_phase.get(phase, 0) + 1
        prom_value: float | None = None
        prom_error: str | None = None
        try:
            raw = self.grafana.query_prometheus("kubelab_active_labs")
            parsed = json.loads(raw)
            series = parsed.get("data") if isinstance(parsed, dict) else []
            if isinstance(series, list) and series:
                val = series[0].get("value")
                if isinstance(val, list) and len(val) >= 2:
                    prom_value = float(val[1])
            else:
                prom_value = 0.0
        except Exception as exc:
            prom_error = str(exc)
        return {
            "active_labs_k8s": len(labs),
            "by_phase": by_phase,
            "labs": labs,
            "prometheus_kubelab_active_labs": prom_value,
            "prometheus_error": prom_error,
        }

    def execute(
        self,
        name: str,
        arguments: dict[str, Any],
        pending_writes: list[PendingWriteAction] | None = None,
    ) -> str:
        with tracer.start_as_current_span(f"tool.{name}"):
            try:
                logger.info("Executing tool %s", name, extra={"event": "tool_call", "tool": name})
                result = self._dispatch(name, arguments, pending_writes)
                if isinstance(result, str):
                    return result
                return json.dumps(result, ensure_ascii=False, default=str)
            except Exception as exc:
                logger.warning(
                    "Tool %s failed: %s",
                    name,
                    exc,
                    extra={"event": "tool_error", "tool": name, "status": "error"},
                )
                return json.dumps({"error": str(exc)}, ensure_ascii=False)

    def _dispatch(
        self,
        name: str,
        args: dict[str, Any],
        pending_writes: list[PendingWriteAction] | None,
    ) -> Any:
        if name == "count_active_labs":
            return self.count_active_labs()
        if name == "k8s_list_pods":
            return self.k8s.list_pods(args.get("namespace"), bool(args.get("only_unhealthy", False)))
        if name == "k8s_list_events":
            return self.k8s.list_events(args.get("namespace"), bool(args.get("warnings_only", True)))
        if name == "k8s_list_nodes":
            return self.k8s.list_nodes()
        if name == "k8s_list_deployments":
            return self.k8s.list_deployments(args.get("namespace"))
        if name == "k8s_list_labsessions":
            return self.k8s.list_labsessions(args.get("namespace"))
        if name == "argocd_list_apps":
            return self.k8s.list_argocd_apps()
        if name == "grafana_query_prometheus":
            return self.grafana.query_prometheus(str(args["expr"]))
        if name == "grafana_query_loki":
            return self.grafana.query_loki(str(args["logql"]), int(args.get("limit", 30)))
        if name == "grafana_list_dashboards":
            return self.grafana.list_dashboards(str(args.get("query", "")))
        if name == "sql_platform_summary":
            return self.sql.get_platform_summary()
        if name == "sql_recent_failed_labs":
            return self.sql.get_recent_failed_labs(int(args.get("limit", 10)))
        if name == "sql_user_balances":
            return self.sql.get_user_balances(int(args.get("limit", 10)))
        if name == "sql_top_scenarios":
            return self.sql.get_top_scenarios(int(args.get("limit", 10)))
        if name == "rag_retrieve":
            return self.rag.retrieve(str(args["query"]), int(args.get("top_k", 5)))
        if name == "propose_restart_deployment":
            if not self.settings.write_actions_enabled:
                return {"error": "Write actions are disabled"}
            ns = str(args.get("namespace") or self.settings.platform_namespace)
            dep = str(args["name"])
            if pending_writes is not None:
                pending_writes.append(
                    PendingWriteAction(
                        action="restart_deployment",
                        namespace=ns,
                        name=dep,
                        summary=f"Restart Deployment {ns}/{dep}",
                    )
                )
            return {"status": "pending_approval", "summary": f"Restart Deployment {ns}/{dep}"}
        if name == "propose_delete_labsession":
            if not self.settings.write_actions_enabled:
                return {"error": "Write actions are disabled"}
            ns = str(args.get("namespace") or self.settings.platform_namespace)
            ls_name = str(args["name"])
            if pending_writes is not None:
                pending_writes.append(
                    PendingWriteAction(
                        action="delete_labsession",
                        namespace=ns,
                        name=ls_name,
                        summary=f"Delete LabSession {ns}/{ls_name}",
                    )
                )
            return {"status": "pending_approval", "summary": f"Delete LabSession {ns}/{ls_name}"}
        raise ValueError(f"Unknown tool: {name}")
