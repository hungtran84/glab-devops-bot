"""Pluggable OpenAI-compatible LLM client (Cloudflare Workers AI via AI Gateway, Gemini, Groq)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import httpx

from .config import Settings

logger = logging.getLogger(__name__)


class LLMNotConfiguredError(RuntimeError):
    """Raised when no LLM API key/token is configured."""


@dataclass(frozen=True)
class ProviderEndpoint:
    name: str
    url: str
    model: str
    headers: dict[str, str]


class LLMClient:
    """Calls Cloudflare Workers AI via AI Gateway, falling back to Gemini or Groq if configured."""

    def __init__(self, settings: Settings, timeout: float = 45.0) -> None:
        self.settings = settings
        self.timeout = timeout
        self.endpoints = self._build_endpoints(settings)

    @staticmethod
    def _build_endpoints(s: Settings) -> list[ProviderEndpoint]:
        endpoints: list[ProviderEndpoint] = []

        if s.cloudflare_api_token and s.cloudflare_account_id:
            url = s.llm_base_url or (
                f"https://api.cloudflare.com/client/v4/accounts/{s.cloudflare_account_id}/ai/v1/chat/completions"
            )
            headers = {
                "Authorization": f"Bearer {s.cloudflare_api_token}",
                "Content-Type": "application/json",
            }
            if s.cloudflare_ai_gateway_id:
                headers["cf-aig-gateway-id"] = s.cloudflare_ai_gateway_id
            endpoints.append(
                ProviderEndpoint(
                    name="cloudflare-workers-ai",
                    url=url,
                    model=s.llm_model,
                    headers=headers,
                )
            )

        if s.gemini_api_key:
            endpoints.append(
                ProviderEndpoint(
                    name="gemini",
                    url="https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
                    model=s.gemini_model,
                    headers={
                        "Authorization": f"Bearer {s.gemini_api_key}",
                        "Content-Type": "application/json",
                    },
                )
            )

        if s.groq_api_key:
            endpoints.append(
                ProviderEndpoint(
                    name="groq",
                    url="https://api.groq.com/openai/v1/chat/completions",
                    model=s.groq_model,
                    headers={
                        "Authorization": f"Bearer {s.groq_api_key}",
                        "Content-Type": "application/json",
                    },
                )
            )

        # Respect explicit LLM_PROVIDER preference by moving it first
        if s.llm_provider in {"gemini", "groq"}:
            endpoints.sort(key=lambda ep: 0 if ep.name == s.llm_provider else 1)

        return endpoints

    @property
    def is_configured(self) -> bool:
        return bool(self.endpoints)

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        if not self.endpoints:
            raise LLMNotConfiguredError(
                "Chưa có API token cho LLM (cần CLOUDFLARE_API_TOKEN, GEMINI_API_KEY hoặc GROQ_API_KEY trong Secret devops-bot-llm)."
            )

        last_err: Exception | None = None
        for ep in self.endpoints:
            payload: dict[str, Any] = {
                "model": ep.model,
                "messages": messages,
                "temperature": temperature,
            }
            if tools:
                payload["tools"] = tools
                payload["tool_choice"] = "auto"
            try:
                with httpx.Client(timeout=self.timeout) as client:
                    resp = client.post(ep.url, headers=ep.headers, json=payload)
                    resp.raise_for_status()
                    data = resp.json()
                choice = (data.get("choices") or [{}])[0]
                msg = choice.get("message")
                if not isinstance(msg, dict):
                    raise ValueError(f"Unexpected LLM response from {ep.name}: {data}")
                return msg
            except Exception as exc:
                last_err = exc
                logger.warning(
                    "LLM provider %s failed: %s",
                    ep.name,
                    exc,
                    extra={"event": "llm_error", "status": "error"},
                )

        raise RuntimeError(f"All configured LLM providers failed: {last_err}") from last_err
