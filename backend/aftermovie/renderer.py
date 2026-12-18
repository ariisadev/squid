"""Plan the film, render its frames and encode them with FFmpeg."""

from __future__ import annotations

import json
import logging
import math
import os
import random
import re
import shutil
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace

import cv2
import numpy as np

from . import audio
from .motion import PhotoShot, fit_photo, grade, load_photo, move_weights, plan_move
from .styles import STYLES, Style
from .titles import CardShot, missing_characters
from .transitions import TRANSITIONS, smoothstep, weighted_choice_without_pattern

log = logging.getLogger(__name__)

RESOLUTION_PRESETS = {
    "landscape": "1920x1080",
    "vertical": "1080x1920",
    "square": "1080x1080",
}
MIN_DURATION, MAX_DURATION = 5, 300
MIN_FPS, MAX_FPS = 12, 60


class AftermovieError(RuntimeError):
    """A problem worth reporting to the caller in plain words."""


# --------------------------------------------------------------------- inputs

def parse_resolution(value: str) -> tuple[int, int]:
    text = RESOLUTION_PRESETS.get(str(value).lower(), str(value).lower())
    match = re.fullmatch(r"(\d{3,4})x(\d{3,4})", text)
    if not match:
        raise AftermovieError(f"invalid resolution {value!r}; use WIDTHxHEIGHT or one of "
                              + ", ".join(RESOLUTION_PRESETS))
    width, height = int(match[1]), int(match[2])
    if width % 2 or height % 2 or not (240 <= width <= 3840 and 240 <= height <= 3840):
        raise AftermovieError("resolution must be even and between 240 and 3840 pixels per side")
    return width, height


def _integer(name: str, value, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise AftermovieError(f"{name} must be a whole number from {low} to {high}")
    return value


def _same_file(a: str, b: str) -> bool:
    if os.path.realpath(a) == os.path.realpath(b):
        return True
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _check_output(path, sources: list[str]) -> str:
    if not isinstance(path, (str, os.PathLike)) or not os.fspath(path):
        raise AftermovieError("output_path is required")
    path = os.path.abspath(path)
    if not path.lower().endswith(".mp4"):
        raise AftermovieError("output_path must end in .mp4")
    if os.path.isdir(path):
        raise AftermovieError("output_path is a directory")
    if any(_same_file(path, source) for source in sources):
        raise AftermovieError("output_path would overwrite one of the input files")
    return path


def find_tool(name: str) -> str | None:
    """Locate ffmpeg/ffprobe: AFTERMOVIE_FFMPEG / AFTERMOVIE_FFPROBE, then PATH."""
    return shutil.which(os.environ.get(f"AFTERMOVIE_{name.upper()}") or name)


def _probe_photo(path: str, max_side: int) -> tuple[int, int]:
    photo = load_photo(path, max_side)
    return photo.shape[1], photo.shape[0]


def check_photos(paths: list[str], max_side: int, progress) -> tuple[list, list[dict]]:
    """Fully decode every photo, separating usable ones from damaged ones."""
    good, skipped = [], []
    with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
        jobs = [pool.submit(_probe_photo, path, max_side) for path in paths]
        try:
            for index, (path, job) in enumerate(zip(paths, jobs)):
                try:
                    good.append((path, job.result()))
                except Exception as exc:  # decoders raise many types on bad data
                    log.warning("skipping %s: %s", path, exc)
                    skipped.append({"path": path, "reason": str(exc) or type(exc).__name__})
                progress(0.05 * (index + 1) / len(paths), "Checking photographs")
        finally:
            for job in jobs:  # when cancelled, do not decode the rest first
                job.cancel()
    return good, skipped


# ------------------------------------------------------------------- planning

@dataclass
class Segment:
    kind: str  # "title", "photo" or "closing"
    photo: int  # index into the usable photos
    start: int = 0  # visible frame range, including transition overlap
    end: int = 0


@dataclass
class Transition:
    name: str
    start: int
    end: int
    direction: int


@dataclass
class Plan:
    segments: list[Segment]
    transitions: list[Transition]  # transitions[i] joins segments i and i+1
    cuts: list[float]  # centre of each transition, in seconds
    on_beat: int
    frames: int


def _card_seconds(duration: int) -> float:
    return min(3.2, max(2.0, duration * 0.15))


def _most_photos(seconds: float, style: Style) -> int:
    return max(1, int(seconds / style.min_shot))


def choose_photos(count: int, seconds: float, style: Style) -> list[int]:
    """Decide which photos appear for the time available, never out of order.

    Too many: sample evenly, keeping the first and last. Too few: give each
    several consecutive shots, with different camera moves, rather than hold
    one for an uncomfortably long time.
    """
    most = _most_photos(seconds, style)
    if count > most:
        if most == 1:
            return [0]
        return [round(i * (count - 1) / (most - 1)) for i in range(most)]
    passes = math.ceil(seconds / (count * style.max_shot))
    if passes == 1:
        return list(range(count))
    wanted = max(count, min(round(seconds / style.ideal_shot), count * passes))
    return [i * count // wanted for i in range(wanted)]


def build_plan(count: int, duration: int, fps: int, style: Style, rng: random.Random,
               has_title: bool, has_closing: bool, beats: audio.BeatTrack) -> Plan:
    card = _card_seconds(duration)
    cards = (has_title + has_closing) * card
    order = choose_photos(count, duration - cards, style)

    weights = [1 + rng.uniform(-style.rhythm, style.rhythm) for _ in order]
    unit = (duration - cards) / sum(weights)
    lengths = [w * unit for w in weights]
    segments = [Segment("photo", i) for i in order]
    if has_title:
        segments.insert(0, Segment("title", order[0]))
        lengths.insert(0, card)
    if has_closing:
        segments.append(Segment("closing", order[-1]))
        lengths.append(card)

    bounds = [0.0]
    for length in lengths:
        bounds.append(bounds[-1] + length)
    bounds[-1] = float(duration)
    on_beat = 0
    if beats.reliable and len(segments) > 1:
        average = duration / len(segments)
        min_gap = min(style.min_shot, min(lengths)) * 0.75
        window = min(0.45 * average, max(0.3, 60 / beats.bpm))
        bounds, on_beat = audio.snap_to_beats(bounds, beats, min_gap, window)

    frames = duration * fps
    cuts = [round(b * fps) for b in bounds]
    transitions: list[Transition] = []
    history: list[str] = []
    for i in range(len(segments) - 1):
        shortest = min(cuts[i + 1] - cuts[i], cuts[i + 2] - cuts[i + 1])
        half = max(1, round(min(style.transition * fps, shortest * 0.6) / 2))
        if segments[i].kind == "title":
            name = "focus_dissolve"  # the blurred card resolves into its photo
        elif segments[i + 1].kind == "closing":
            name = "crossfade"
        else:
            name = weighted_choice_without_pattern(style.transitions, history, rng)
        history.append(name)
        transitions.append(Transition(name, cuts[i + 1] - half, cuts[i + 1] + half,
                                      1 if len(history) % 2 else -1))
    for i, segment in enumerate(segments):
        segment.start = transitions[i - 1].start if i else 0
        segment.end = transitions[i].end if i < len(transitions) else frames
    return Plan(segments, transitions, [c / fps for c in cuts[1:-1]], on_beat, frames)


# ------------------------------------------------------------------ rendering

class FilmRenderer:
    """Produces the film's frames in order, keeping at most two shots in memory."""

    def __init__(self, plan: Plan, photos: list, size: tuple[int, int], fps: int, style: Style,
                 rng: random.Random, texts: dict, font_path: str | None, max_side: int):
        self.plan, self.photos, self.size, self.fps, self.style = plan, photos, size, fps, style
        self.texts, self.font_path, self.max_side = texts, font_path, max_side
        self.moves = self._plan_moves(rng)
        self.vignette = self._make_vignette()

    def _plan_moves(self, rng: random.Random) -> list:
        moves, history = [], []
        for segment in self.plan.segments:
            if segment.kind != "photo":
                moves.append(None)
                continue
            layout = fit_photo(*self.photos[segment.photo][1], *self.size)
            weights = move_weights(layout, *self.size, self.style)
            name = weighted_choice_without_pattern(weights, history, rng)
            history.append(name)
            seconds = (segment.end - segment.start) / self.fps
            moves.append((layout, plan_move(name, layout, *self.size, seconds, self.style, rng)))
        return moves

    def _make_vignette(self) -> np.ndarray | None:
        if not self.style.vignette:
            return None
        w, h = self.size
        x, y = np.meshgrid(np.linspace(-1, 1, w), np.linspace(-1, 1, h))
        radius = np.sqrt((x * x + y * y) / 2)
        fall = np.clip((radius - 0.35) / 0.65, 0, 1) ** 2
        mask = (255 * (1 - self.style.vignette * fall) + 0.5).astype(np.uint8)
        return cv2.cvtColor(mask, cv2.COLOR_GRAY2BGR)

    def _open(self, index: int):
        segment = self.plan.segments[index]
        path, _ = self.photos[segment.photo]
        try:
            photo = grade(load_photo(path, self.max_side), self.style)
        except Exception as exc:
            raise AftermovieError(f"photograph became unreadable during rendering: {path}") from exc
        if segment.kind == "photo":
            return PhotoShot(photo, *self.moves[index], self.size)
        title, subtitle = self.texts[segment.kind]
        return CardShot(photo, self.size, title, subtitle, self.font_path,
                        (segment.end - segment.start) / self.fps)

    def frames(self):
        segments, transitions, total = self.plan.segments, self.plan.transitions, self.plan.frames
        fade_in = max(1, round(self.style.fade_in * self.fps))
        fade_out = max(1, round(self.style.fade_out * self.fps))
        shots, current = {0: self._open(0)}, 0

        def draw(index: int, frame: int) -> np.ndarray:
            segment = segments[index]
            return shots[index].render((frame - segment.start) / max(1, segment.end - segment.start - 1))

        for frame in range(total):
            if current < len(transitions) and frame >= transitions[current].end:
                del shots[current]
                current += 1
            image = draw(current, frame)
            if current < len(transitions) and frame >= transitions[current].start:
                change = transitions[current]
                if current + 1 not in shots:
                    shots[current + 1] = self._open(current + 1)
                p = (frame - change.start + 0.5) / (change.end - change.start)
                image = TRANSITIONS[change.name](image, draw(current + 1, frame), p, change.direction)
            if self.vignette is not None:
                image = cv2.multiply(image, self.vignette, scale=1 / 255)
            # First and last frames are fully black.
            level = smoothstep(min(frame / fade_in, (total - 1 - frame) / fade_out))
            if level < 1:
                image = cv2.convertScaleAbs(image, alpha=level)
            yield image


# ------------------------------------------------------------------- encoding

def pick_encoder(ffmpeg: str) -> tuple[str, list[str]]:
    listing = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True,
                             timeout=30).stdout.decode("utf-8", "replace")
    available = {parts[1] for parts in map(str.split, listing.splitlines()) if len(parts) > 1}
    for name, options in (
        ("libx264", ["-preset", "medium", "-crf", "18", "-profile:v", "high"]),
        ("h264_videotoolbox", ["-b:v", "14M"]),
        ("libopenh264", ["-b:v", "14M"]),
        ("mpeg4", ["-q:v", "2"]),
    ):
        if name in available:
            return name, options
    raise AftermovieError("this FFmpeg build has no usable MP4 video encoder")


def encode_command(ffmpeg: str, encoder: tuple[str, list[str]], size: tuple[int, int], fps: int,
                   duration: int, music_path: str | None, audio_filter: str | None,
                   target: str) -> list[str]:
    command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostats", "-y",
               "-f", "rawvideo", "-pixel_format", "bgr24", "-video_size", f"{size[0]}x{size[1]}",
               "-framerate", str(fps), "-i", "pipe:0"]
    if music_path:
        command += audio.input_args(music_path, duration)
    command += ["-map", "0:v:0", "-vf",
                "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
                "-c:v", encoder[0], *encoder[1], "-r", str(fps), "-g", str(fps * 2),
                "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                "-color_range", "tv"]
    if music_path:
        command += ["-map", "1:a:0", "-af", audio_filter, "-c:a", "aac", "-b:a", "192k", "-ac", "2"]
    # Originals' metadata (GPS, names in music tags) must not leak into the film.
    return command + ["-map_metadata", "-1", "-map_chapters", "-1",
                      "-movflags", "+faststart", "-f", "mp4", target]


def _close_quietly(pipe) -> None:
    try:
        pipe.close()
    except (BrokenPipeError, ConnectionResetError):
        pass


def encode(command: list[str], frames, total: int, log_path: str, progress,
           time_limit: float) -> None:
    with open(log_path, "w+b") as errors:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                   stderr=errors)
        timed_out = threading.Event()

        def expire():
            timed_out.set()
            process.kill()  # also unblocks a write to a stuck FFmpeg

        watchdog = threading.Timer(time_limit, expire)
        watchdog.daemon = True
        watchdog.start()
        try:
            for index, frame in enumerate(frames):
                try:
                    process.stdin.write(np.ascontiguousarray(frame).data)
                except (BrokenPipeError, ConnectionResetError):
                    break  # FFmpeg stopped early; its exit code and log say why
                progress(0.10 + 0.87 * (index + 1) / total, "Rendering")
            _close_quietly(process.stdin)
            code = process.wait()
        finally:
            watchdog.cancel()
            if process.poll() is None:
                process.kill()
                process.wait()
            _close_quietly(process.stdin)
        if timed_out.is_set():
            raise AftermovieError(f"encoding exceeded its time limit of {time_limit:.0f}s")
        if code:
            errors.seek(0)
            detail = errors.read().decode("utf-8", "replace").strip()[-600:]
            raise AftermovieError(f"FFmpeg failed (exit {code}): {detail}")


def probe_video(path: str, ffprobe: str | None = None) -> dict:
    """FFprobe summary of a file, with every video packet counted."""
    ffprobe = ffprobe or find_tool("ffprobe")
    if not ffprobe:
        raise AftermovieError("ffprobe was not found")
    result = subprocess.run(
        [ffprobe, "-v", "error", "-count_packets", "-show_streams", "-show_format",
         "-of", "json", os.path.abspath(path)], capture_output=True, timeout=120)
    if result.returncode:
        raise AftermovieError("ffprobe could not read the video: "
                              + result.stderr.decode("utf-8", "replace").strip()[-300:])
    data = json.loads(result.stdout)
    streams = {s["codec_type"]: s for s in reversed(data["streams"])}
    if "video" not in streams:
        raise AftermovieError("the output has no video stream")
    video, sound = streams["video"], streams.get("audio")
    return {
        "duration": float(data["format"]["duration"]),
        "width": video["width"], "height": video["height"],
        "fps": video["avg_frame_rate"], "frame_count": int(video["nb_read_packets"]),
        "video_codec": video["codec_name"], "pixel_format": video.get("pix_fmt"),
        "video_duration": float(video["duration"]),
        "video_start": float(video.get("start_time", 0)),
        "audio_codec": sound["codec_name"] if sound else None,
        "audio_duration": float(sound["duration"]) if sound else None,
        "audio_start": float(sound.get("start_time", 0)) if sound else None,
    }


# ----------------------------------------------------------------- public API

class _Progress:
    """Forwards whole-percent steps. The callback may raise to cancel the render."""

    def __init__(self, callback):
        self.callback, self.last, self.raised = callback, -1, None

    def __call__(self, fraction: float, stage: str) -> None:
        percent = int(min(1.0, fraction) * 100)
        if self.callback is None or percent <= self.last:
            return
        self.last = percent
        try:
            self.callback(percent / 100, stage)
        except Exception as exc:
            self.raised = exc
            raise


def input_limits(duration: int, resolution: str, style: str, cards: int = 0) -> tuple[int, int]:
    """How many photos a film can show, and the longest side worth supplying.

    Lets callers that prepare photos first avoid work the film cannot use.
    ``cards`` is the number of title and closing cards (0 to 2).
    """
    seconds = duration - cards * _card_seconds(duration)
    return _most_photos(seconds, STYLES[style]), _working_side(parse_resolution(resolution))


def _working_side(size: tuple[int, int]) -> int:
    return min(4096, round(max(size) * 1.6))


def _generate(images, output_path, duration, resolution, fps, music_path, style, progress,
              title, subtitle, closing, font_path, seed, colour_grade) -> dict:
    if isinstance(images, (str, bytes, os.PathLike)) or not images:
        raise AftermovieError("images must be a non-empty list of paths")
    paths = []
    for item in images:
        if not isinstance(item, (str, os.PathLike)):
            raise AftermovieError("images must contain only file paths")
        paths.append(os.path.abspath(item))
    duration = _integer("duration", duration, MIN_DURATION, MAX_DURATION)
    fps = _integer("fps", fps, MIN_FPS, MAX_FPS)
    size = parse_resolution(resolution)
    look = STYLES.get(str(style).lower())
    if look is None:
        raise AftermovieError(f"unknown style {style!r}; choose from {', '.join(STYLES)}")
    if not colour_grade:
        look = replace(look, contrast=0.0, saturation=1.0, warmth=0.0)
    for name, value in (("title", title), ("subtitle", subtitle), ("closing", closing)):
        if value is not None and (not isinstance(value, str) or len(value) > 200):
            raise AftermovieError(f"{name} must be text of at most 200 characters")
    title, subtitle, closing = ((t or "").strip() or None for t in (title, subtitle, closing))
    if subtitle and not title:
        raise AftermovieError("subtitle needs a title")
    if font_path is not None and not os.path.isfile(font_path):
        raise AftermovieError(f"font not found: {font_path}")
    if music_path is not None:
        if not isinstance(music_path, (str, os.PathLike)) or not os.path.isfile(music_path):
            raise AftermovieError(f"music file not found: {music_path}")
        music_path = os.path.abspath(music_path)
    output = _check_output(output_path, paths + ([music_path] if music_path else []))

    ffmpeg, ffprobe = find_tool("ffmpeg"), find_tool("ffprobe")
    if not ffmpeg:
        raise AftermovieError("ffmpeg was not found; install it or set AFTERMOVIE_FFMPEG")

    warnings = []
    max_side = _working_side(size)
    photos, skipped = check_photos(paths, max_side, progress)
    if not photos:
        raise AftermovieError("none of the photographs could be read")
    if skipped:
        warnings.append(f"{len(skipped)} unreadable photograph(s) skipped")

    beats, loudness = audio.BeatTrack(), None
    if music_path:
        progress(0.06, "Analysing music")
        beats = audio.detect_beats(audio.decode(ffmpeg, music_path, duration))
        loudness = audio.measure_loudness(ffmpeg, music_path, duration)
        if not beats.reliable:
            warnings.append("no steady beat found; using natural pacing")
        if loudness is None:
            warnings.append("music loudness could not be measured; volume left unchanged")
    progress(0.10, "Planning")

    rng = random.Random(seed)
    plan = build_plan(len(photos), duration, fps, look, rng, bool(title), bool(closing), beats)
    used = {s.photo for s in plan.segments}
    if len(used) < len(photos):
        warnings.append(f"{len(photos)} photographs are too many for {duration}s; "
                        f"an even selection of {len(used)} was used")

    def styled(text):
        return text.upper() if text and look.uppercase_titles else text

    texts = {"title": (styled(title), subtitle), "closing": (styled(closing), None)}
    missing = missing_characters("".join(t for pair in texts.values() for t in pair if t), font_path)
    if missing:
        warnings.append(f"the title font cannot draw: {missing}")
    film = FilmRenderer(plan, photos, size, fps, look, rng, texts, font_path, max_side)

    os.makedirs(os.path.dirname(output), exist_ok=True)
    # Same folder as the output, so the final move is atomic.
    with tempfile.TemporaryDirectory(prefix=".aftermovie-", dir=os.path.dirname(output)) as work:
        draft = os.path.join(work, "film.mp4")
        sound = audio.filter_chain(loudness, duration, min(0.5, look.fade_in),
                                   look.fade_out + 0.6) if music_path else None
        command = encode_command(ffmpeg, pick_encoder(ffmpeg), size, fps, duration,
                                 music_path, sound, draft)
        # Roughly ten times what 1080p needs on a laptop: only a hang reaches it.
        time_limit = 120 + plan.frames * max(1.0, size[0] * size[1] / (1920 * 1080))
        encode(command, film.frames(), plan.frames, os.path.join(work, "ffmpeg.log"), progress,
               time_limit)
        progress(0.98, "Verifying")
        if ffprobe:
            facts = probe_video(draft, ffprobe)
            expected = (*size, plan.frames)
            actual = (facts["width"], facts["height"], facts["frame_count"])
            if actual != expected:
                raise AftermovieError(f"output check failed: expected {expected}, got {actual}")
            real_duration = facts["video_duration"]
        else:
            warnings.append("ffprobe not found; output was not verified")
            real_duration = plan.frames / fps
        progress(1.0, "Done")  # last chance to cancel: nothing is published yet
        os.replace(draft, output)
    return {
        "success": True, "output_path": output, "duration": round(real_duration, 3),
        "frame_count": plan.frames, "resolution": f"{size[0]}x{size[1]}",
        "images_used": len(used), "skipped_images": skipped, "warnings": warnings,
        "bpm": round(beats.bpm, 1) if beats.reliable else None,
        "cut_times": [round(c, 3) for c in plan.cuts], "cuts_on_beat": plan.on_beat,
        "transitions": [t.name for t in plan.transitions],
    }


def generate_aftermovie(
    images: list[str],
    output_path: str,
    duration: int = 30,
    resolution: str = "1920x1080",
    fps: int = 30,
    music_path: str | None = None,
    style: str = "cinematic",
    progress_callback=None,
    *,
    title: str | None = None,
    subtitle: str | None = None,
    closing: str | None = None,
    font_path: str | None = None,
    seed: int = 0,
    colour_grade: bool = True,
) -> dict:
    """Turn an ordered list of photographs into an MP4 recap film.

    ``progress_callback(fraction, stage)`` is called at most once per percent. It
    may raise to cancel: FFmpeg is stopped, temporary files are removed, any
    existing output is kept, and the callback's exception reaches the caller.
    All other failures are returned as ``{"success": False, "error": "..."}``.
    Use ``colour_grade=False`` for photos that have already been edited.
    The same inputs and ``seed`` always give the same edit.
    """
    started = time.monotonic()
    progress = _Progress(progress_callback)
    result = {"success": False, "output_path": None, "duration": 0.0, "frame_count": 0,
              "resolution": str(resolution), "processing_time": 0.0, "error": None}
    try:
        result.update(_generate(images, output_path, duration, resolution, fps, music_path, style,
                                progress, title, subtitle, closing, font_path, seed,
                                colour_grade))
    except Exception as exc:
        if exc is progress.raised:
            raise
        if isinstance(exc, (AftermovieError, audio.AudioError)):
            result["error"] = str(exc)
        else:
            log.exception("aftermovie generation failed")
            result["error"] = f"{type(exc).__name__}: {exc}"
    result["processing_time"] = round(time.monotonic() - started, 2)
    return result
