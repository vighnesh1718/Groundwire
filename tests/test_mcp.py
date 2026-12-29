import io
import json

from groundwire.crawler.frontier import SQLiteFrontier
from groundwire.mcp_server import GroundwireMCPServer


def test_mcp_server_stdio_roundtrip(tmp_path):
    index_path = tmp_path / "index"
    state_path = tmp_path / "crawl.sqlite3"
    server = GroundwireMCPServer(index_path=index_path, state_path=state_path)
    server.provider.index.upsert_documents([{
        "url": "https://example.com/mcp",
        "title": "MCP integration guide",
        "text": "Groundwire exposes a built-in stdio MCP server for local AI agents and Ollama workflows.",
        "domain": "example.com",
        "content_hash": "hash-mcp",
    }])
    frontier = SQLiteFrontier(state_path)
    frontier.enqueue("https://example.com/mcp", 0)
    frontier.mark("https://example.com/mcp", "done")
    frontier.close()

    requests = [
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}}),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
        json.dumps({
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "groundwire_search", "arguments": {"query": "MCP server", "limit": 3}},
        }),
        json.dumps({
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "groundwire_search_passages", "arguments": {"query": "local AI agents"}},
        }),
        json.dumps({
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "groundwire_stats", "arguments": {}},
        }),
        json.dumps({"jsonrpc": "2.0", "id": 6, "method": "unknown/method"}),
        "{not-json",
    ]

    out = io.StringIO()
    server.serve_stdio(stdin=io.StringIO("\n".join(requests) + "\n"), stdout=out)
    responses = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
    assert len(responses) == 7

    assert responses[0]["result"]["serverInfo"]["name"] == "groundwire"
    tool_names = [t["name"] for t in responses[1]["result"]["tools"]]
    assert set(tool_names) == {"groundwire_search", "groundwire_search_passages", "groundwire_stats"}

    search_payload = json.loads(responses[2]["result"]["content"][0]["text"])
    assert search_payload["results"][0]["title"] == "MCP integration guide"

    passage_payload = json.loads(responses[3]["result"]["content"][0]["text"])
    assert passage_payload["total_approx_tokens"] > 0

    stats_payload = json.loads(responses[4]["result"]["content"][0]["text"])
    assert stats_payload["index"]["documents"] == 1
    assert stats_payload["crawler"]["done"] == 1

    assert responses[5]["error"]["code"] == -32601
    assert responses[6]["error"]["code"] == -32700
