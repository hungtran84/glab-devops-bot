"""Configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_list(name: str, default: str = "") -> tuple[str, ...]:
    raw = os.getenv(name, default)
    items = [item.strip().lower() for item in raw.split(",") if item.strip()]
    return tuple(items)


@dataclass(frozen=True)
class Settings:
    # Slack
    slack_bot_token: str
    slack_app_token: str
    slack_signing_secret: str
    allowed_emails: tuple[str, ...]

    # LLM (Cloudflare Workers AI via AI Gateway, with optional Gemini / Groq fallback)
    llm_provider: str
    cloudflare_account_id: str
    cloudflare_api_token: str
    cloudflare_ai_gateway_id: str
    llm_model: str
    llm_base_url: str
    gemini_api_key: str
    gemini_model: str
    groq_api_key: str
    groq_model: str

    # RAG (Cloudflare Vectorize + Workers AI embeddings)
    vectorize_index: str
    embedding_model: str

    # mcp-grafana
    mcp_grafana_url: str

    # Kubernetes
    platform_namespace: str
    argocd_namespace: str

    # Cloud SQL (IAM read-only)
    cloudsql_instance: str
    cloudsql_db_user: str
    cloudsql_db_name: str
    cloudsql_private_ip: bool

    # Write actions (disabled by default)
    write_actions_enabled: bool

    # Observability
    otlp_endpoint: str
    log_level: str

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            slack_bot_token=os.getenv("SLACK_BOT_TOKEN", "").strip(),
            slack_app_token=os.getenv("SLACK_APP_TOKEN", "").strip(),
            slack_signing_secret=os.getenv("SLACK_SIGNING_SECRET", "").strip(),
            allowed_emails=_env_list("ALLOWED_EMAILS", "hungtran177@gmail.com"),
            llm_provider=os.getenv("LLM_PROVIDER", "cloudflare").strip().lower(),
            cloudflare_account_id=os.getenv("CLOUDFLARE_ACCOUNT_ID", "9f07d463a3c9c47054ab25b7b749abac").strip(),
            cloudflare_api_token=os.getenv("CLOUDFLARE_API_TOKEN", "").strip(),
            cloudflare_ai_gateway_id=os.getenv("CLOUDFLARE_AI_GATEWAY_ID", "kubelab-devops-bot").strip(),
            llm_model=os.getenv("LLM_MODEL", "@cf/meta/llama-3.3-70b-instruct-fp8-fast").strip(),
            llm_base_url=os.getenv("LLM_BASE_URL", "").strip(),
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.0-flash").strip(),
            groq_api_key=os.getenv("GROQ_API_KEY", "").strip(),
            groq_model=os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip(),
            vectorize_index=os.getenv("VECTORIZE_INDEX", "kubelab-docs").strip(),
            embedding_model=os.getenv("EMBEDDING_MODEL", "@cf/baai/bge-m3").strip(),
            mcp_grafana_url=os.getenv(
                "MCP_GRAFANA_URL",
                "http://mcp-grafana.observability.svc.cluster.local:8000/mcp",
            ).strip(),
            platform_namespace=os.getenv("PLATFORM_NAMESPACE", "glab-platform").strip(),
            argocd_namespace=os.getenv("ARGOCD_NAMESPACE", "argocd").strip(),
            cloudsql_instance=os.getenv("CLOUDSQL_INSTANCE", "").strip(),
            cloudsql_db_user=os.getenv("CLOUDSQL_DB_USER", "").strip(),
            cloudsql_db_name=os.getenv("CLOUDSQL_DB_NAME", "kubelab").strip(),
            cloudsql_private_ip=_env_bool("CLOUDSQL_PRIVATE_IP", True),
            write_actions_enabled=_env_bool("WRITE_ACTIONS_ENABLED", False),
            otlp_endpoint=os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip(),
            log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper(),
        )
