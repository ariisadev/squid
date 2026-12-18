from dataclasses import replace
from hashlib import sha256

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter

from backend.contracts import Analysis, Frame, Insight
from backend.processing.vision import curate


def _scene(seed: int, background: tuple[int, int, int] = (125, 125, 125)) -> Image.Image:
    rng = np.random.default_rng(seed)
    image = Image.new("RGB", (320, 240), background)
    draw = ImageDraw.Draw(image)
    for _ in range(24):
        x, y = rng.integers((0, 0), (286, 208))
        width, height = rng.integers(10, 87, size=2)
        color = tuple(int(value) for value in rng.integers(35, 223, size=3))
        draw.rectangle((x, y, x + width, y + height), fill=color)
    return image


def _frame(tmp_path, name, image, captured_at=None, override=None, **save_options):
    path = tmp_path / f"{name}.jpg"
    image.save(path, quality=save_options.pop("quality", 95), **save_options)
    return Frame(name, path, path, captured_at, sha256(path.read_bytes()).hexdigest(), override)


def _curate(frames, target=1, **options):
    return curate(frames, Analysis(target_count=target, **options), {}, lambda *_: None)


def test_quality_prefers_sharp_and_exposed(tmp_path):
    image = _scene(10)
    blurry = _frame(tmp_path, "soft", image.filter(ImageFilter.GaussianBlur(radius=6)))
    sharp = _frame(tmp_path, "sharp", image)
    clipped = _frame(tmp_path, "dark", Image.new("RGB", image.size, (3, 5, 6)))
    decisions = _curate([blurry, clipped, sharp])

    assert decisions[sharp.id].recommended
    assert not decisions[blurry.id].recommended
    assert decisions[sharp.id].metrics["sharpness"] > decisions[blurry.id].metrics["sharpness"]
    assert decisions[sharp.id].metrics["quality"] > decisions[clipped.id].metrics["quality"]
    assert decisions[clipped.id].metrics["exposure"] < 0.1


def test_exact_and_reencoded_near_duplicates_have_one_pick(tmp_path):
    image = _scene(21)
    anchor = _frame(tmp_path, "anchor", image, override=True)
    exact = replace(anchor, id="copy", override=None)
    smaller = _frame(tmp_path, "reencoded", image.resize((240, 180)), quality=62)
    other = _frame(tmp_path, "other", _scene(15, (200, 125, 65)))
    decisions = _curate([anchor, exact, smaller, other], target=4)

    assert [decision.group for decision in list(decisions.values())[:3]] == [anchor.id] * 3
    assert decisions[exact.id].reasons == ["Exact duplicate of a selected photo"]
    assert decisions[smaller.id].reasons == ["Near-duplicate of a selected photo"]
    assert decisions[other.id].group == other.id
    assert sum(decision.recommended for decision in decisions.values()) == 2


def test_similar_sequence_uses_capture_time_for_burst(tmp_path):
    image = _scene(30)
    shift = Image.new("RGB", image.size, (125, 125, 125))
    shift.paste(image, (24, 5))
    first = _frame(tmp_path, "one", image, "2026-12-18T19:00:00")
    second = _frame(tmp_path, "two", shift, "2026-12-18T19:00:02")
    later = replace(second, captured_at="2026-12-18T19:00:15")
    unknown = replace(second, captured_at=None)

    assert _curate([first, second])[second.id].group == first.id
    assert _curate([first, later])[later.id].group == later.id
    assert _curate([first, unknown])[unknown.id].group == unknown.id


def test_story_spans_early_and_late_scenes(tmp_path):
    backgrounds = [(150, 100, 54), (40, 100, 140), (70, 160, 90), (143, 52, 94)]
    frames = [
        _frame(tmp_path, f"frame-{index}", _scene(index, backgrounds[index % 4]), f"2026-12-18T19:{index:02d}:00")
        for index in range(12)
    ]
    decisions = _curate(frames, target=3)
    selected = [index for index, frame in enumerate(frames) if decisions[frame.id].recommended]

    assert list(decisions) == [frame.id for frame in frames]
    assert len(selected) == 3
    assert selected[0] <= 3
    assert selected[-1] >= 8
    assert decisions == _curate(frames, target=3)


def test_manual_keeps_survive_target_and_rejected_anchor_can_be_replaced(tmp_path):
    first = _frame(tmp_path, "first", _scene(40), override=True)
    second = replace(first, id="second")
    rejected = _frame(tmp_path, "rejected", _scene(41), override=False)
    alternate = replace(rejected, id="alternate", override=None)
    frames = [first, second, rejected, alternate]

    decisions = _curate(frames)
    assert [decision.recommended for decision in decisions.values()] == [True, True, False, False]
    assert decisions[second.id].reasons == ["Kept manually"]
    assert decisions[rejected.id].reasons == ["Rejected manually"]

    decisions = _curate(frames, target=3)
    assert decisions[alternate.id].recommended
    assert decisions[alternate.id].group == rejected.id


def test_local_preferences_and_opt_in_insight_affect_selection(tmp_path):
    gray = np.asarray(_scene(51).convert("L"), dtype=np.int16)
    warm = Image.fromarray(np.stack([gray + 50, gray, gray - 50], axis=2).clip(0, 255).astype(np.uint8))
    cool = Image.fromarray(np.asarray(warm)[..., ::-1])
    frames = [_frame(tmp_path, "warm", warm), _frame(tmp_path, "cool", cool)]
    insights = {
        "warm": Insight(significance=0.01, moment="Room before the performance"),
        "cool": Insight(significance=0.99, moment="Headliner's entrance"),
    }
    local = curate(frames, Analysis(target_count=1, preferences="Prefer warm tones"), insights, lambda *_: None)
    assert local["warm"].recommended
    assert "Preference match for warm tones" in local["warm"].reasons
    assert insights["warm"].moment not in local["warm"].reasons

    informed = curate(frames, Analysis(target_count=1, allow_ai=True), insights, lambda *_: None)
    assert informed["cool"].recommended
    assert insights["cool"].moment in informed["cool"].reasons
    assert informed["cool"].metrics["significance"] > local["cool"].metrics["significance"]


@pytest.mark.parametrize("cancel_stage", ["analyze", "group", "select"])
def test_progress_is_monotonic_and_propagates_cancellation(tmp_path, cancel_stage):
    class Cancelled(Exception):
        pass

    frame = _frame(tmp_path, "frame", _scene(5))
    calls = []

    def progress(stage, fraction):
        calls.append((stage, fraction))
        if stage == cancel_stage and fraction == 1:
            raise Cancelled

    with pytest.raises(Cancelled):
        curate([frame], Analysis(), {}, progress)

    stages = ["analyze", "group", "select"]
    assert calls == [(stage, fraction) for stage in stages[:stages.index(cancel_stage) + 1] for fraction in (0, 1)]


def test_empty_batch_reports_complete_stages():
    calls = []
    assert curate([], Analysis(), {}, lambda *args: calls.append(args)) == {}
    assert calls == [(stage, fraction) for stage in ("analyze", "group", "select") for fraction in (0, 1)]


def test_semantic_sample_follows_grouping_and_skips_rejected_photos(tmp_path):
    a = _frame(tmp_path, "one", _scene(31))
    b = replace(a, id="twin")
    c = _frame(tmp_path, "declined", _scene(9), override=False)
    calls = []

    def resolve(frames):
        calls.append([f.id for f in frames])
        return {}

    for consent in (False, True):
        curate([a, b, c], Analysis(allow_ai=consent), resolve, lambda *_: None)
    assert calls == [["one"]]
