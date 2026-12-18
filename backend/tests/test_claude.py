import base64
import json
from collections import deque
from dataclasses import replace
from io import BytesIO

import httpx
import pytest
from PIL import Image

from backend.contracts import Analysis, Frame, Recipe
from backend.intelligence import claude


@pytest.fixture
def photo(tmp_path):
    thumb = tmp_path / "thumb.jpg"
    exif = Image.Exif()
    exif[270] = "private EXIF caption"
    Image.new("RGB", (512, 420), (180, 90, 60)).save(thumb, exif=exif)
    return Frame(
        "private-id", tmp_path / "missing-original.jpg", thumb,
        "2026-12-18T19:41:12", "private-digest", None,
    )


@pytest.fixture
def anthropic(monkeypatch):
    client_type = httpx.Client
    monkeypatch.setenv("ANTHROPIC_API_KEY", "mock-key")
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    monkeypatch.setattr(claude, "_request_times", deque())

    def install(handler):
        requests = []

        def intercept(request):
            requests.append(request)
            return handler(request)

        transport = httpx.MockTransport(intercept)
        monkeypatch.setattr(
            claude.httpx, "Client", lambda **kwargs: client_type(transport=transport, **kwargs),
        )
        return requests

    return install


def tool_input(name, value):
    return {"type": "tool_use", "name": name, "input": value}


def result(name, value):
    return httpx.Response(200, json={
        "stop_reason": "tool_use",
        "content": [tool_input(name, value)],
    })


def describe(request):
    payload = json.loads(request.content)
    blocks = payload["messages"][0]["content"]
    count = sum(block["type"] == "image" for block in blocks)
    return result("describe_photos", {"photos": [
        {
            "number": index,
            "significance": 0.9,
            "moment": f"Audience applause {index}",
            "style": "editorial",
        }
        for index in reversed(range(1, count + 1))
    ]})


def test_analysis_sends_numbered_metadata_free_thumbnails_and_caches_with_consent(
    tmp_path, photo, anthropic,
):
    requests = anthropic(describe)
    frame_count = 29
    frames = [replace(photo, id=f"private-id-{index}") for index in range(frame_count)]
    opts = Analysis(
        allow_ai=True,
        preferences="Prioritize audience reactions",
        style="editorial",
        target_count=5,
    )
    cache = tmp_path / "cache"

    insights, warnings = claude.understand(frames, opts, cache)
    assert not warnings
    assert len(insights) == 12
    assert insights[frames[0].id].moment == "Audience applause 1"
    assert insights[frames[-1].id].moment == "Audience applause 12"
    assert insights[frames[0].id].style == "editorial"
    request, = requests
    assert str(request.url) == "https://api.anthropic.com/v1/messages"
    assert request.headers["x-api-key"] == "mock-key"
    assert request.headers["anthropic-version"] == "2026-10-21"
    assert request.extensions["timeout"]["read"] == 20
    assert request.extensions["timeout"]["connect"] == 5
    payload = json.loads(request.content)
    assert payload["model"] == "claude-haiku-5-5"
    assert payload["max_tokens"] == 1536
    tool, = payload["tools"]
    assert tool["strict"] is True
    assert tool["input_schema"]["additionalProperties"] is False
    blocks = payload["messages"][0]["content"]
    assert json.loads(blocks[0]["text"]) == {
        "preferences": "Prioritize audience reactions",
        "style": "editorial",
        "target_count": 5,
        "project_photo_count": frame_count,
    }
    assert len(request.content) <= 1024 * 1024
    for secret in ("private-id", "private-digest", "2026-12-18", "missing-original"):
        assert secret.encode() not in request.content
    for thumbnail in blocks[2::2]:
        assert thumbnail["source"]["media_type"] == "image/jpeg"
        with Image.open(BytesIO(base64.b64decode(thumbnail["source"]["data"]))) as image:
            assert max(image.size) <= 384
            assert not image.getexif()

    assert claude.understand(frames, opts, cache) == (insights, [])
    assert claude.understand(frames, opts.model_copy(update={"allow_ai": False}), cache) == ({}, [])
    assert len(requests) == 1
    claude.understand(frames, opts.model_copy(update={"preferences": "Center the stage"}), cache)
    claude.understand(frames, opts, tmp_path / "other-project-cache")
    assert len(requests) == 3


def test_analysis_falls_back_when_unconfigured(tmp_path, photo, anthropic, monkeypatch):
    calls = anthropic(describe)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "  ")
    assert not claude.available()

    insights, warnings = claude.understand([photo], Analysis(allow_ai=True), tmp_path)
    assert not insights
    assert "local analysis" in warnings[0]
    assert not calls


def test_analysis_discards_bad_sample_and_does_not_cache_failure(tmp_path, photo, anthropic):
    calls = anthropic(lambda _: result("describe_photos", {"photos": [
        {"number": 2, "significance": 0.5, "moment": "Speaker", "style": None},
    ]}))
    cache = tmp_path / "cache"
    insights, warnings = claude.understand([photo], Analysis(allow_ai=True), cache)
    assert not insights
    assert "local analysis" in warnings[0]
    assert len(calls) == 1
    assert not cache.exists()


def test_instruction_uses_existing_recipe_and_caches_only_with_consent(
    tmp_path, photo, anthropic, monkeypatch,
):
    recipe = Recipe(contrast=1.2)
    edited = recipe.model_copy(update={"warmth": 0.35})
    calls = anthropic(lambda _: result("update_recipe", edited.model_dump()))
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")
    cache = tmp_path / "cache"
    instruction = "Make it a little warmer"

    assert claude.instruct(photo, recipe, instruction, cache, True) == edited
    assert claude.instruct(photo, recipe, instruction, cache, True) == edited
    with pytest.raises(claude.AIUnavailable, match="consent"):
        claude.instruct(photo, recipe, instruction, cache, False)
    request, = calls
    payload = json.loads(request.content)
    assert payload["model"] == "claude-sonnet-5-5"
    assert payload["max_tokens"] == 512
    assert payload["tool_choice"]["type"] == "auto"
    content = payload["messages"][0]["content"]
    assert [block["type"] for block in content] == ["image", "text"]
    assert json.loads(content[1]["text"]) == {
        "instruction": instruction,
        "current_recipe": recipe.model_dump(),
    }


@pytest.mark.parametrize("reply", [
    {"stop_reason": "end_turn", "content": [{"type": "text", "text": '{"warmth": 0.5}'}]},
    {"stop_reason": "tool_use", "content": [tool_input("update_recipe", {"warmth": 0.5})]},
    {"stop_reason": "tool_use", "content": [tool_input("update_recipe", {
        **Recipe().model_dump(), "exposure": 2.1,
    })]},
    {"stop_reason": "tool_use", "content": [tool_input("update_recipe", {
        **Recipe().model_dump(), "contrast": "1.1",
    })]},
    {"stop_reason": "tool_use", "content": [tool_input("unexpected_tool", Recipe().model_dump())]},
    {"stop_reason": "tool_use", "content": [
        tool_input("update_recipe", Recipe().model_dump()),
        tool_input("update_recipe", Recipe().model_dump()),
    ]},
])
def test_invalid_tool_reply_cannot_apply_a_recipe(tmp_path, photo, anthropic, reply):
    calls = anthropic(lambda _: httpx.Response(200, json=reply))
    cache = tmp_path / "cache"
    with pytest.raises(claude.AIUnavailable, match="valid result"):
        claude.instruct(photo, Recipe(), "Warm it up", cache, True)
    assert len(calls) == 1
    assert not cache.exists()


def test_timeout_does_not_retry_and_analysis_falls_back(tmp_path, photo, anthropic):
    def timeout(request):
        raise httpx.ReadTimeout("private API error", request=request)

    calls = anthropic(timeout)
    insights, warnings = claude.understand([photo], Analysis(allow_ai=True), tmp_path)
    assert not insights
    assert "local analysis" in warnings[0]
    with pytest.raises(claude.AIUnavailable, match="timed out"):
        claude.instruct(photo, Recipe(), "Warm it up", tmp_path, True)
    assert len(calls) == 2


def test_uncached_analysis_and_instructions_share_the_request_budget(
    tmp_path, photo, anthropic, monkeypatch,
):
    calls = anthropic(describe)
    monkeypatch.setattr(claude, "_REQUESTS_PER_MINUTE", 1)
    monkeypatch.setattr(claude, "monotonic", lambda: 10)
    opts = Analysis(allow_ai=True)

    assert claude.understand([photo], opts, tmp_path)[0]
    assert claude.understand([photo], opts, tmp_path)[0]
    with pytest.raises(claude.AIUnavailable, match="request limit"):
        claude.instruct(photo, Recipe(), "Warm it up", tmp_path, True)
    assert len(calls) == 1

    monkeypatch.setattr(claude, "monotonic", lambda: 70)
    new_calls = anthropic(lambda _: result("update_recipe", Recipe().model_dump()))
    assert claude.instruct(photo, Recipe(), "Warm it up", tmp_path, True) == Recipe()
    assert len(new_calls) == 1
