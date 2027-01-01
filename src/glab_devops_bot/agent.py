"""Tool-calling DevOps agent loop."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

from opentelemetry import trace

from .llm import LLMClient, LLMNotConfiguredError
from .redaction import redact_emails_in_text
from .tools import PendingWriteAction, ToolRegistry

logger = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)

SYSTEM_PROMPT = """Bạn là trợ lý DevOps cho nền tảng KubeLab (chạy trên GKE Autopilot glab-dev).
Trả lời bằng tiếng Việt ngắn gọn, rõ ràng, ấm áp, không dùng gạch ngang dài.
Luôn dùng tool để kiểm tra dữ liệu thực tế trước khi kết luận, và dùng rag_retrieve để tra cứu runbook/tài liệu khi được hỏi cách debug hoặc vận hành. Không bao giờ bịa số liệu hoặc tiết lộ địa chỉ email thật của người dùng.
Khi được hỏi có bao nhiêu lab đang chạy hoặc lab nào đang chạy, hãy gọi count_active_labs. Nếu Prometheus trả lỗi hoặc data rỗng, hãy đối chiếu bằng tool Kubernetes (k8s_list_labsessions, k8s_list_pods) và trả lời rõ ràng thay vì báo lỗi chung chung.
Các metric Prometheus sẵn có: kubelab_lab_start_total, kubelab_lab_ready_seconds, kubelab_lab_interrupted_total, kubelab_coins_debited_total, kubelab_coins_refunded_total, kubelab_active_labs, kubelab_operator_*.
"""


@dataclass
class AgentReply:
    text: str
    pending_writes: list[PendingWriteAction] = field(default_factory=list)


class DevOpsAgent:
    """Runs an iterative tool-calling conversation with the configured LLM."""

    def __init__(self, llm: LLMClient, registry: ToolRegistry, max_steps: int = 6) -> None:
        self.llm = llm
        self.registry = registry
        self.max_steps = max_steps

    def run(self, prompt: str) -> AgentReply:
        with tracer.start_as_current_span("agent.run"):
            if not self.llm.is_configured:
                return AgentReply(
                    text=(
                        "Bot đã kết nối Slack nhưng chưa có API token cho LLM. "
                        "Anh vui lòng cập nhật Secret devops-bot-llm (key CLOUDFLARE_API_TOKEN, "
                        "GEMINI_API_KEY hoặc GROQ_API_KEY). "
                        "Hiện tại anh vẫn dùng được lệnh /kubelab status để xem trạng thái cluster."
                    )
                )

            messages: list[dict[str, Any]] = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ]
            tools = self.registry.openai_tools()
            pending_writes: list[PendingWriteAction] = []

            for _ in range(self.max_steps):
                try:
                    msg = self.llm.chat(messages=messages, tools=tools)
                except LLMNotConfiguredError as exc:
                    return AgentReply(text=str(exc))
                except Exception as exc:
                    logger.exception("Agent LLM call failed")
                    return AgentReply(text=f"Không gọi được LLM lúc này: {exc}")

                tool_calls = msg.get("tool_calls") or []
                if not tool_calls:
                    content = str(msg.get("content") or "Mình chưa có dữ liệu để trả lời.").strip()
                    return AgentReply(
                        text=redact_emails_in_text(content),
                        pending_writes=pending_writes,
                    )

                messages.append(
                    {
                        "role": "assistant",
                        "content": str(msg.get("content") or ""),
                        "tool_calls": tool_calls,
                    }
                )
                for tc in tool_calls:
                    fn = tc.get("function") or {}
                    name = str(fn.get("name") or "")
                    raw_args = fn.get("arguments") or "{}"
                    try:
                        parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                    except json.JSONDecodeError:
                        parsed_args = {}
                    output = self.registry.execute(name, parsed_args, pending_writes=pending_writes)
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.get("id", name),
                            "name": name,
                            "content": output,
                        }
                    )

            return AgentReply(
                text="Mình đã chạy quá số bước tra cứu tối đa. Anh thử hỏi cụ thể hơn nhé.",
                pending_writes=pending_writes,
            )

    def quick_status(self) -> str:
        """Fast cluster status summary without calling an LLM."""
        lines = ["*KubeLab Status (glab-dev)*"]
        try:
            deps = self.registry.k8s.list_deployments()
            dep_str = ", ".join(f"{d['name']} {d['ready']}/{d['desired']}" for d in deps)
            lines.append(f"• *Platform Deployments:* {dep_str or 'none'}")
        except Exception as exc:
            lines.append(f"• *Platform Deployments:* lỗi ({exc})")

        try:
            apps = self.registry.k8s.list_argocd_apps()
            unhealthy = [a for a in apps if a["sync"] != "Synced" or a["health"] != "Healthy"]
            if unhealthy:
                bad = ", ".join(f"{a['name']} ({a['sync']}/{a['health']})" for a in unhealthy)
                lines.append(f"• *Argo CD:* {len(apps)} apps, cần chú ý: {bad}")
            else:
                lines.append(f"• *Argo CD:* {len(apps)}/{len(apps)} apps Synced & Healthy")
        except Exception as exc:
            lines.append(f"• *Argo CD:* lỗi ({exc})")

        try:
            labs = self.registry.k8s.list_labsessions()
            lines.append(f"• *Active LabSessions:* {len(labs)}")
        except Exception as exc:
            lines.append(f"• *Active LabSessions:* lỗi ({exc})")

        if self.registry.sql.is_configured:
            try:
                summary = self.registry.sql.get_platform_summary()
                lines.append(
                    f"• *Cloud SQL:* {summary['total_users']} users, "
                    f"{summary['total_coin_balance']} coins, "
                    f"lab_runs={summary['lab_runs_by_status']}"
                )
            except Exception as exc:
                lines.append(f"• *Cloud SQL:* lỗi ({exc})")

        return "\n".join(lines)
