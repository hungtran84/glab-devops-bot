"""Unit tests for K8s, SQL, Grafana, RAG, and LLM tools."""

from types import SimpleNamespace

import pytest

from glab_devops_bot.config import Settings
from glab_devops_bot.llm import LLMClient, LLMNotConfiguredError
from glab_devops_bot.tools.k8s import KubernetesTools
from glab_devops_bot.tools.rag import VectorizeRAG, chunk_text
from glab_devops_bot.tools.sql import CloudSQLTools


class FakeCursor:
    def __init__(self, responses: list[object]) -> None:
        self._responses = list(responses)
        self._current: object = None

    def execute(self, _sql: str, _params: object = None) -> None:
        self._current = self._responses.pop(0)

    def fetchone(self) -> object:
        return self._current

    def fetchall(self) -> object:
        return self._current


class FakeConn:
    def __init__(self, responses: list[object]) -> None:
        self.responses = responses
        self.closed = False

    def cursor(self) -> FakeCursor:
        return FakeCursor(self.responses)

    def close(self) -> None:
        self.closed = True


def test_sql_summary_and_redaction() -> None:
    sql = CloudSQLTools(
        instance_connection_name="p:r:i",
        db_user="u",
        conn_factory=lambda: FakeConn([(3, 150), [("Ready", 2), ("Failed", 1)], (4, -15)]),
    )
    summary = sql.get_platform_summary()
    assert summary["total_users"] == 3
    assert summary["total_coin_balance"] == 150
    assert summary["lab_runs_by_status"]["Failed"] == 1

    sql_users = CloudSQLTools(
        instance_connection_name="p:r:i",
        db_user="u",
        conn_factory=lambda: FakeConn([[("secret.user@example.com", "user", "active", 50, "2027-01-01")]]),
    )
    balances = sql_users.get_user_balances()
    assert len(balances) == 1
    assert "secret.user" not in balances[0]["user"]
    assert balances[0]["balance"] == 50


def test_k8s_write_actions_blocked_by_default() -> None:
    core = SimpleNamespace(
        list_namespaced_pod=lambda _ns: SimpleNamespace(
            items=[
                SimpleNamespace(
                    metadata=SimpleNamespace(namespace="glab-platform", name="glab-api-1"),
                    status=SimpleNamespace(
                        phase="Running",
                        container_statuses=[SimpleNamespace(ready=True, restart_count=0)],
                    ),
                    spec=SimpleNamespace(node_name="node-1"),
                )
            ]
        )
    )
    k8s = KubernetesTools(
        write_actions_enabled=False, core_v1=core, apps_v1=SimpleNamespace(), custom_api=SimpleNamespace()
    )
    pods = k8s.list_pods()
    assert pods[0]["name"] == "glab-api-1"
    with pytest.raises(PermissionError):
        k8s.restart_deployment("glab-api")
    with pytest.raises(PermissionError):
        k8s.delete_labsession("ls-1")


def test_rag_chunking_and_unconfigured() -> None:
    chunks = chunk_text("a" * 2500, max_chars=1000, overlap=100)
    assert len(chunks) == 3
    rag = VectorizeRAG(account_id="acc", api_token="")
    assert rag.is_configured is False
    res = rag.retrieve("test")
    assert "error" in res[0]


def test_llm_unconfigured_raises() -> None:
    settings = Settings.from_env()
    llm = LLMClient(settings)
    if not llm.is_configured:
        with pytest.raises(LLMNotConfiguredError):
            llm.chat([{"role": "user", "content": "hi"}])


def test_agent_sanitizes_null_content_on_tool_turn() -> None:
    from glab_devops_bot.agent import DevOpsAgent

    seen_messages: list[list[dict]] = []

    class FakeLLM:
        is_configured = True

        def chat(self, messages, tools=None, temperature=0.2):
            seen_messages.append(list(messages))
            if len(seen_messages) == 1:
                return {
                    "role": "assistant",
                    "content": None,
                    "refusal": None,
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "k8s_list_pods", "arguments": "{}"},
                        }
                    ],
                }
            return {"role": "assistant", "content": "Không có pod nào lỗi."}

    class FakeRegistry:
        def openai_tools(self):
            return []

        def execute(self, name, args, pending_writes=None):
            return "[]"

    agent = DevOpsAgent(llm=FakeLLM(), registry=FakeRegistry())
    reply = agent.run("Có pod nào lỗi không?")
    assert "Không có pod nào lỗi" in reply.text
    assert seen_messages[1][2]["content"] == ""
    assert "refusal" not in seen_messages[1][2]


def test_grafana_extract_datasources_dict_and_list() -> None:
    from glab_devops_bot.tools.grafana import GrafanaMCPClient

    g = GrafanaMCPClient("http://mcp-grafana:8000/mcp")
    responses = {
        "list_datasources": '{"datasources":[{"id":2,"uid":"loki","type":"loki","isDefault":false},{"id":1,"uid":"prometheus","type":"prometheus","isDefault":true}],"total":2}',
        "query_prometheus": '{"data":[]}',
    }
    g.call_tool = lambda name, args=None: responses[name]  # type: ignore[method-assign]
    assert g._find_datasource_uid("prometheus") == "prometheus"
    assert g._find_datasource_uid("loki") == "loki"
    out = g.query_prometheus("kubelab_active_labs")
    assert "No time series matched" in out


def test_count_active_labs_crosscheck_and_fallback() -> None:
    from glab_devops_bot.tools import ToolRegistry

    class FakeK8s:
        def list_labsessions(self):
            return [{"name": "lab-1", "phase": "Ready", "scenario": "cka-1"}]

    class FailingGrafana:
        def query_prometheus(self, expr):
            raise RuntimeError("prometheus down")

    reg = ToolRegistry(Settings.from_env(), grafana=FailingGrafana(), k8s=FakeK8s())  # type: ignore[arg-type]
    res = reg.count_active_labs()
    assert res["active_labs_k8s"] == 1
    assert res["by_phase"] == {"Ready": 1}
    assert res["prometheus_kubelab_active_labs"] is None
    assert "prometheus down" in str(res["prometheus_error"])
