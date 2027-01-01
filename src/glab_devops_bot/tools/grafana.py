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
        self._ds_uid_cache: dict[str, str] = {}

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
                    "clientInfo": {"name": "glab-devops-bot", "version": "0.1.2"},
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
        if result.get("isError"):
            content = result.get("content") or []
            err_text = " ".join(str(c.get("text", c)) if isinstance(c, dict) else str(c) for c in content)
            raise RuntimeError(f"mcp-grafana tool {name} failed: {err_text}")
        content = result.get("content") or []
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
            else:
                parts.append(json.dumps(item, ensure_ascii=False))
        out = "\n".join(parts).strip()
        return out[:6000] if len(out) > 6000 else out

    @staticmethod
    def _extract_datasources(raw: str) -> list[dict[str, Any]]:
        try:
            parsed = json.loads(raw)
        except Exception:
            return []
        if isinstance(parsed, list):
            return [x for x in parsed if isinstance(x, dict)]
        if isinstance(parsed, dict):
            ds = parsed.get("datasources")
            if isinstance(ds, list):
                return [x for x in ds if isinstance(x, dict)]
        return []

    def _find_datasource_uid(self, ds_type: str) -> str:
        key = ds_type.lower()
        if key in self._ds_uid_cache:
            return self._ds_uid_cache[key]

        for query_args in ({"type": ds_type}, {}):
            try:
                raw = self.call_tool("list_datasources", query_args)
            except Exception:
                continue
            items = self._extract_datasources(raw)
            matching = [item for item in items if key in str(item.get("type", "")).lower() and item.get("uid")]
            if matching:
                # Prefer default datasource if present
                matching.sort(key=lambda x: 0 if x.get("isDefault") else 1)
                uid = str(matching[0]["uid"])
                self._ds_uid_cache[key] = uid
                return uid
        return ""

    def query_prometheus(
        self,
        expr: str,
        datasource_uid: str = "",
        query_type: str = "instant",
        start_time: str = "",
        end_time: str = "",
    ) -> str:
        uid = datasource_uid or self._find_datasource_uid("prometheus")
        args: dict[str, Any] = {"expr": expr, "queryType": query_type or "instant"}
        if uid:
            args["datasourceUid"] = uid
        if args["queryType"] == "range":
            args["startTime"] = start_time or "now-1h"
            args["endTime"] = end_time or "now"
            args["stepSeconds"] = 60
        elif end_time:
            args["endTime"] = end_time
        raw = self.call_tool("query_prometheus", args)
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict) and parsed.get("data") == []:
                return json.dumps(
                    {
                        "expr": expr,
                        "data": [],
                        "note": "No time series matched (value is 0 or metric not yet emitted).",
                    },
                    ensure_ascii=False,
                )
        except Exception:
            pass
        return raw

    def query_loki(
        self,
        logql: str,
        limit: int = 30,
        datasource_uid: str = "",
        start_rfc3339: str = "now-1h",
        end_rfc3339: str = "now",
    ) -> str:
        uid = datasource_uid or self._find_datasource_uid("loki")
        args: dict[str, Any] = {
            "logql": logql,
            "limit": min(max(int(limit), 1), 100),
            "startRfc3339": start_rfc3339,
            "endRfc3339": end_rfc3339,
            "format": "compact",
        }
        if uid:
            args["datasourceUid"] = uid
        return self.call_tool("query_loki_logs", args)

    def list_dashboards(self, query: str = "") -> str:
        return self.call_tool("search_dashboards", {"query": query})
