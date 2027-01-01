# Changelog

All notable changes to `glab-devops-bot` are documented in this file.

## [v0.1.2] - 2027-01-01

### Fixed
- **mcp-grafana datasource resolution**: fixed GrafanaMCPClient._find_datasource_uid to pass type (not dsType) to list_datasources and parse the {"datasources": [...]} object returned by mcp-grafana v2.10.0 (plus caching resolved UIDs). Previously, both query_prometheus and query_loki failed with No Prometheus/Loki datasource found in Grafana.
- **Empty Prometheus series handling**: annotate empty data: [] responses clearly so the LLM treats missing series as 0 instead of an error, and default query_loki to a 1-hour compact window.

### Added
- **count_active_labs tool**: dedicated high-level tool that cross-checks Kubernetes LabSession CRs (grouped by phase) with the Prometheus kubelab_active_labs metric, gracefully falling back to Kubernetes data if Prometheus is unavailable.
- **Structured Slack & tool-call logging**: log incoming Slack mentions/DMs and tool executions at INFO level for easier troubleshooting.

## [v0.1.1] - 2027-01-01

### Fixed
- **Workers AI multi-turn tool calling**: sanitize assistant tool-call messages before sending them back to Cloudflare Workers AI (replace `content: null` with `""` and omit `refusal: null`), fixing HTTP 400 `AiError: Bad input` on the second turn after a tool call.
- **System prompt**: explicitly instruct the agent to consult `rag_retrieve` for runbook and troubleshooting questions alongside live cluster/observability tools.

## [v0.1.0] - 2027-01-01

### Added
- **Slack Socket Mode bot** (`slack_bolt`) listening to direct messages, channel `@mentions`, and the `/kubelab` slash command (no ingress or public endpoint required).
- **Strict user authorization**: email-based allowlist (defaults to `hungtran177@gmail.com`), refusing unauthorized Slack users politely.
- **Pluggable LLM client** using OpenAI-compatible chat completions:
  - Primary: Cloudflare Workers AI (`@cf/meta/llama-3.3-70b-instruct-fp8-fast`) routed via Cloudflare AI Gateway (`kubelab-devops-bot`).
  - Optional fallback providers via environment variables: Google Gemini free tier (`GEMINI_API_KEY`) or Groq (`GROQ_API_KEY`).
- **Read-only DevOps tools** exposed via LLM function calling:
  - **Observability (`mcp-grafana`)**: Streamable HTTP MCP client querying Prometheus (PromQL), Loki (LogQL), dashboards, and Tempo through `mcp-grafana.observability.svc.cluster.local:8000/mcp`.
  - **Kubernetes & Argo CD**: Dedicated least-privilege ServiceAccount and ClusterRole (no Secrets access) inspecting pods, events, nodes, namespaces, deployments, `LabSession` CRs (`lab.glab.io/v1alpha1`), and Argo CD `Application` CRs (`argoproj.io/v1alpha1`).
  - **Cloud SQL (PostgreSQL 17, read-only)**: Private IP + Workload Identity IAM authentication via `cloud-sql-python-connector[pg8000]` with fixed parameterized queries on `users`, `lab_runs`, and `credit_ledger`. User emails are always masked and hashed before returning to the LLM or Slack.
  - **RAG (`retrieve`)**: Cloudflare Vectorize v2 (`kubelab-docs`, 1024 dims cosine) with Workers AI `@cf/baai/bge-m3` embeddings, plus an `index-docs` CLI command to index runbooks, design docs, READMEs, and scenario YAMLs.
- **Gated write actions** (default disabled via `WRITE_ACTIONS_ENABLED=false`): restart Deployment or delete stuck `LabSession`, always gated behind interactive Slack **Approve / Reject** buttons restricted to allowlisted users, with structured audit logs.
- **Self-observability**: OpenTelemetry OTLP HTTP traces and metrics exported to `OTEL_EXPORTER_OTLP_ENDPOINT` and structured JSON logs.
- **In-pod self-test** (`glab-devops-bot self-test`) validating Grafana MCP, Kubernetes API, Cloud SQL IAM, LLM, and RAG connectivity.
- **Hardened container & CI**: Python 3.12 slim multi-stage Dockerfile running as non-root UID `65532` with `readOnlyRootFilesystem: true`, multi-arch (`linux/amd64`, `linux/arm64`) GHCR build workflow, and manual image retag workflow.
