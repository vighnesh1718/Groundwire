from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import TextIO

from groundwire import __version__
from groundwire.crawler.frontier import SQLiteFrontier
from groundwire.local_search import LocalSearchProvider

DEFAULT_PROTOCOL_VERSION = "2024-11-05"

TOOLS = [
    {
        "name": "groundwire_search",
        "description": (
            "Search Groundwire's local self-hosted web index and return ranked pages "
            "with titles, URLs, query-aware snippets, and citations."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query text."},
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 20,
                    "default": 5,
                    "description": "Maximum number of results to return.",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "groundwire_search_passages",
        "description": (
            "Retrieve grounded text passages (chunks) from Groundwire's local index "
            "within an optional approximate token budget for LLM context windows."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query text."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 8},
                "max_chars": {"type": "integer", "minimum": 120, "maximum": 2000, "default": 600},
                "max_per_doc": {"type": "integer", "minimum": 1, "maximum": 5, "default": 2},
                "token_budget": {
                    "type": "integer",
                    "minimum": 50,
                    "maximum": 32000,
                    "description": "Optional approximate token budget across returned passages.",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "groundwire_stats",
        "description": "Return document/segment counts and crawl frontier status for the local index.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _jsonrpc_result(msg_id, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _jsonrpc_error(msg_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _tool_response(payload: dict, *, is_error: bool = False) -> dict:
    return {
        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
        "isError": is_error,
    }


class GroundwireMCPServer:
    """Minimal dependency-free MCP server (JSON-RPC 2.0 over stdio)."""

    def __init__(
        self,
        index_path: str | Path = "data/index",
        state_path: str | Path | None = "data/crawl.sqlite3",
    ):
        self.state_path = Path(state_path) if state_path else None
        self.provider = LocalSearchProvider(index_path, state_path=self.state_path)

    def _call_tool(self, name: str, arguments: dict) -> dict:
        if name == "groundwire_search":
            query = str(arguments.get("query") or "").strip()
            if not query:
                return _tool_response({"error": "query is required"}, is_error=True)
            limit = max(1, min(20, int(arguments.get("limit", 5))))
            results = self.provider.index.search(query, limit=limit)
            return _tool_response({
                "query": query,
                "results": [item.model_dump(mode="json") for item in results],
            })

        if name == "groundwire_search_passages":
            query = str(arguments.get("query") or "").strip()
            if not query:
                return _tool_response({"error": "query is required"}, is_error=True)
            limit = max(1, min(20, int(arguments.get("limit", 8))))
            max_chars = max(120, min(2000, int(arguments.get("max_chars", 600))))
            max_per_doc = max(1, min(5, int(arguments.get("max_per_doc", 2))))
            raw_budget = arguments.get("token_budget")
            token_budget = max(50, min(32000, int(raw_budget))) if raw_budget is not None else None
            passages = self.provider.index.search_passages(
                query,
                limit=limit,
                max_chars=max_chars,
                max_per_doc=max_per_doc,
                token_budget=token_budget,
            )
            return _tool_response({
                "query": query,
                "total_approx_tokens": sum(item.approx_tokens for item in passages),
                "passages": [item.model_dump(mode="json") for item in passages],
            })

        if name == "groundwire_stats":
            payload: dict = {"index": self.provider.stats()}
            if self.state_path and self.state_path.exists():
                frontier = SQLiteFrontier(self.state_path)
                try:
                    payload["crawler"] = frontier.stats()
                finally:
                    frontier.close()
            return _tool_response(payload)

        return _tool_response({"error": f"Unknown tool: {name}"}, is_error=True)

    def handle_message(self, message: dict) -> dict | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return _jsonrpc_error(message.get("id") if isinstance(message, dict) else None, -32600, "Invalid Request")

        method = message.get("method")
        msg_id = message.get("id")
        params = message.get("params") or {}

        # Notifications carry no id and expect no reply.
        if "id" not in message:
            return None

        if method == "initialize":
            client_version = params.get("protocolVersion") if isinstance(params, dict) else None
            return _jsonrpc_result(msg_id, {
                "protocolVersion": str(client_version or DEFAULT_PROTOCOL_VERSION),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "groundwire", "version": __version__},
            })

        if method == "ping":
            return _jsonrpc_result(msg_id, {})

        if method == "tools/list":
            return _jsonrpc_result(msg_id, {"tools": TOOLS})

        if method == "tools/call":
            if not isinstance(params, dict) or not isinstance(params.get("name"), str):
                return _jsonrpc_error(msg_id, -32602, "Invalid params")
            arguments = params.get("arguments") or {}
            if not isinstance(arguments, dict):
                return _jsonrpc_error(msg_id, -32602, "arguments must be an object")
            try:
                return _jsonrpc_result(msg_id, self._call_tool(params["name"], arguments))
            except (TypeError, ValueError) as exc:
                return _jsonrpc_result(msg_id, _tool_response({"error": str(exc)}, is_error=True))

        return _jsonrpc_error(msg_id, -32601, f"Method not found: {method}")

    def serve_stdio(self, stdin: TextIO | None = None, stdout: TextIO | None = None) -> None:
        in_stream = stdin or sys.stdin
        out_stream = stdout or sys.stdout
        for raw_line in in_stream:
            line = raw_line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                response = _jsonrpc_error(None, -32700, "Parse error")
            else:
                response = self.handle_message(message)
            if response is not None:
                out_stream.write(json.dumps(response, ensure_ascii=False) + "\n")
                out_stream.flush()
