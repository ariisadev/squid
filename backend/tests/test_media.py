import io
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from backend.contracts import Frame, Recipe
from backend.processing import media


def _frame(path: Path) -> Frame:
    return Frame(path.stem, path, path, None, "test-digest", None)


@pytest.fixture()
def photo(tmp_path: Path) -> Path:
    original = tmp_path / "source.jpg"
    image = Image.new("RGB", (192, 128), (185, 87, 66))
    ImageDraw.Draw(image).rectangle((96, 0, 192, 128), fill=(24, 108, 163))
    metadata = Image.Exif()
    metadata[274] = 6
    metadata[305] = "private camera software"
    metadata[34853] = {1: "N", 2: (48.0, 12.0, 0.0), 3: "E", 4: (16.0, 22.0, 0.0)}
    image.save(original, exif=metadata, comment=b"private comment")
    return original


def test_render_full_resolution_applies_orientation_and_strips_metadata(photo: Path):
    original_bytes = photo.read_bytes()
    source = Image.open(io.BytesIO(original_bytes))
    assert source.getexif().get_ifd(34853)[1] == "N"
    rendered = media.render(photo, Recipe())
    assert rendered == media.render(photo, None)
    with Image.open(io.BytesIO(rendered)) as image:
        assert image.size == (128, 192)
        assert image.getpixel((64, 20))[0] > image.getpixel((64, 150))[0]
        assert not image.getexif()
        assert "comment" not in image.info
        assert "icc_profile" not in image.info
    with Image.open(io.BytesIO(media.render(photo, None, max_side=48))) as image:
        assert image.size == (32, 48)
    assert photo.read_bytes() == original_bytes


def test_styles_render_distinctly_and_monochrome_is_neutral_color(photo: Path):
    styles = ("natural", "cinematic", "vibrant", "editorial", "monochrome")
    rendered = {style: media.render(photo, Recipe(style=style)) for style in styles}
    assert len(set(rendered.values())) == len(styles)
    with Image.open(io.BytesIO(rendered["monochrome"])) as image:
        red, green, blue = image.split()
        assert red.tobytes() == green.tobytes() == blue.tobytes()


def test_suggest_revises_preventable_clipping_and_saturation(tmp_path: Path):
    source = tmp_path / "saturated.png"
    Image.new("RGB", (80, 60), (243, 86, 34)).save(source)
    progress = []
    recipe, revisions = media.suggest(
        _frame(source), "vibrant", lambda stage, fraction: progress.append((stage, fraction))
    )
    assert recipe.style == "vibrant"
    assert 1 <= revisions <= 2
    assert {stage for stage, _ in progress} == {"edit", "evaluate", "revise"}
    assert all(0 <= fraction <= 1 for _, fraction in progress)
    image = media._source_rgb(source)
    baseline = media._measure(image)
    initial = media._measure(media._grade(image, Recipe(style="vibrant", exposure=recipe.exposure)))
    revised = media._measure(media._grade(image, recipe))
    assert revised.saturated < initial.saturated
    assert revised.clipped_channels <= baseline.clipped_channels + 0.045


def test_suggest_propagates_callback_cancellation(photo: Path):
    def cancel(stage: str, fraction: float):
        if stage == "evaluate":
            raise InterruptedError("cancelled")

    with pytest.raises(InterruptedError, match="cancelled"):
        media.suggest(_frame(photo), "cinematic", cancel)


@pytest.mark.skipif(not media.video_available(), reason="FFmpeg with libx264 and FFprobe required")
def test_video_preserves_chronology_and_crossfades(tmp_path: Path):
    items = []
    for index, color in enumerate(((200, 30, 30), (30, 30, 200))):
        path = tmp_path / f"{index}.png"
        Image.new("RGB", (160, 90), color).save(path)
        items.append((_frame(path), Recipe()))

    destination = tmp_path / "montage.mp4"
    updates = []
    media.video(items, destination, lambda stage, fraction: updates.append((stage, fraction)))
    ffmpeg = shutil.which("ffmpeg")
    rgb = []
    for timestamp in (1, 15, 29):
        sample = subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", str(timestamp), "-i",
             str(destination), "-frames:v", "1", "-vf", "scale=1:1", "-f", "rawvideo",
             "-pix_fmt", "rgb24", "pipe:1"],
            check=True, capture_output=True, timeout=10,
        )
        rgb.append(tuple(sample.stdout))
    assert rgb[0][0] > 170 and rgb[0][2] < 60
    assert 70 < rgb[1][0] < 160 and 70 < rgb[1][2] < 160
    assert rgb[2][0] < 60 and rgb[2][2] > 170
    assert updates[0] == ("export", 0.0)
    assert updates[-1] == ("export", 1.0)
    assert sorted(updates) == updates


@pytest.mark.skipif(not media.video_available(), reason="FFmpeg with libx264 and FFprobe required")
def test_video_cancels_encoding_without_publishing(photo: Path, tmp_path: Path):
    output = tmp_path / "montage.mp4"
    output.write_bytes(b"existing")

    def cancel(stage: str, fraction: float):
        if stage == "export" and fraction > 0.12:
            raise InterruptedError("cancelled")

    with pytest.raises(InterruptedError, match="cancelled"):
        media.video([(_frame(photo), Recipe())], output, cancel)
    assert output.read_bytes() == b"existing"
    assert not list(tmp_path.glob(".afterflash-video-*"))
