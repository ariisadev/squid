import os
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from backend import movie
from backend.aftermovie.renderer import probe_video
from backend.aftermovie.tests.samples import write_music
from backend.contracts import Export, Frame, Recipe


def _frame(path: Path) -> Frame:
    return Frame(path.stem, path, path, None, "test-digest", None)


@pytest.fixture
def photo(tmp_path):
    real_photo = os.environ.get("AFTERFLASH_TEST_PHOTO")
    if real_photo:
        return Path(real_photo)
    original = tmp_path / "source.png"
    image = Image.new("RGB", (900, 600), "#d8a763")
    ImageDraw.Draw(image).polygon(((0, 600), (350, 50), (690, 600)), fill="#2a6170")
    image.save(original)
    return original


def test_stages_selected_edits_once_in_order(tmp_path, monkeypatch):
    settings = Export(format="video", duration=60, resolution="1080x1920", fps=24,
                      style="documentary", title="Event", subtitle="A recap", closing="Thanks")
    first, second = tmp_path / "z.png", tmp_path / "a.png"
    edits = [(first, Recipe(exposure=0.25)), (second, Recipe(rotation=90))]
    rendered = []
    monkeypatch.setattr(movie, "find_tool", lambda name: name)
    monkeypatch.setattr(movie, "_run_worker", lambda directory, _progress: movie._worker(directory))

    def render(original, recipe, max_side):
        assert max_side == 3072
        rendered.append((original, recipe))
        return original.name.encode()

    monkeypatch.setattr(movie.media, "render", render)

    def generate(images, output, duration, resolution, fps, **options):
        options.update(duration=duration, resolution=resolution, fps=fps)
        assert options["colour_grade"] is False
        assert [Path(path).read_bytes() for path in images] == [b"z.png", b"a.png"]
        assert {k: options[k] for k in ("duration", "resolution", "fps", "style", "title", "subtitle", "closing")} == {
            "duration": 60, "resolution": "1080x1920", "fps": 24, "style": "documentary",
            "title": "Event", "subtitle": "A recap", "closing": "Thanks",
        }
        assert options["music_path"] == str(tmp_path / "music.wav")
        Path(output).write_bytes(b"video")
        return {"success": True, "warnings": ["test warning"]}

    monkeypatch.setattr(movie.media, "video_available", lambda: True)
    monkeypatch.setattr(movie.media, "generate_aftermovie", generate)

    def verify(path, ffprobe, received, has_music):
        assert path.read_bytes() == b"video"
        assert ffprobe == "ffprobe" and received == settings and has_music

    monkeypatch.setattr(movie, "_verify", verify)
    output = tmp_path / "output.mp4"
    warnings = movie.render_movie([(_frame(path), recipe) for path, recipe in edits], output,
                                  lambda *_: None, settings, tmp_path / "music.wav")
    assert rendered == edits
    assert warnings == ["test warning"]
    assert output.read_bytes() == b"video"
    assert list(tmp_path.iterdir()) == [output]


def test_renderer_failure_discards_unverified_draft(photo, tmp_path, monkeypatch):
    monkeypatch.setattr(movie, "find_tool", lambda name: name)
    monkeypatch.setattr(movie, "_run_worker", lambda directory, _progress: movie._worker(directory))

    def fail(_images, output, *_args, **_options):
        Path(output).write_bytes(b"incomplete")
        return {"success": False, "error": "encoding failed"}

    monkeypatch.setattr(movie.media, "video_available", lambda: True)
    monkeypatch.setattr(movie.media, "generate_aftermovie", fail)
    output = tmp_path / "output.mp4"
    with pytest.raises(RuntimeError, match="encoding failed"):
        movie.render_movie([(_frame(photo), Recipe())], output, lambda *_: None,
                           Export(format="video"), None)
    assert not output.exists()
    assert not list(tmp_path.glob(".squid-movie-*"))


def test_availability_rejects_an_executable_that_does_not_probe(tmp_path, monkeypatch):
    ffprobe = tmp_path / "ffprobe"
    ffprobe.write_text("#!/bin/sh\nexit 0\n")
    ffprobe.chmod(0o700)
    monkeypatch.setenv("AFTERMOVIE_FFPROBE", str(ffprobe))
    assert not movie.available()


@pytest.mark.skipif(not movie.available(), reason="FFmpeg with MP4 and AAC support and FFprobe required")
def test_renders_verified_video_with_music(photo, tmp_path):
    output, music = tmp_path / "output.mp4", tmp_path / "sound.wav"
    write_music(str(music), 4, bpm=120)
    settings = Export(format="video", duration=15, resolution="1280x720", fps=24,
                      style="minimal", title="Opening", subtitle="Local footage", closing="Thanks")
    original = photo.read_bytes()
    updates = []

    def progress(stage, fraction):
        assert not output.exists()
        updates.append((stage, fraction))

    warnings = movie.render_movie([(_frame(photo), Recipe(style="vibrant"))], output,
                                  progress, settings, music)
    assert all(isinstance(item, str) for item in warnings)
    facts = probe_video(str(output))
    assert (facts["width"], facts["height"], facts["frame_count"], facts["fps"]) == (1280, 720, 360, "24/1")
    assert facts["video_duration"] == pytest.approx(15, abs=0.01)
    assert facts["audio_codec"] == "aac"
    assert facts["audio_duration"] == pytest.approx(15, abs=0.05)
    assert updates[0] == ("export", 0.0) and updates[-1] == ("export", 1.0)
    assert updates == sorted(updates)
    assert photo.read_bytes() == original
    assert not list(tmp_path.glob(".squid-movie-*"))


@pytest.mark.skipif(not movie.available(), reason="FFmpeg with MP4 and AAC support and FFprobe required")
def test_cancels_during_frame_rendering(photo, tmp_path):
    output = tmp_path / "output.mp4"
    output.write_bytes(b"existing video")

    def cancel(stage, fraction):
        if stage == "export" and 0.3 <= fraction < 0.95:
            raise InterruptedError("cancelled while encoding")

    with pytest.raises(InterruptedError, match="cancelled while encoding"):
        movie.render_movie([(_frame(photo), Recipe())], output, cancel,
                           Export(format="video", duration=15, resolution="1280x720", fps=24), None)
    assert output.read_bytes() == b"existing video"
    assert not list(tmp_path.glob(".squid-movie-*"))
