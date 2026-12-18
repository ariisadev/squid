"""Render project selections as an aftermovie in a cancellable local worker."""

import json
import os
import selectors
import signal
import subprocess
import sys
import tempfile
import wave
from functools import lru_cache
from pathlib import Path

from .aftermovie import generate_aftermovie
from .aftermovie.renderer import encode_command, find_tool, pick_encoder, probe_video
from .aftermovie.audio import filter_chain
from .contracts import Export, Frame, Progress, Recipe
from .processing import media


@lru_cache(maxsize=4)
def _can_encode(ffmpeg: str, ffprobe: str) -> bool:
    # Exercise the renderer's encoder, filters and audio muxer before advertising video.
    try:
        with tempfile.TemporaryDirectory(prefix="afterflash-video-check-") as temp:
            movie = str(Path(temp) / "check.mp4")
            sound = str(Path(temp) / "check.wav")
            with wave.open(sound, "wb") as audio:
                audio.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
                audio.writeframes(bytes(48000 * 2))
            command = encode_command(
                ffmpeg, pick_encoder(ffmpeg), (64, 64), 24, 1, sound,
                filter_chain(None, 1, 0.1, 0.1), movie,
            )
            subprocess.run(command, input=bytes(64 * 64 * 3 * 24), capture_output=True,
                           timeout=10, check=True)
            result = subprocess.run(
                [ffprobe, "-v", "error", "-count_packets", "-show_entries",
                 "stream=codec_name,codec_type,nb_read_packets", "-of", "json", movie],
                capture_output=True, timeout=5, check=True,
            )
            streams = {stream["codec_type"]: stream for stream in json.loads(result.stdout)["streams"]}
            return (int(streams["video"]["nb_read_packets"]) == 24
                    and streams["audio"]["codec_name"] == "aac"
                    and int(streams["audio"]["nb_read_packets"]) > 0)
    except (OSError, RuntimeError, subprocess.SubprocessError, KeyError, TypeError, ValueError):
        return False


def available() -> bool:
    ffmpeg, ffprobe = find_tool("ffmpeg"), find_tool("ffprobe")
    return bool(ffmpeg and ffprobe and _can_encode(ffmpeg, ffprobe))


def _verify(draft: Path, ffprobe: str, settings: Export, has_music: bool) -> None:
    facts = probe_video(str(draft), ffprobe)
    duration = settings.duration
    correct_video = (
        f"{facts['width']}x{facts['height']}" == settings.resolution
        and facts["frame_count"] == duration * settings.fps
        and facts["fps"] == f"{settings.fps}/1"
        and facts["video_codec"] in {"h264", "mpeg4"}
        and facts["pixel_format"] == "yuv420p"
        and abs(facts["video_duration"] - duration) <= 0.01
        and abs(facts["duration"] - duration) <= 0.05
    )
    correct_audio = facts["audio_codec"] is None
    if has_music:
        correct_audio = (
            facts["audio_codec"] == "aac"
            and abs(facts["audio_duration"] - duration) <= 0.05
            and abs(facts["audio_start"] - facts["video_start"]) <= 0.03
        )
    if not (correct_video and correct_audio):
        raise RuntimeError("The exported MP4 did not match the requested video and audio settings")


def _worker(directory: Path) -> None:
    request = json.loads((directory / "request.json").read_text())
    settings = Export.model_validate(request["settings"])
    ffprobe = find_tool("ffprobe")
    if not find_tool("ffmpeg") or not ffprobe:
        raise RuntimeError("Video export needs FFmpeg and FFprobe")

    def report(fraction: float) -> None:
        print(f"{fraction:.6f}", flush=True)

    staged = []
    items = request["items"]
    for index, (original, recipe) in enumerate(items, 1):
        jpeg = directory / f"photo-{index:04d}.jpg"
        jpeg.write_bytes(media.render(Path(original), Recipe.model_validate(recipe)))
        staged.append(str(jpeg))
        report(0.15 * index / len(items))

    draft = directory / "movie.mp4"
    music = request["music"]
    result = generate_aftermovie(
        staged, str(draft), duration=settings.duration, resolution=settings.resolution,
        fps=settings.fps, style=settings.style, title=settings.title, subtitle=settings.subtitle,
        closing=settings.closing, music_path=music,
        progress_callback=lambda fraction, _stage: report(0.15 + 0.80 * fraction),
    )
    if result.get("success") is not True:
        raise RuntimeError(result.get("error") or "Aftermovie rendering failed")
    _verify(draft, ffprobe, settings, music is not None)
    (directory / "warnings.json").write_text(json.dumps(result.get("warnings", [])))


def _wait_for_worker(process: subprocess.Popen, progress: Progress) -> int:
    assert process.stdout is not None
    fraction = 0.0
    pending = b""
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        while True:
            if selector.select(timeout=0.25):
                chunk = os.read(process.stdout.fileno(), 4096)
                if not chunk:
                    return process.wait()
                *lines, pending = (pending + chunk).split(b"\n")
                for line in lines:
                    fraction = max(fraction, float(line))
                    progress("export", fraction)
            else:
                progress("export", fraction)


def _run_worker(directory: Path, progress: Progress) -> None:
    command = [sys.executable, "-m", "backend.movie", str(directory)]
    with tempfile.TemporaryFile() as errors, subprocess.Popen(
        command, cwd=Path(__file__).resolve().parents[1], start_new_session=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors,
    ) as process:
        try:
            if _wait_for_worker(process, progress):
                errors.seek(max(0, errors.tell() - 2048))
                detail = errors.read().decode("utf-8", "replace").strip()
                raise RuntimeError(f"Aftermovie worker failed\n{detail}")
        except BaseException:
            # FFmpeg and FFprobe are in the same process group as their Python parent.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raise


def render_movie(
    items: list[tuple[Frame, Recipe]], output: Path, progress: Progress,
    settings: Export, music: Path | None,
) -> list[str]:
    """Export the ordered selections and atomically publish a verified MP4."""
    if not items:
        raise ValueError("Video export requires at least one selected photo")
    progress("export", 0.0)
    output = output.absolute()
    with tempfile.TemporaryDirectory(prefix=".afterflash-movie-", dir=output.parent) as temp:
        directory = Path(temp)
        request = {
            "items": [(str(frame.original.absolute()), recipe.model_dump()) for frame, recipe in items],
            "settings": settings.model_dump(),
            "music": str(music.absolute()) if music is not None else None,
        }
        (directory / "request.json").write_text(json.dumps(request))
        _run_worker(directory, progress)
        warnings = json.loads((directory / "warnings.json").read_text())
        progress("export", 1.0)
        (directory / "movie.mp4").replace(output)
    return warnings


if __name__ == "__main__":
    _worker(Path(sys.argv[1]))
