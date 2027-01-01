"""Slack Bolt Socket Mode app: DMs, @mentions, /kubelab, and interactive write approvals."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from .agent import AgentReply, DevOpsAgent
from .auth import SlackAuthorizer
from .config import Settings
from .llm import LLMClient
from .tools import ToolRegistry

logger = logging.getLogger(__name__)

MENTION_RE = re.compile(r"<@[A-Z0-9]+>")
REFUSAL_TEXT = "Xin lỗi, bạn không có quyền sử dụng KubeLab DevOps bot."


def _approval_blocks(reply: AgentReply) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = [{"type": "section", "text": {"type": "mrkdwn", "text": reply.text}}]
    for pw in reply.pending_writes:
        payload = json.dumps({"action": pw.action, "namespace": pw.namespace, "name": pw.name})
        blocks.append(
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Cần xác nhận:* {pw.summary}"},
            }
        )
        blocks.append(
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Approve"},
                        "style": "primary",
                        "action_id": "approve_write_action",
                        "value": payload,
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Reject"},
                        "style": "danger",
                        "action_id": "reject_write_action",
                        "value": payload,
                    },
                ],
            }
        )
    return blocks


def create_slack_app(settings: Settings) -> App:
    app = App(token=settings.slack_bot_token)
    auth = SlackAuthorizer(settings.allowed_emails)
    registry = ToolRegistry(settings)
    llm = LLMClient(settings)
    agent = DevOpsAgent(llm=llm, registry=registry)

    def _reply(say: Any, reply: AgentReply, thread_ts: str | None = None) -> None:
        kwargs: dict[str, Any] = {"text": reply.text}
        if thread_ts:
            kwargs["thread_ts"] = thread_ts
        if reply.pending_writes:
            kwargs["blocks"] = _approval_blocks(reply)
        say(**kwargs)

    @app.event("app_mention")
    def handle_mention(event: dict[str, Any], say: Any, client: Any) -> None:
        user_id = event.get("user")
        thread_ts = event.get("thread_ts") or event.get("ts")
        if not auth.is_allowed(user_id, client):
            say(text=REFUSAL_TEXT, thread_ts=thread_ts)
            return
        text = MENTION_RE.sub("", str(event.get("text") or "")).strip()
        logger.info("Handling Slack mention", extra={"event": "slack_mention", "user_id": user_id})
        if not text or text.lower() == "status":
            say(text=agent.quick_status(), thread_ts=thread_ts)
            return
        _reply(say, agent.run(text), thread_ts=thread_ts)

    @app.event("message")
    def handle_dm(event: dict[str, Any], say: Any, client: Any) -> None:
        if event.get("channel_type") != "im" or event.get("bot_id") or event.get("subtype"):
            return
        user_id = event.get("user")
        if not auth.is_allowed(user_id, client):
            say(text=REFUSAL_TEXT)
            return
        text = str(event.get("text") or "").strip()
        logger.info("Handling Slack DM", extra={"event": "slack_dm", "user_id": user_id})
        if not text:
            return
        if text.lower() == "status":
            say(text=agent.quick_status())
            return
        _reply(say, agent.run(text))

    @app.command("/kubelab")
    def handle_slash(ack: Any, respond: Any, command: dict[str, Any], client: Any) -> None:
        ack()
        user_id = command.get("user_id")
        if not auth.is_allowed(user_id, client):
            respond(text=REFUSAL_TEXT)
            return
        text = str(command.get("text") or "").strip()
        if not text or text.lower() == "status":
            respond(text=agent.quick_status())
            return
        if text.lower() == "help":
            respond(
                text=(
                    "*Lệnh hỗ trợ:*\n"
                    "• /kubelab status: xem nhanh trạng thái cluster, Argo CD, labs và Cloud SQL\n"
                    "• /kubelab <câu hỏi>: hỏi AI bot tra cứu Grafana, Kubernetes, SQL hoặc runbooks\n"
                    "• Nhắn DM trực tiếp hoặc @devops-bot trong kênh #devops"
                )
            )
            return
        reply = agent.run(text)
        if reply.pending_writes:
            respond(text=reply.text, blocks=_approval_blocks(reply))
        else:
            respond(text=reply.text)

    @app.action("approve_write_action")
    def handle_approve(ack: Any, body: dict[str, Any], respond: Any, client: Any) -> None:
        ack()
        user_id = (body.get("user") or {}).get("id")
        if not auth.is_allowed(user_id, client):
            respond(text=REFUSAL_TEXT, replace_original=False)
            return
        raw = ((body.get("actions") or [{}])[0]).get("value") or "{}"
        data = json.loads(raw)
        action = data.get("action")
        ns = data.get("namespace")
        name = data.get("name")
        logger.info(
            "User approved write action %s on %s/%s",
            action,
            ns,
            name,
            extra={"event": "write_approved", "user_id": user_id, "action": action},
        )
        try:
            if action == "restart_deployment":
                res = registry.k8s.restart_deployment(name=name, namespace=ns)
            elif action == "delete_labsession":
                res = registry.k8s.delete_labsession(name=name, namespace=ns)
            else:
                raise ValueError(f"Unsupported write action: {action}")
            respond(text=f"Đã thực hiện {action} cho {ns}/{name}: {json.dumps(res)}")
        except Exception as exc:
            respond(text=f"Thực hiện {action} thất bại: {exc}")

    @app.action("reject_write_action")
    def handle_reject(ack: Any, body: dict[str, Any], respond: Any, client: Any) -> None:
        ack()
        user_id = (body.get("user") or {}).get("id")
        if not auth.is_allowed(user_id, client):
            respond(text=REFUSAL_TEXT, replace_original=False)
            return
        raw = ((body.get("actions") or [{}])[0]).get("value") or "{}"
        data = json.loads(raw)
        logger.info(
            "User rejected write action %s on %s/%s",
            data.get("action"),
            data.get("namespace"),
            data.get("name"),
            extra={"event": "write_rejected", "user_id": user_id, "action": data.get("action")},
        )
        respond(text=f"Đã hủy thao tác {data.get('action')} cho {data.get('namespace')}/{data.get('name')}.")

    return app


def run_socket_mode(settings: Settings) -> None:
    if not settings.slack_bot_token or not settings.slack_app_token:
        raise RuntimeError("SLACK_BOT_TOKEN and SLACK_APP_TOKEN are required for Socket Mode")
    app = create_slack_app(settings)
    logger.info("Starting glab-devops-bot in Slack Socket Mode", extra={"event": "bot_start"})
    handler = SocketModeHandler(app, settings.slack_app_token)
    handler.start()
