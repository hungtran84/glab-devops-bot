"""In-pod self-test verifying Grafana MCP, Kubernetes, Cloud SQL, LLM, and RAG."""

from __future__ import annotations

from .config import Settings
from .llm import LLMClient
from .tools import ToolRegistry


def run_selftest(settings: Settings) -> int:
    registry = ToolRegistry(settings)
    llm = LLMClient(settings)
    failed = 0

    def check(name: str, fn: object) -> None:
        nonlocal failed
        try:
            detail = fn()  # type: ignore[operator]
            print(f"[OK]   {name}: {detail}")
        except Exception as exc:
            failed += 1
            print(f"[FAIL] {name}: {exc}")

    def _grafana() -> str:
        tools = registry.grafana.list_tools()
        return f"connected, {len(tools)} MCP tools available"

    check("grafana", _grafana)

    def _k8s() -> str:
        pods = registry.k8s.list_pods()
        apps = registry.k8s.list_argocd_apps()
        labs = registry.k8s.list_labsessions()
        return f"{len(pods)} platform pods, {len(apps)} Argo CD apps, {len(labs)} LabSessions"

    check("k8s", _k8s)

    def _sql() -> str:
        if not registry.sql.is_configured:
            raise RuntimeError("not configured (CLOUDSQL_INSTANCE/CLOUDSQL_DB_USER missing)")
        summary = registry.sql.get_platform_summary()
        return f"users={summary['total_users']}, coins={summary['total_coin_balance']}"

    check("sql", _sql)

    if not llm.is_configured:
        print("[SKIP] llm: no API token configured in Secret devops-bot-llm")
    else:

        def _llm() -> str:
            msg = llm.chat(
                [{"role": "user", "content": "Reply with exactly OK"}],
                temperature=0.0,
            )
            return (
                f"provider={llm.endpoints[0].name} model={llm.endpoints[0].model} "
                f"reply={str(msg.get('content', ''))[:40]!r}"
            )

        check("llm", _llm)

    if not registry.rag.is_configured:
        print("[SKIP] rag: no CLOUDFLARE_API_TOKEN configured in Secret devops-bot-llm")
    else:

        def _rag() -> str:
            matches = registry.rag.retrieve("KubeLab architecture", top_k=2)
            return f"queried Vectorize index {settings.vectorize_index}, {len(matches)} matches"

        check("rag", _rag)

    registry.sql.close()
    return 1 if failed else 0
