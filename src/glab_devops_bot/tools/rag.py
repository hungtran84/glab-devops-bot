"""Cloudflare Workers AI embeddings + Cloudflare Vectorize v2 RAG tool and indexer."""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

INDEXABLE_EXTENSIONS = {".md", ".yaml", ".yml", ".txt"}


def chunk_text(text: str, max_chars: int = 1200, overlap: int = 150) -> list[str]:
    """Split text into overlapping character chunks."""
    clean = text.strip()
    if not clean:
        return []
    chunks: list[str] = []
    start = 0
    while start < len(clean):
        end = min(start + max_chars, len(clean))
        chunks.append(clean[start:end])
        if end >= len(clean):
            break
        start = max(end - overlap, start + 1)
    return chunks


class VectorizeRAG:
    """Embeds with Workers AI (@cf/baai/bge-m3) and queries/upserts Cloudflare Vectorize v2."""

    def __init__(
        self,
        account_id: str,
        api_token: str,
        index_name: str = "kubelab-docs",
        embedding_model: str = "@cf/baai/bge-m3",
        timeout: float = 30.0,
    ) -> None:
        self.account_id = account_id
        self.api_token = api_token
        self.index_name = index_name
        self.embedding_model = embedding_model
        self.timeout = timeout

    @property
    def is_configured(self) -> bool:
        return bool(self.account_id and self.api_token and self.index_name)

    def _headers(self, content_type: str = "application/json") -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_token}",
            "Content-Type": content_type,
        }

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not self.is_configured:
            raise RuntimeError("RAG is not configured (missing CLOUDFLARE_API_TOKEN)")
        url = f"https://api.cloudflare.com/client/v4/accounts/{self.account_id}/ai/run/{self.embedding_model}"
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(url, headers=self._headers(), json={"text": texts})
            resp.raise_for_status()
            data = resp.json()
        vectors = (data.get("result") or {}).get("data")
        if not isinstance(vectors, list):
            raise ValueError(f"Unexpected embedding response: {data}")
        return vectors

    def retrieve(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        if not self.is_configured:
            return [{"error": "RAG chưa được cấu hình (thiếu CLOUDFLARE_API_TOKEN)."}]
        vector = self.embed([query])[0]
        url = (
            f"https://api.cloudflare.com/client/v4/accounts/"
            f"{self.account_id}/vectorize/v2/indexes/{self.index_name}/query"
        )
        payload = {
            "vector": vector,
            "topK": min(max(int(top_k), 1), 10),
            "returnMetadata": "all",
        }
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(url, headers=self._headers(), json=payload)
            resp.raise_for_status()
            data = resp.json()
        matches = (data.get("result") or {}).get("matches") or []
        out: list[dict[str, Any]] = []
        for m in matches:
            meta = m.get("metadata") or {}
            out.append(
                {
                    "id": m.get("id", ""),
                    "score": round(float(m.get("score", 0.0)), 4),
                    "source": meta.get("source", ""),
                    "text": meta.get("text", ""),
                }
            )
        return out

    def index_paths(self, paths: list[str], batch_size: int = 16) -> int:
        """Walk files/dirs, chunk, embed, and upsert into Vectorize v2 as NDJSON."""
        if not self.is_configured:
            raise RuntimeError("RAG is not configured (missing CLOUDFLARE_API_TOKEN)")

        records: list[tuple[str, str, str]] = []
        for raw_path in paths:
            p = Path(raw_path)
            files = [p] if p.is_file() else sorted(p.rglob("*"))
            for f in files:
                if not f.is_file() or f.suffix.lower() not in INDEXABLE_EXTENSIONS:
                    continue
                if any(part.startswith(".") or part == "node_modules" for part in f.parts):
                    continue
                try:
                    text = f.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                for idx, chunk in enumerate(chunk_text(text)):
                    doc_id = hashlib.sha256(f"{f}:{idx}".encode()).hexdigest()[:32]
                    records.append((doc_id, str(f), chunk))

        url = (
            f"https://api.cloudflare.com/client/v4/accounts/"
            f"{self.account_id}/vectorize/v2/indexes/{self.index_name}/upsert"
        )
        total = 0
        for i in range(0, len(records), batch_size):
            batch = records[i : i + batch_size]
            vectors = self.embed([r[2] for r in batch])
            ndjson_lines = []
            for (doc_id, src, chunk), vec in zip(batch, vectors, strict=True):
                ndjson_lines.append(
                    json.dumps(
                        {
                            "id": doc_id,
                            "values": vec,
                            "metadata": {"source": src, "text": chunk[:1000]},
                        },
                        ensure_ascii=False,
                    )
                )
            body = "\n".join(ndjson_lines)
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(
                    url,
                    headers=self._headers("application/x-ndjson"),
                    content=body.encode("utf-8"),
                )
                resp.raise_for_status()
            total += len(batch)
        return total
