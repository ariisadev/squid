import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter

from backend.contracts import Crop, Recipe
from backend.processing import media


def _render(path: Path, recipe: Recipe, max_side: int | None = None) -> Image.Image:
    with Image.open(io.BytesIO(media.render(path, recipe, max_side))) as result:
        result.load()
        return result


@pytest.fixture
def swatches(tmp_path: Path) -> Path:
    path = tmp_path / "swatches.png"
    image = Image.new("RGB", (160, 32))
    for column, gray in enumerate((16, 64, 128, 191, 239)):
        image.paste((gray, gray, gray), (column * 32, 0, (column + 1) * 32, 32))
    image.save(path)
    return path


@pytest.mark.parametrize(
    ("control", "target", "unaffected"),
    [
        ("blacks", 0, 3),
        ("shadows", 1, 4),
        ("highlights", 3, 0),
        ("whites", 4, 1),
    ],
)
def test_tonal_controls_are_directional_and_selective(
    swatches: Path, control: str, target: int, unaffected: int
):
    baseline = _render(swatches, Recipe())
    brighter = _render(swatches, Recipe(**{control: 1.0}))
    darker = _render(swatches, Recipe(**{control: -1.0}))
    chosen = (target * 32 + 16, 16)
    other = (unaffected * 32 + 16, 16)
    assert brighter.getpixel(chosen)[0] > baseline.getpixel(chosen)[0] + 8
    assert darker.getpixel(chosen)[0] < baseline.getpixel(chosen)[0] - 8
    assert brighter.getpixel(other) == darker.getpixel(other) == baseline.getpixel(other)


def test_positive_tint_moves_towards_magenta(swatches: Path):
    positive = _render(swatches, Recipe(tint=1))
    negative = _render(swatches, Recipe(tint=-1))
    red, green, blue = positive.getpixel((80, 16))
    assert green + 12 < min(red, blue)
    red, green, blue = negative.getpixel((80, 16))
    assert green - 12 > max(red, blue)


@pytest.mark.parametrize(("control", "target", "unaffected"), [
    ("shadow_warmth", 48, 112),
    ("highlight_warmth", 112, 48),
])
def test_local_warmth_targets_its_tonal_range(
    swatches: Path, control: str, target: int, unaffected: int
):
    warm = _render(swatches, Recipe(**{control: 1.0}))
    cool = _render(swatches, Recipe(**{control: -1.0}))
    warm_red, _, warm_blue = warm.getpixel((target, 16))
    cool_red, _, cool_blue = cool.getpixel((target, 16))
    assert warm_red - warm_blue > 20
    assert cool_blue - cool_red > 20
    gray = cool.getpixel((unaffected, 16))
    assert gray == warm.getpixel((unaffected, 16))
    assert max(gray) == min(gray)


def test_rotation_and_crop_follow_exif_and_preview_retains_crop_detail(tmp_path: Path):
    path = tmp_path / "quadrants.png"
    image = Image.new("RGB", (640, 480), (36, 152, 72))
    image.paste((220, 48, 24), (0, 0, 320, 240))
    exif = Image.Exif()
    exif[274] = 6
    exif[305] = "camera metadata"
    image.save(path, exif=exif)

    clockwise = _render(path, Recipe(rotation=90))
    assert clockwise.size == (640, 480)
    assert clockwise.getpixel((580, 420))[0] > 200
    assert clockwise.getpixel((60, 60))[1] > 135

    crop = Crop(left=0.56, top=0.56, right=0.94, bottom=0.94)
    recipe = Recipe(rotation=90, crop=crop)
    full = _render(path, recipe)
    preview = _render(path, recipe, max_side=100)
    assert full.size == (244, 182)
    assert 97 <= preview.width <= 100
    for result in (full, preview):
        red, green, blue = result.getpixel((result.width // 2, result.height // 2))
        assert red > 200 and green < 63 and blue < 40
        assert not result.getexif()
        assert "icc_profile" not in result.info


@pytest.mark.parametrize("angle", [15, -15])
def test_straightening_direction_has_no_fill_and_crop_is_relative(tmp_path: Path, angle: int):
    path = tmp_path / "stripe.png"
    image = Image.new("RGB", (240, 140), (200, 150, 100))
    ImageDraw.Draw(image).rectangle((118, 0, 122, 139), fill=(20, 70, 220))
    image.save(path)

    full = _render(path, Recipe(straighten=angle))
    pixels = np.asarray(full)
    assert full.width < 240 and full.height < 140
    assert pixels.astype(np.uint16).sum(axis=2).min() > 200
    top = pixels[10, :, 0].argmin()
    bottom = pixels[-11, :, 0].argmin()
    assert (top - bottom) * angle > 100

    crop = Crop(left=0.25, top=0.2, right=0.75, bottom=0.65)
    cropped = _render(path, Recipe(straighten=angle, crop=crop))
    reference = full.crop((
        round(full.width * crop.left), round(full.height * crop.top),
        round(full.width * crop.right), round(full.height * crop.bottom),
    ))
    difference = np.asarray(reference, dtype=np.int16) - np.asarray(cropped, dtype=np.int16)
    assert np.abs(difference).mean() < 2


def test_denoise_reduces_noise_while_preserving_the_edge(tmp_path: Path):
    path = tmp_path / "noise.png"
    rng = np.random.default_rng(42)
    gray = rng.normal(100, 12, (100, 200))
    gray[:, 100:] += 105
    Image.fromarray(gray.clip(0, 255).astype(np.uint8)).convert("RGB").save(path)

    baseline = np.asarray(_render(path, Recipe()), dtype=np.float32)[:, :, 0]
    edited = np.asarray(_render(path, Recipe(denoise=1)), dtype=np.float32)[:, :, 0]
    assert edited[:, :90].std() < 0.6 * baseline[:, :90].std()
    assert edited[:, 100].mean() - edited[:, 99].mean() > 95


def test_sharpness_increases_edge_contrast(tmp_path: Path):
    path = tmp_path / "soft-edge.png"
    image = Image.new("RGB", (200, 100), (85, 85, 85))
    image.paste((175, 175, 175), (100, 0, 200, 100))
    image.filter(ImageFilter.GaussianBlur(1.4)).save(path)

    baseline = np.asarray(_render(path, Recipe()), dtype=np.int16)[50, :, 0]
    edited = np.asarray(_render(path, Recipe(sharpness=1)), dtype=np.int16)[50, :, 0]
    assert np.diff(edited).max() > np.diff(baseline).max() + 6


def test_processing_strips_leave_no_boundaries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    source = tmp_path / "strip-boundaries.png"
    pixels = np.random.default_rng(42).integers(50, 180, (60, 70, 3), dtype=np.uint8)
    Image.fromarray(pixels).save(source)
    recipe = Recipe(style="editorial", exposure=0.25, tint=-0.2, shadows=0.5, denoise=0.85)
    whole = media.render(source, recipe)

    monkeypatch.setattr(media, "_STRIP_PIXELS", 70 * 12)
    assert media.render(source, recipe) == whole
