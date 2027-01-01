# glab-devops-bot

Python DevOps Slack bot for the KubeLab platform.

## Features
- **Slack Socket Mode** (no public ingress): responds to DMs, `@mentions`, and `/kubelab`.
- **Allowlist auth**: only Slack users whose profile email is in `ALLOWED_EMAILS` can interact with the bot.
- **LLM**: Cloudflare Workers AI (`@cf/meta/llama-3.3-70b-instruct-fp8-fast`) through Cloudflare AI Gateway (`kubelab-devops-bot`), with optional fallback to Gemini free tier or Groq.
- **Read-only tools**:
  1. `mcp-grafana` (PromQL, LogQL, dashboards, Tempo)
  2. Kubernetes & Argo CD (`Pod`, `Event`, `Node`, `Deployment`, `LabSession`, `Application`; no `Secret` access)
  3. Cloud SQL PostgreSQL via Workload Identity IAM (fixed queries on `users`, `lab_runs`, `credit_ledger`, emails masked/hashed)
  4. Cloudflare Vectorize RAG (`retrieve` tool + `index-docs` CLI)
- **Gated write actions** (disabled by default): restart deployment or delete stuck `LabSession`, requiring an interactive Slack Approve button press by an allowlisted user.

## CLI commands
```bash
glab-devops-bot serve          # Run the Slack Socket Mode bot
glab-devops-bot self-test      # Test Grafana, K8s, Cloud SQL, LLM, and RAG
glab-devops-bot index-docs /path/to/docs   # Chunk, embed, and upsert docs into Vectorize
```

## Local development
```bash
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
ruff check src tests
pytest
```
