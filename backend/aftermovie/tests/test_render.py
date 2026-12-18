"""End-to-end renders, checked with FFprobe and a full decode."""

import os
import subprocess

import numpy as np
import pytest

from .. import audio
from .. import renderer
from ..renderer import find_tool, generate_aftermovie, probe_video
from .samples import write_music, write_photos

pytestmark = pytest.mark.skipif(not (find_tool("ffmpeg") and find_tool("ffprobe")),
                                reason="ffmpeg and ffprobe are required")

SHAPES = [(900, 600), (600, 900), (800, 600), (960, 540), (700, 700), (1200, 500)]


@pytest.fixture(scope="module")
def photos(tmp_path_factory):
    return write_photos(str(tmp_path_factory.mktemp("photos")), SHAPES)


def fully_decodes(path):
    done = subprocess.run([find_tool("ffmpeg"), "-v", "error", "-xerror", "-i", path, "-f", "null", "-"],
                          capture_output=True)
    return done.returncode == 0 and not done.stderr


def loudness(path, seconds):
    return audio.measure_loudness(find_tool("ffmpeg"), path, seconds)["input_i"]


@pytest.mark.parametrize("resolution", ["1920x1080", "1080x1920", "1080x1080"])
def test_presets(photos, tmp_path, resolution):
    out = str(tmp_path / "film.mp4")
    result = generate_aftermovie(photos, out, 5, resolution, 24, title="Opening", closing="Thanks")
    assert result["success"], result["error"]
    facts = probe_video(out)
    assert f"{facts['width']}x{facts['height']}" == resolution
    assert facts["fps"] == "24/1" and facts["frame_count"] == result["frame_count"] == 120
    assert facts["video_duration"] == pytest.approx(5, abs=0.01)
    assert facts["pixel_format"] == "yuv420p" and facts["audio_codec"] is None
    assert fully_decodes(out)
    assert os.listdir(tmp_path) == ["film.mp4"]  # temporary files are gone


@pytest.mark.parametrize("duration", [15, 30, 60])
def test_durations(photos, tmp_path, duration):
    out = str(tmp_path / "film.mp4")
    result = generate_aftermovie(photos, out, duration, "426x240", 30)
    assert result["success"], result["error"]
    facts = probe_video(out)
    assert facts["frame_count"] == duration * 30
    assert facts["video_duration"] == pytest.approx(duration, abs=0.01)


@pytest.mark.parametrize("style", ["cinematic", "energetic", "minimal", "documentary"])
def test_music_is_synchronised_and_normalised(photos, tmp_path, style):
    music, out = str(tmp_path / "music.wav"), str(tmp_path / "film.mp4")
    write_music(music, 8, 120)  # shorter than the film, so it must loop
    result = generate_aftermovie(photos, out, 15, "426x240", 30, music, style)
    assert result["success"], result["error"]
    facts = probe_video(out)
    assert facts["audio_codec"] == "aac"
    assert abs(facts["audio_start"] - facts["video_start"]) < 0.03
    assert facts["audio_duration"] == pytest.approx(15, abs=0.05)
    # Compare the edit against beats heard in the finished file.
    heard = audio.detect_beats(audio.decode(find_tool("ffmpeg"), out, 15))
    late = [min(abs(cut - beat) for beat in heard.times) for cut in result["cut_times"]]
    assert np.median(late) < 0.04
    assert loudness(out, 15) == pytest.approx(audio.TARGET_LUFS, abs=1)


def test_fades_to_black_at_both_ends(photos, tmp_path):
    out = str(tmp_path / "film.mp4")
    assert generate_aftermovie(photos, out, 5, "426x240", 24)["success"]
    raw = subprocess.run([find_tool("ffmpeg"), "-v", "error", "-i", out, "-f", "rawvideo",
                          "-pix_fmt", "gray", "-"], capture_output=True).stdout
    frames = np.frombuffer(raw, np.uint8).reshape(120, -1).mean(axis=1)
    assert frames[0] < 3 and frames[-1] < 3 and frames[60] > 20


def test_damaged_photos_are_skipped_and_originals_untouched(photos, tmp_path):
    bad = tmp_path / "bad.jpg"
    bad.write_bytes(b"not a photo")
    before = [open(p, "rb").read() for p in photos]
    steps = []
    result = generate_aftermovie([photos[0], str(bad), "/missing.jpg", *photos[1:]],
                                 str(tmp_path / "film.mp4"), 5, "426x240", 24,
                                 progress_callback=lambda f, s: steps.append(f))
    assert result["success"] and len(result["skipped_images"]) == 2
    assert steps == sorted(steps) and steps[-1] == 1.0
    assert before == [open(p, "rb").read() for p in photos]


def test_failures_leave_nothing_behind(photos, tmp_path):
    bad = tmp_path / "bad.mp3"
    bad.write_bytes(b"not music" * 100)
    out = tmp_path / "out" / "film.mp4"
    result = generate_aftermovie(photos, str(out), 5, "426x240", 24, str(bad))
    assert not result["success"] and "music" in result["error"]
    result = generate_aftermovie([str(bad)], str(out), 5)
    assert not result["success"] and "photographs" in result["error"]
    assert not out.exists()


class Stop(BrokenPipeError):
    """Deliberately a type the encoder also handles: it must still get out."""


@pytest.mark.parametrize("moment", [0.0, 0.03, 0.06, 0.1, 0.5, 0.96, 0.98, 1.0])
def test_callback_can_cancel_at_any_point(photos, tmp_path, monkeypatch, moment):
    music, out = str(tmp_path / "music.wav"), tmp_path / "film.mp4"
    write_music(music, 6, 120)
    out.write_bytes(b"previous film")
    started = []
    popen = subprocess.Popen

    def recording(*args, **kwargs):
        started.append(popen(*args, **kwargs))
        return started[-1]

    monkeypatch.setattr(renderer.subprocess, "Popen", recording)
    error = Stop("cancelled")

    def cancel(fraction, stage):
        if fraction >= moment:
            raise error

    with pytest.raises(Stop) as caught:
        generate_aftermovie(photos, str(out), 5, "426x240", 24, music, progress_callback=cancel)
    assert caught.value is error
    assert out.read_bytes() == b"previous film"
    assert sorted(os.listdir(tmp_path)) == ["film.mp4", "music.wav"]
    assert all(process.poll() is not None for process in started)


def test_stuck_encoder_is_stopped(tmp_path):
    frames = (np.zeros((240, 426, 3), np.uint8) for _ in range(100))
    with pytest.raises(renderer.AftermovieError, match="time limit"):
        renderer.encode(["sleep", "60"], frames, 100, str(tmp_path / "log"), lambda *_: None, 0.5)


def test_edited_photos_keep_their_colours(tmp_path):
    from PIL import Image
    Image.new("RGB", (640, 360), (170, 90, 60)).save(tmp_path / "flat.png")
    out = str(tmp_path / "film.mp4")
    assert generate_aftermovie([str(tmp_path / "flat.png")], out, 5, "640x360", 24,
                               colour_grade=False)["success"]
    raw = subprocess.run([find_tool("ffmpeg"), "-v", "error", "-ss", "2", "-i", out, "-frames:v", "1",
                          "-vf", "scale=in_color_matrix=bt709:out_range=pc,format=rgb24",
                          "-f", "rawvideo", "-"], capture_output=True).stdout
    centre = np.frombuffer(raw, np.uint8).reshape(360, 640, 3)[180, 320]
    assert np.abs(centre.astype(int) - (170, 90, 60)).max() <= 4
