"""Everything that can be checked without FFmpeg."""

import os
import random

import cv2
import numpy as np
import pytest
from PIL import Image

from .. import audio, renderer
from ..cli import collect
from ..motion import PhotoShot, fit_photo, load_photo, plan_move
from ..styles import STYLES
from ..transitions import TRANSITIONS, weighted_choice_without_pattern
from .samples import write_music


def read_wav(path):
    import wave
    with wave.open(str(path)) as f:
        data = np.frombuffer(f.readframes(f.getnframes()), "<i2") / 32768
        rate = f.getframerate()
    times = np.arange(0, len(data) / rate, 1 / audio.SAMPLE_RATE)
    return np.interp(times, np.arange(len(data)) / rate, data).astype(np.float32)


@pytest.mark.parametrize("bpm", [84, 100, 128])
def test_beats_match_known_music(tmp_path, bpm):
    truth = np.array(write_music(str(tmp_path / "m.wav"), 30, bpm))
    track = audio.detect_beats(read_wav(tmp_path / "m.wav"))
    assert track.reliable
    assert track.bpm == pytest.approx(bpm, rel=0.02)
    errors = [np.abs(truth - t).min() for t in track.times[1:-1]]
    assert max(errors) < 0.035


def test_no_beat_in_noise_or_silence():
    noise = np.random.default_rng(0).normal(0, 0.2, audio.SAMPLE_RATE * 20).astype(np.float32)
    assert not audio.detect_beats(noise).reliable
    assert not audio.detect_beats(np.zeros(audio.SAMPLE_RATE * 20, np.float32)).reliable


@pytest.mark.parametrize("style", STYLES.values(), ids=lambda s: s.name)
@pytest.mark.parametrize("count", [1, 2, 7, 12, 200])
@pytest.mark.parametrize("duration", [5, 15, 30, 60])
@pytest.mark.parametrize("cards", [False, True])
@pytest.mark.parametrize("with_beats", [False, True])
def test_plan_is_consistent(style, count, duration, cards, with_beats):
    times = list(np.arange(0.1, duration, 0.6))
    beats = audio.BeatTrack(100, times, [1.0, 0.5] * (len(times) // 2) + [1.0] * (len(times) % 2)) \
        if with_beats else audio.BeatTrack()
    plan = renderer.build_plan(count, duration, 30, style, random.Random(1), cards, cards, beats)
    assert plan.frames == duration * 30
    assert plan.segments[0].start == 0 and plan.segments[-1].end == plan.frames
    for change, following in zip(plan.transitions, plan.transitions[1:]):
        assert change.start < change.end <= following.start
    if plan.transitions:
        assert plan.transitions[0].start > 0 and plan.transitions[-1].end < plan.frames
    if with_beats:
        on_beat = sum(min(abs(c - t) for t in times) <= 1 / 30 for c in plan.cuts)
        assert on_beat >= plan.on_beat >= 0.7 * len(plan.cuts)
    photos = [s.photo for s in plan.segments if s.kind == "photo"]
    if count > len(photos):
        assert photos == sorted(set(photos))
    else:
        assert set(photos) == set(range(count))


def test_transitions_never_fall_into_a_pattern():
    for style in STYLES.values():
        rng, history = random.Random(3), []
        for _ in range(300):
            history.append(weighted_choice_without_pattern(style.transitions, history, rng))
        assert all(a != b for a, b in zip(history, history[1:]))
        assert not any(history[i:i + 2] == history[i + 2:i + 4] for i in range(297))


@pytest.mark.parametrize("name", TRANSITIONS)
@pytest.mark.parametrize("direction", [1, -1])
def test_transition_endpoints(name, direction):
    a = cv2.GaussianBlur(np.random.default_rng(1).integers(0, 255, (270, 480, 3), np.uint8), (0, 0), 9)
    b = cv2.flip(255 - a, 1)
    change = TRANSITIONS[name]
    for p, target in ((0.005, a), (0.995, b)):
        out = change(a, b, p, direction)
        assert out.shape == a.shape and out.dtype == np.uint8
        assert np.abs(out.astype(int) - target).mean() < 5


@pytest.mark.parametrize("frame", [(1920, 1080), (1080, 1920), (1080, 1080)])
@pytest.mark.parametrize("photo", [(3000, 2000), (2000, 3000), (2000, 2000), (4000, 1200), (1000, 4000)])
def test_framing_keeps_ratio_and_most_of_the_photo(frame, photo):
    layout = fit_photo(*photo, *frame)
    assert layout.width / layout.height == pytest.approx(photo[0] / photo[1])
    visible = min(1, frame[0] / layout.width) * min(1, frame[1] / layout.height)
    assert visible >= 0.71


@pytest.mark.parametrize("name", ["push_in", "pull_out", "pan_left", "pan_right",
                                  "tilt_up", "tilt_down", "drift"])
def test_camera_never_shows_an_edge_and_moves_smoothly(name):
    size = (480, 270)
    photo = np.full((400, 600, 3), 200, np.uint8)
    layout = fit_photo(600, 400, *size)
    move = plan_move(name, layout, *size, 3.0, STYLES["cinematic"], random.Random(0))
    shot = PhotoShot(photo, layout, move, size)
    for p in (0, 0.3, 1):
        assert shot.render(p).min() >= 199
    poses = [move.at(i / 90) for i in range(91)]
    for attribute in ("zoom", "x", "y"):
        steps = np.diff([getattr(p, attribute) for p in poses])
        assert (steps >= -1e-9).all() or (steps <= 1e-9).all()  # never reverses
        assert np.abs(np.diff(steps)).max() < 0.002  # never jerks


def test_load_photo_honours_exif_rotation_and_rejects_damage(tmp_path):
    exif = Image.Exif()
    exif[0x0112] = 6
    good = tmp_path / "rotated.jpg"
    Image.fromarray(np.random.default_rng(0).integers(0, 255, (200, 300, 3), np.uint8)).save(good, exif=exif)
    assert load_photo(str(good), 1000).shape == (300, 200, 3)
    damaged = tmp_path / "truncated.jpg"
    damaged.write_bytes(good.read_bytes()[:9000])
    with pytest.raises(Exception):
        load_photo(str(damaged), 1000)


def test_collect_sorts_naturally(tmp_path):
    for name in ("10.jpg", "2.jpg", "a.png", "notes.txt", ".hidden.jpg"):
        (tmp_path / name).touch()
    assert [os.path.basename(p) for p in collect([str(tmp_path)])] == ["2.jpg", "10.jpg", "a.png"]


@pytest.mark.parametrize("change, message", [
    ({"images": []}, "non-empty"), ({"images": "a.jpg"}, "non-empty"), ({"images": [3]}, "paths"),
    ({"duration": 0}, "duration"), ({"duration": True}, "duration"), ({"fps": 500}, "fps"),
    ({"resolution": "big"}, "resolution"), ({"resolution": "1921x1080"}, "even"),
    ({"style": "noir"}, "style"), ({"music_path": "/missing.mp3"}, "music"),
    ({"output_path": "x.avi"}, ".mp4"), ({"subtitle": "only"}, "title"),
])
def test_invalid_input_is_reported_not_raised(tmp_path, change, message):
    call = {"images": ["a.jpg"], "output_path": str(tmp_path / "o.mp4"), **change}
    result = renderer.generate_aftermovie(**call)
    assert result["success"] is False and message in result["error"]
    assert {"output_path", "duration", "frame_count", "resolution", "processing_time"} <= set(result)


def test_refuses_to_overwrite_an_original(tmp_path):
    original = tmp_path / "photo.mp4"  # misnamed on purpose
    original.write_bytes(b"precious")
    os.link(original, tmp_path / "alias.mp4")
    result = renderer.generate_aftermovie([str(original)], str(tmp_path / "alias.mp4"))
    assert "overwrite" in result["error"] and original.read_bytes() == b"precious"
