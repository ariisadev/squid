"""Server-only Responses and OpenAI-compatible Chat Completions transports."""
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


def uses_responses() -> bool:
    return os.environ.get("OPENAI_MODEL", "").strip() == "gpt-6.3-astra"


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
    model = os.environ["OPENAI_MODEL"].strip()
    if uses_responses():
        # Astra requires Responses for function tools with reasoning enabled.
        inputs = [
            {"type": "input_image", "image_url": part["image_url"]["url"]}
            if part["type"] == "image_url" else {"type": "input_text", "text": part["text"]}
            for part in content
        ]
        return {
            "model": model,
            "store": False,
            "reasoning": {"effort": "low"},
            "instructions": request["system"],
            "input": [{"role": "user", "content": inputs}],
            "tools": [{"type": "function", **function, "strict": False}],
            "tool_choice": {"type": "function", "name": tool["name"]},
            "parallel_tool_calls": False,
            "max_output_tokens": max(2048, request["max_tokens"]),
        }
    return {
        "model": model,
        "messages": [{"role": "system", "content": request["system"]},
                     {"role": "user", "content": content}],
        "tools": [{"type": "function", "function": function}],
        "tool_choice": {"type": "function", "function": {"name": tool["name"]}},
        "max_completion_tokens": max(2048, request["max_tokens"]),
    }


def unpack(reply: dict, name: str) -> dict:
    try:
        if uses_responses():
            if reply["status"] != "completed":
                raise ValueError
            call, = [item for item in reply["output"] if item["type"] == "function_call"]
            if call["name"] != name or call.get("status", "completed") != "completed":
                raise ValueError
            args = json.loads(call["arguments"])
        else:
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
