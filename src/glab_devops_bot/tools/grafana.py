"""Streamable-HTTP MCP client for in-cluster mcp-grafana (read-only)."""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class GrafanaMCPClient:
    """Minimal MCP Streamable-HTTP client talking to mcp-grafana."""

    def __init__(self, url: str, timeout: float = 20.0) -> None:
        self.url = url
        self.timeout = timeout
        self._session_id: str | None = None
        self._req_id = 0

    def _next_id(self) -> int:
        self._req_id += 1
        return self._req_id

    @staticmethod
    def _parse_response(resp: httpx.Response) -> dict[str, Any]:
        ctype = resp.headers.get("content-type", "")
        text = resp.text.strip()
        if not text:
            return {}
        if "text/event-stream" in ctype or text.startswith("event:") or text.startswith("data:"):
            last_obj: dict[str, Any] = {}
            for line in text.splitlines():
                if line.startswith("data:"):
                    raw = line[5:].strip()
                    if raw:
                        try:
                            last_obj = json.loads(raw)
                        except json.JSONDecodeError:
                            pass
            return last_obj
        return resp.json()

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(self.url, headers=headers, json=payload)
            resp.raise_for_status()
            sid = resp.headers.get("mcp-session-id")
            if sid:
                self._session_id = sid
            return self._parse_response(resp)

    def initialize(self) -> dict[str, Any]:
        res = self._post(
            {
                "jsonrpc": "2.0",
                "id": self._next_id(),
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "glab-devops-bot", "version": "0.1.0"},
                },
            }
        )
        try:
            self._post({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
        except Exception:
            pass
        return res

    def _ensure_session(self) -> None:
        if not self._session_id:
            self.initialize()

    def list_tools(self) -> list[str]:
        self._ensure_session()
        res = self._post({"jsonrpc": "2.0", "id": self._next_id(), "method": "tools/list", "params": {}})
        tools = (res.get("result") or {}).get("tools") or []
        return [str(t.get("name", "")) for t in tools if t.get("name")]

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> str:
        self._ensure_session()
        res = self._post(
            {
                "jsonrpc": "2.0",
                "id": self._next_id(),
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments or {}},
            }
        )
        if "error" in res:
            raise RuntimeError(f"mcp-grafana error: {res['error']}")
        result = res.get("result") or {}
        content = result.get("content") or []
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
            else:
                parts.append(json.dumps(item, ensure_ascii=False))
        out = "\n".join(parts).strip()
        return out[:6000] if len(out) > 6000 else out

    def _find_datasource_uid(self, ds_type: str) -> str:
        raw = self.call_tool("list_datasources", {"dsType": ds_type})
        try:
            items = json.loads(raw)
            if isinstance(items, list) and items:
                return str(items[0].get("uid") or "")
        except Exception:
            pass
        raw_all = self.call_tool("list_datasources", {})
        try:
            items = json.loads(raw_all)
            if isinstance(items, list):
                for item in items:
                    if ds_type.lower() in str(item.get("type", "")).lower():
                        return str(item.get("uid") or "")
        except Exception:
            pass
        return ""

    def query_prometheus(self, expr: str, datasource_uid: str = "") -> str:
        uid = datasource_uid or self._find_datasource_uid("prometheus")
        if not uid:
            return json.dumps({"error": "No Prometheus datasource found in Grafana"})
        return self.call_tool(
            "query_prometheus",
            {"datasourceUid": uid, "expr": expr, "queryType": "instant"},
        )

    def query_loki(self, logql: str, limit: int = 30, datasource_uid: str = "") -> str:
        uid = datasource_uid or self._find_datasource_uid("loki")
        if not uid:
            return json.dumps({"error": "No Loki datasource found in Grafana"})
        return self.call_tool(
            "query_loki_logs",
            {"datasourceUid": uid, "logql": logql, "limit": min(max(limit, 1), 100)},
        )

    def list_dashboards(self, query: str = "") -> str:
        return self.call_tool("search_dashboards", {"query": query})
