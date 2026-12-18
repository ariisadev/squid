"""Optional server-only OpenAI-compatible chat completions transport."""
import json
import os
from urllib.parse import urlsplit


def enabled() -> bool:
    return bool(os.getenv("OPENAI_BASE_URL", "").strip())


def endpoint() -> str:
    base = os.getenv("OPENAI_BASE_URL", "").strip().rstrip("/")
    url = urlsplit(base)
    if (not url.hostname or url.username or url.password or url.query or url.fragment
            or not (url.scheme == "https" or (
                url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1", "::1")))):
        raise ValueError("Configure a secure provider base URL.")
    return base.removesuffix("/chat/completions")


def configured() -> bool:
    try:
        return bool(endpoint() and os.getenv("OPENAI_MODEL", "").strip()
                    and os.getenv("OPENAI_API_KEY", "").strip())
    except ValueError:
        return False


def payload(request: dict) -> dict:
    tool = request["tools"][0]
    content = []
    for block in request["messages"][0]["content"]:
        if block["type"] == "image":
            uri = "data:image/jpeg;base64," + block["source"]["data"]
            content.append({"type": "image_url", "image_url": {"url": uri}})
        else:
            content.append(block)
    function = {"name": tool["name"], "description": tool["description"],
                "parameters": tool["input_schema"]}
    return {
        "model": os.environ["OPENAI_MODEL"].strip(),
        "messages": [{"role": "system", "content": request["system"]},
                     {"role": "user", "content": content}],
        "tools": [{"type": "function", "function": function}],
        "tool_choice": {"type": "function", "function": {"name": tool["name"]}},
        "max_completion_tokens": max(2048, request["max_tokens"]),
    }


def unpack(reply: dict, name: str) -> dict:
    try:
        choice, = reply["choices"]
        if choice["finish_reason"] not in ("tool_calls", "stop"):
            raise ValueError
        call, = choice["message"]["tool_calls"]
        function = call["function"]
        if call["type"] != "function" or function["name"] != name:
            raise ValueError
        args = json.loads(function["arguments"])
    except (ValueError, KeyError, TypeError):
        raise ValueError("Invalid completion") from None
    return {"stop_reason": "tool_use", "content": [
        {"type": "tool_use", "name": name, "input": args}
    ]}
