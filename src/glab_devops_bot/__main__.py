"""CLI entrypoint for glab-devops-bot."""

from __future__ import annotations

import argparse
import sys

from .config import Settings
from .logging_otel import configure_logging, configure_otel
from .selftest import run_selftest
from .slack_app import run_socket_mode
from .tools.rag import VectorizeRAG


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="glab-devops-bot")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("serve", help="Run the Slack Socket Mode bot (default)")
    sub.add_parser("self-test", help="Run connectivity checks for all tools")
    idx = sub.add_parser("index-docs", help="Index markdown/YAML docs into Cloudflare Vectorize")
    idx.add_argument("paths", nargs="+", help="Files or directories to index")

    args = parser.parse_args(argv)
    cmd = args.command or "serve"

    settings = Settings.from_env()
    configure_logging(settings.log_level)
    configure_otel(settings.otlp_endpoint)

    if cmd == "serve":
        run_socket_mode(settings)
    elif cmd == "self-test":
        sys.exit(run_selftest(settings))
    elif cmd == "index-docs":
        rag = VectorizeRAG(
            account_id=settings.cloudflare_account_id,
            api_token=settings.cloudflare_api_token,
            index_name=settings.vectorize_index,
            embedding_model=settings.embedding_model,
        )
        count = rag.index_paths(args.paths)
        print(f"Indexed {count} chunks into Vectorize index '{settings.vectorize_index}'")


if __name__ == "__main__":
    main()
