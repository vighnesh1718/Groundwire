"""Let an Ollama chat model call Groundwire as a web-search tool.

Run Groundwire separately, then execute:
    python examples/ollama_tool_search.py

Environment:
    OLLAMA_BASE_URL=http://127.0.0.1:11434
    OLLAMA_MODEL=qwen2.5:7b
    GROUNDWIRE_URL=http://127.0.0.1:8000
    GROUNDWIRE_USE_PASSAGES=1  # set to 0 for whole-page snippets instead of chunked passages
    GROUNDWIRE_TOKEN_BUDGET=1200  # approximate token cap for passage responses
    GROUNDWIRE_API_KEY=...  # only when Groundwire API-key auth is enabled
"""

import json
import os

import httpx

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")
GROUNDWIRE_URL = os.getenv("GROUNDWIRE_URL", "http://127.0.0.1:8000").rstrip("/")
GROUNDWIRE_API_KEY = os.getenv("GROUNDWIRE_API_KEY")
GROUNDWIRE_USE_PASSAGES = os.getenv("GROUNDWIRE_USE_PASSAGES", "1") != "0"
GROUNDWIRE_TOKEN_BUDGET = int(os.getenv("GROUNDWIRE_TOKEN_BUDGET", "1200"))

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the public web for current information. Use when the question needs fresh facts or sources.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "A focused web search query."},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
                },
                "required": ["query"],
            },
        },
    }
]


def call_groundwire(query: str, limit: int = 5) -> dict:
    headers = {"X-API-Key": GROUNDWIRE_API_KEY} if GROUNDWIRE_API_KEY else {}
    if GROUNDWIRE_USE_PASSAGES:
        endpoint = f"{GROUNDWIRE_URL}/v1/search/passages"
        payload = {"query": query, "limit": limit, "token_budget": GROUNDWIRE_TOKEN_BUDGET}
    else:
        endpoint = f"{GROUNDWIRE_URL}/v1/search"
        payload = {"query": query, "limit": limit}
    response = httpx.post(
        endpoint,
        json=payload,
        headers=headers,
        timeout=30,
    )
    response.raise_for_status()
    return response.json()


def main() -> None:
    messages = [
        {
            "role": "system",
            "content": (
                "You are a helpful assistant. Use web_search for facts that may have changed "
                "or when the user asks for sources. Base factual claims on returned results. "
                "Cite sources inline with their IDs, for example [1], and never invent URLs."
            ),
        },
        {"role": "user", "content": input("Ask a question: ").strip()},
    ]

    with httpx.Client(timeout=120) as client:
        for _ in range(5):
            response = client.post(
                f"{OLLAMA_BASE_URL}/api/chat",
                json={
                    "model": OLLAMA_MODEL,
                    "messages": messages,
                    "tools": TOOLS,
                    "stream": False,
                },
            )
            response.raise_for_status()
            assistant_message = response.json().get("message", {})
            messages.append(assistant_message)

            tool_calls = assistant_message.get("tool_calls") or []
            if not tool_calls:
                print("\n" + assistant_message.get("content", ""))
                return

            for tool_call in tool_calls:
                function = tool_call.get("function", {})
                if function.get("name") != "web_search":
                    continue
                arguments = function.get("arguments") or {}
                query = str(arguments.get("query", "")).strip()
                limit = max(1, min(10, int(arguments.get("limit", 5))))
                if not query:
                    tool_result = {"error": "Search query was empty"}
                else:
                    try:
                        tool_result = call_groundwire(query, limit)
                    except httpx.HTTPError as exc:
                        tool_result = {"error": f"Groundwire request failed: {exc}"}
                messages.append({
                    "role": "tool",
                    "content": json.dumps(tool_result, ensure_ascii=False),
                })

    print("The model reached the tool-call limit before returning a final answer.")


if __name__ == "__main__":
    main()
