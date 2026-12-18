import base64
import json
from collections import deque
from dataclasses import replace
from io import BytesIO
from unittest.mock import Mock

import httpx
import pytest
from PIL import Image

from backend.contracts import Analysis, Crop, Frame, Recipe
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
def editable_photo(photo):
    exif = Image.Exif()
    exif[270] = "private original caption"
    Image.new("RGB", (768, 384), (20, 90, 160)).save(photo.original, exif=exif)
    return photo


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


def proposal(changes=None, explanation="Applied the requested adjustment.", status="supported"):
    return {"changes": changes or [], "explanation": explanation, "status": status}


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


def test_proposal_merges_partial_changes_and_caches_a_metadata_free_edited_preview(
    tmp_path, editable_photo, anthropic, monkeypatch,
):
    recipe = Recipe(contrast=1.2, style="monochrome")
    edited = recipe.model_copy(update={"warmth": 0.35})
    explanation = "Warmed the current grade."
    calls = anthropic(lambda _: result("update_recipe", proposal([
        {"control": "warmth", "value": 0.35},
    ], explanation)))
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")
    cache = tmp_path / "cache"
    instruction = "Make it a little warmer"
    history = [
        {"instruction": f"grade {index}", "explanation": "Adjusted the grade", "private": "skip"}
        for index in range(6)
    ]

    for _ in range(2):
        assert claude.propose(
            editable_photo, recipe, instruction, cache, True, history, False,
        ) == (edited, explanation)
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
        "history": [
            {"instruction": f"grade {index}", "explanation": "Adjusted the grade"}
            for index in range(2, 6)
        ],
        "batch": False,
    }
    for secret in ("private-id", "private-digest", "2026-12-18", "missing-original"):
        assert secret.encode() not in request.content
    with Image.open(BytesIO(base64.b64decode(content[0]["source"]["data"]))) as image:
        assert image.size == (384, 192)
        assert not image.getexif()
        red, green, blue = image.getpixel((192, 96))
        assert red == green == blue


def test_proposal_requires_consent_before_reading_key_rendering_or_using_cache(
    tmp_path, photo, monkeypatch,
):
    fake_os = Mock()
    render = Mock()
    request = Mock()
    monkeypatch.setattr(claude, "os", fake_os)
    monkeypatch.setattr(claude.media, "render", render)
    monkeypatch.setattr(claude, "_request_tool", request)

    with pytest.raises(claude.AIUnavailable, match="consent"):
        claude.propose(photo, Recipe(), "Warm it up", tmp_path, False, [], False)
    fake_os.environ.get.assert_not_called()
    render.assert_not_called()
    request.assert_not_called()


@pytest.mark.parametrize("reply", [
    {"stop_reason": "end_turn", "content": [{"type": "text", "text": '{"warmth": 0.5}'}]},
    {"stop_reason": "tool_use", "content": [tool_input("update_recipe", {"warmth": 0.5})]},
    {"stop_reason": "tool_use", "content": [tool_input("unexpected_tool", proposal())]},
    {"stop_reason": "tool_use", "content": [
        tool_input("update_recipe", proposal()),
        tool_input("update_recipe", proposal()),
    ]},
    *[
        {"stop_reason": "tool_use", "content": [tool_input("update_recipe", invalid)]}
        for invalid in (
            proposal([{"control": "exposure", "value": 2.1}]),
            proposal([{"control": "contrast", "value": "1.1"}]),
            proposal([{"control": "warmth", "value": True}]),
            proposal([{"control": "tint", "value": None}]),
            proposal([{"control": "script", "value": 1}]),
            proposal([{"control": "rotation", "value": 45}]),
            proposal([{"control": "crop", "value": {
                "left": 0.8, "top": 0.1, "right": 0.2, "bottom": 0.9,
            }}]),
            proposal([{"control": "warmth", "value": 0.2}, {"control": "warmth", "value": 0.3}]),
            proposal([{"control": "warmth", "value": 0.2}], status="unsupported"),
            proposal(explanation=" " * 3),
            {**proposal(), "code": "open('/tmp/file')"},
        )
    ],
])
def test_invalid_tool_reply_cannot_apply_a_recipe(tmp_path, editable_photo, anthropic, reply):
    calls = anthropic(lambda _: httpx.Response(200, json=reply))
    cache = tmp_path / "cache"
    with pytest.raises(claude.AIUnavailable, match="valid result"):
        claude.instruct(editable_photo, Recipe(), "Warm it up", cache, True)
    assert len(calls) == 1
    assert not cache.exists()


def test_proposal_validates_new_geometry_and_detail_controls(tmp_path, editable_photo, anthropic):
    crop = Crop(left=0.1, top=0.2, right=0.8, bottom=0.9)
    calls = anthropic(lambda _: result("update_recipe", proposal([
        {"control": "crop", "value": crop.model_dump()},
        {"control": "rotation", "value": 90},
        {"control": "straighten", "value": -1.5},
        {"control": "highlights", "value": -0.3},
        {"control": "denoise", "value": 0.4},
    ])))
    recipe, _ = claude.propose(
        editable_photo, Recipe(shadows=0.4), "Reframe and soften noise", tmp_path, True, [], False,
    )
    assert recipe == Recipe(
        crop=crop, rotation=90, straighten=-1.5, highlights=-0.3, denoise=0.4, shadows=0.4,
    )
    assert len(calls) == 1


def test_proposal_can_clear_a_crop(tmp_path, editable_photo, anthropic):
    anthropic(lambda _: result("update_recipe", proposal([{"control": "crop", "value": None}])))
    current = Recipe(warmth=0.15, crop=Crop(left=0.1, top=0.2, right=0.8, bottom=0.9))
    recipe, _ = claude.propose(editable_photo, current, "Clear crop", tmp_path, True, [], False)
    assert recipe == Recipe(warmth=0.15)


def test_batch_proposal_preserves_existing_geometry(tmp_path, editable_photo, anthropic):
    calls = anthropic(lambda _: result("update_recipe", proposal([
        {"control": "shadow_warmth", "value": -0.25},
    ])))
    recipe, _ = claude.propose(
        editable_photo, Recipe(rotation=90), "Cool the shadows", tmp_path, True, [], True,
    )
    assert recipe == Recipe(rotation=90, shadow_warmth=-0.25)
    payload = json.loads(calls[0].content)
    brief = json.loads(payload["messages"][0]["content"][1]["text"])
    assert brief["batch"] is True


@pytest.mark.parametrize(("control", "value"), [
    ("rotation", 90), ("straighten", 3), ("crop", None), ("sharpness", 0.5), ("denoise", 0.5),
])
def test_batch_rejects_photo_specific_controls(
    tmp_path, editable_photo, anthropic, control, value,
):
    anthropic(lambda _: result("update_recipe", proposal([{"control": control, "value": value}])))
    cache = tmp_path / "cache"
    with pytest.raises(claude.UnsupportedEdit, match="tonal and color"):
        claude.propose(editable_photo, Recipe(), "Adjust the batch", cache, True, [], True)
    assert not cache.exists()


def test_unsupported_edit_has_fixed_client_safe_message(tmp_path, editable_photo, anthropic):
    calls = anthropic(lambda _: result(
        "update_recipe", proposal(status="unsupported", explanation="Private response detail"),
    ))
    for _ in range(2):
        with pytest.raises(claude.UnsupportedEdit, match="available tone, color, detail"):
            claude.propose(
                editable_photo, Recipe(), "Remove a background object", tmp_path, True, [], False,
            )
    assert len(calls) == 1


def test_timeout_does_not_retry_and_analysis_falls_back(tmp_path, editable_photo, anthropic):
    def timeout(request):
        raise httpx.ReadTimeout("private API error", request=request)

    calls = anthropic(timeout)
    insights, warnings = claude.understand([editable_photo], Analysis(allow_ai=True), tmp_path)
    assert not insights
    assert "local analysis" in warnings[0]
    with pytest.raises(claude.AIUnavailable, match="timed out"):
        claude.instruct(editable_photo, Recipe(), "Warm it up", tmp_path, True)
    assert len(calls) == 2


def test_uncached_analysis_and_instructions_share_the_request_budget(
    tmp_path, editable_photo, anthropic, monkeypatch,
):
    calls = anthropic(describe)
    monkeypatch.setattr(claude, "_REQUESTS_PER_MINUTE", 1)
    monkeypatch.setattr(claude, "monotonic", lambda: 10)
    opts = Analysis(allow_ai=True)

    assert claude.understand([editable_photo], opts, tmp_path)[0]
    assert claude.understand([editable_photo], opts, tmp_path)[0]
    with pytest.raises(claude.AIUnavailable, match="request limit"):
        claude.instruct(editable_photo, Recipe(), "Warm it up", tmp_path, True)
    assert len(calls) == 1

    monkeypatch.setattr(claude, "monotonic", lambda: 70)
    new_calls = anthropic(lambda _: result("update_recipe", proposal()))
    assert claude.instruct(editable_photo, Recipe(), "Warm it up", tmp_path, True) == Recipe()
    assert len(new_calls) == 1


def test_compatible_vision_and_edit(tmp_path, editable_photo, anthropic, monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "https://gateway.test/v1/")
    monkeypatch.setenv("OPENAI_API_KEY", "event-key")
    monkeypatch.setenv("OPENAI_MODEL", "test-vision")
    assert claude.available() and claude.provider() == "gateway.test"

    def handler(req):
        assert str(req.url) == "https://gateway.test/v1/chat/completions"
        assert req.headers["authorization"] == "Bearer event-key"
        assert "x-api-key" not in req.headers
        data = json.loads(req.content)
        assert data["model"] == "test-vision"
        assert "event-key" not in req.content.decode()
        assert any(block.get("image_url", {}).get("url", "").startswith("data:image/jpeg;base64,")
                   for block in data["messages"][1]["content"])
        name = data["tool_choice"]["function"]["name"]
        args = ({"photos": [{"number": 1, "moment": "Sunset", "significance": .8, "style": None}]}
                if name == "describe_photos" else proposal([{"control": "highlights", "value": -.4}]))
        call = {"type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
        return httpx.Response(200, json={"choices": [
            {"message": {"tool_calls": [call]}, "finish_reason": "tool_calls"}]})

    calls = anthropic(handler)
    result, warnings = claude.understand([editable_photo], Analysis(allow_ai=True), tmp_path)
    assert not warnings and result[editable_photo.id].moment == "Sunset"
    assert claude.instruct(editable_photo, Recipe(), "Recover", tmp_path, True).highlights == -.4
    monkeypatch.setenv("OPENAI_BASE_URL", "http://insecure.test")
    assert not claude.available()
    assert len(calls) == 2


def test_astra_responses_analysis_and_edit(tmp_path, editable_photo, anthropic, monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-6.3-astra")
    monkeypatch.setenv("OPENAI_API_KEY", "mock-astra")

    def handler(req):
        assert str(req.url) == "https://api.openai.com/v1/responses"
        assert req.headers["authorization"] == "Bearer mock-astra"
        body = json.loads(req.content)
        assert not body["store"] and not body["parallel_tool_calls"]
        assert body["reasoning"] == {"effort": "low"}
        assert any(p["type"] == "input_image" and p["image_url"].startswith("data:image/jpeg;")
                   for p in body["input"][0]["content"])
        name = body["tool_choice"]["name"]
        assert name == body["tools"][0]["name"]
        args = ({"photos": [{"number": 1, "moment": "Sky", "significance": .8, "style": "natural"}]}
                if name == "describe_photos" else proposal([{"control": "shadows", "value": .3}]))
        call = {"type": "function_call", "name": name, "arguments": json.dumps(args)}
        return httpx.Response(200, json={"status": "completed", "output": [{"type": "reasoning"}, call]})

    calls = anthropic(handler)
    result, warnings = claude.understand([editable_photo], Analysis(allow_ai=True), tmp_path)
    assert not warnings and result[editable_photo.id].moment == "Sky"
    assert claude.instruct(editable_photo, Recipe(), "Lift shadows", tmp_path, True).shadows == .3
    assert len(calls) == 2
    for reply in [{"status": "incomplete", "output": []}, {"status": "completed", "output": []}]:
        with pytest.raises(ValueError):
            claude.compatible.unpack(reply, "update_recipe")
