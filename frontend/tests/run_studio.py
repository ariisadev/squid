"""Run from the repo root with an authorized landscape PNG and Chromium installed."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import httpx
import uvicorn

from backend.aftermovie.tests.samples import write_music
from backend.main import create_app


def completion(req):
    assert req.url.host == "gateway.test"
    payload = json.loads(req.content)
    assert payload["tools"][0]["function"]["name"] == "update_recipe"
    body = json.loads(payload["messages"][1]["content"][-1]["text"])
    if body["batch"]:
        assert body["history"][-1]["instruction"] == "Warm the shadows"
        change = {"control": "highlights", "value": -.4}
    else:
        change = {"control": "shadow_warmth", "value": .35}
    args = {"status": "supported", "changes": [change], "explanation": "Test adjustment."}
    tool = {"name": "update_recipe", "arguments": json.dumps(args)}
    message = {"tool_calls": [{"type": "function", "function": tool}]}
    return httpx.Response(200, json={"choices": [{"message": message, "finish_reason": "tool_calls"}]})


def run(directory):
    chrome = os.getenv("CHROMIUM") or shutil.which("chromium-browser") or shutil.which("chromium")
    if not chrome:
        raise SystemExit("Set CHROMIUM to the browser executable.")
    env = dict(os.environ, CHROMIUM=chrome, SQUID_DATA=directory,
               VITE_API_ORIGIN="http://127.0.0.1:18000", SAMPLE_PNG=str(Path(sys.argv[1]).resolve()))
    write_music(directory + "/tone.wav", 16)
    api = uvicorn.Server(uvicorn.Config(create_app(Path(directory)), host="127.0.0.1",
                                        port=18000, log_level="error"))
    thread = threading.Thread(target=api.run, daemon=True)
    thread.start()
    web = subprocess.Popen(["node", "node_modules/vite/bin/vite.js", "--host", "127.0.0.1",
                            "--port", "5173", "--strictPort"], cwd="frontend", env=env)
    try:
        for _ in range(100):
            if web.poll() is not None or not thread.is_alive():
                raise RuntimeError("Test servers could not start. Check ports 5173 and 18000.")
            if api.started:
                try:
                    if httpx.get("http://127.0.0.1:5173/", timeout=1).is_success:
                        break
                except httpx.HTTPError:
                    pass
            time.sleep(.1)
        else:
            raise TimeoutError("Test servers timed out")
        client = httpx.Client
        with patch("httpx.Client", lambda **kw: client(transport=httpx.MockTransport(completion), **kw)):
            subprocess.run(["node", "frontend/tests/studio.mjs"], env=env, check=True)
    finally:
        web.terminate()
        web.wait()
        api.should_exit = True
        thread.join(timeout=10)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {
        "OPENAI_BASE_URL": "https://gateway.test/v1", "OPENAI_API_KEY": "test-only",
        "OPENAI_MODEL": "test-vision", "ANTHROPIC_API_KEY": "",
    }):
        run(temp)
