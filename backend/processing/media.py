"""Non-destructive JPEG rendering and local cinematic video export."""

import io
import math
import subprocess
import tempfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms, ImageEnhance, ImageOps

from backend.aftermovie import find_tool, generate_aftermovie, input_limits
from backend.contracts import Film, Frame, Progress, Recipe, Style


@dataclass(frozen=True)
class _Look:
    contrast: float = 1.0
    saturation: float = 1.0
    warmth: float = 0.0
    lift: float = 0.0
    shadow_tint: tuple[float, float, float] = (0.0, 0.0, 0.0)


_LOOKS: dict[Style, _Look] = {
    "natural": _Look(),
    "cinematic": _Look(1.05, 0.86, 0.17, 4.0, (-2.0, 1.0, 3.0)),
    "vibrant": _Look(1.05, 1.19, 0.10),
    "editorial": _Look(1.08, 0.79, 0.04, 5.0, (0.6, 0.0, -0.5)),
    "monochrome": _Look(1.12, 0.0, 0.0, 2.0),
}
_SRGB_PROFILE = ImageCms.createProfile("sRGB")
_VIDEO_FPS = 30
_VIDEO_PREPARE = 0.12  # share of progress spent rendering edited photographs


def _source_rgb(original: Path, max_side: int | None = None) -> Image.Image:
    with Image.open(original) as image:
        if max_side is not None:
            if max_side < 1:
                raise ValueError("Maximum JPEG dimension must be positive")
            scale = min(1.0, max_side / max(image.size))
            if image.format == "JPEG" and scale < 1:
                image.draft(image.mode, tuple(max(1, math.ceil(size * scale)) for size in image.size))
            image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        ImageOps.exif_transpose(image, in_place=True)

        has_alpha = "A" in image.getbands() or "transparency" in image.info
        if has_alpha and image.mode not in ("RGBA", "LA"):
            image = image.convert("RGBA")
        profile = image.info.get("icc_profile")
        if profile:
            try:
                source_profile = ImageCms.getOpenProfile(io.BytesIO(profile))
                mode = "RGBA" if has_alpha else "RGB"
                if image.mode == mode:
                    ImageCms.profileToProfile(image, source_profile, _SRGB_PROFILE, inPlace=True)
                else:
                    image = ImageCms.profileToProfile(
                        image, source_profile, _SRGB_PROFILE, outputMode=mode
                    )
            except (ImageCms.PyCMSError, OSError, TypeError, ValueError):
                # A malformed or incompatible embedded profile need not prevent rendering.
                pass
        if has_alpha:
            rgba = image if image.mode == "RGBA" else image.convert("RGBA")
            background = Image.new("RGB", rgba.size, "white")
            background.paste(rgba, mask=rgba.getchannel("A"))
            return background
        return image if image.mode == "RGB" else image.convert("RGB")


def _linearize(value: float) -> float:
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def _encode_srgb(value: float) -> float:
    return value * 12.92 if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055


@lru_cache(maxsize=128)
def _tone_curve(
    style: Style, exposure: float, contrast: float, warmth: float
) -> tuple[int, ...]:
    look = _LOOKS[style]
    brightness = 2 ** exposure
    contrast *= look.contrast
    warmth = max(-1.0, min(1.0, warmth + look.warmth))

    lut: list[int] = []
    for channel, temperature in enumerate((1.0, 0.12, -1.0)):
        for sample in range(256):
            value = _encode_srgb(_linearize(sample / 255) * brightness)
            # Contrast gathers around the midtones and rolls off near the endpoints.
            if contrast < 1:
                value = 0.5 + (value - 0.5) * contrast
            elif contrast > 1 and 0 < value < 1:
                light = value ** contrast
                value = light / (light + (1.0 - value) ** contrast)
            value = value * 255 + look.lift * max(0.0, 1.0 - value) ** 2
            value += 13.0 * temperature * warmth * math.sin(math.pi * min(1.0, max(0.0, value / 255)))
            value += look.shadow_tint[channel] * max(0.0, 1.0 - value / 255) ** 2
            lut.append(max(0, min(255, round(value))))
    return tuple(lut)


def _grade(image: Image.Image, recipe: Recipe | None) -> Image.Image:
    if recipe is None:
        return image
    if recipe.style != "natural" or recipe.exposure or recipe.contrast != 1 or recipe.warmth:
        image = image.point(_tone_curve(recipe.style, recipe.exposure, recipe.contrast, recipe.warmth))
    saturation = _LOOKS[recipe.style].saturation * recipe.saturation
    if saturation != 1:
        image = ImageEnhance.Color(image).enhance(saturation)
    return image


def render(original: Path, recipe: Recipe | None, max_side: int | None = None) -> bytes:
    """Render an orientation-corrected JPEG from the original in sRGB."""
    image = _grade(_source_rgb(original, max_side), recipe)
    image.info.clear()
    output = io.BytesIO()
    image.save(output, "JPEG", quality=94, subsampling=0)
    return output.getvalue()


@dataclass(frozen=True)
class _ImageMetrics:
    shadows: float
    highlights: float
    clipped_channels: float
    saturated: float
    edges: float


def _measure(image: Image.Image) -> _ImageMetrics:
    luma = np.asarray(image.convert("L"), dtype=np.int16)
    rgb = np.asarray(image)
    maximum = rgb.max(axis=2)
    minimum = rgb.min(axis=2)
    saturated = (maximum >= 64) & (minimum < maximum * 0.13)
    edges = sum(
        float(np.abs(differences).mean()) for axis in (0, 1)
        if (differences := np.diff(luma, axis=axis)).size
    )
    return _ImageMetrics(
        shadows=float(np.mean(luma <= 4)),
        highlights=float(np.mean(luma >= 251)),
        clipped_channels=float(np.mean((rgb <= 2) | (rgb >= 253))),
        saturated=float(np.mean(saturated)),
        edges=edges,
    )


def _degradation(baseline: _ImageMetrics, edited: _ImageMetrics) -> float:
    detail_loss = 0.0
    if baseline.edges > 0:
        detail_loss = max(0.0, 0.85 - edited.edges / baseline.edges)
        detail_loss *= 0.2 * min(1.0, baseline.edges / 2)
    return (
        max(0.0, edited.shadows - baseline.shadows - 0.035)
        + max(0.0, edited.highlights - baseline.highlights - 0.025)
        + max(0.0, edited.clipped_channels - baseline.clipped_channels - 0.045)
        + max(0.0, edited.saturated - baseline.saturated - 0.055)
        + detail_loss
    )


def suggest(frame: Frame, style: Style, progress: Progress) -> tuple[Recipe, int]:
    """Estimate a grade and revise any new clipping or detail loss on the thumbnail."""
    progress("edit", 0.0)
    thumbnail = _source_rgb(frame.thumb, 512)
    median, upper = np.percentile(np.asarray(thumbnail.convert("L")), (50, 95))
    exposure = math.log2(_linearize(113 / 255) / _linearize(max(10, median) / 255)) * 0.38
    exposure = max(-0.45, min(0.7, exposure))
    if exposure > 0:
        headroom = math.log2(_linearize(247 / 255) / _linearize(max(10, upper) / 255))
        exposure = min(exposure, max(0.0, headroom))
    recipe = Recipe(style=style, exposure=round(exposure, 3))
    baseline = _measure(thumbnail)
    progress("edit", 1.0)
    progress("evaluate", 0.0)
    edited = _measure(_grade(thumbnail, recipe))
    penalty = _degradation(baseline, edited)
    progress("evaluate", 1.0)

    best_recipe, best_penalty = recipe, penalty
    revisions = 0
    while penalty > 0 and revisions < 2:
        revisions += 1
        progress("revise", (revisions - 1) / 2)
        look = _LOOKS[style]
        revised_saturation = recipe.saturation
        if look.saturation and (
            edited.saturated > baseline.saturated + 0.055
            or edited.clipped_channels > baseline.clipped_channels + 0.045
        ):
            revised_saturation = min(revised_saturation, 1.0 / look.saturation) * 0.94
        recipe = Recipe(
            style=style,
            exposure=round(recipe.exposure * 0.5, 3),
            contrast=round((1.0 + (recipe.contrast * look.contrast - 1.0) * 0.5) / look.contrast, 3),
            saturation=round(revised_saturation, 3),
            warmth=round((recipe.warmth - look.warmth) * 0.5, 3),
        )
        edited = _measure(_grade(thumbnail, recipe))
        penalty = _degradation(baseline, edited)
        if penalty < best_penalty:
            best_recipe, best_penalty = recipe, penalty
        progress("revise", revisions / 2)
    if revisions == 1:
        progress("revise", 1.0)
    return best_recipe, revisions


@lru_cache(maxsize=4)
def _has_h264(ffmpeg: str) -> bool:
    try:
        result = subprocess.run(
            [ffmpeg, "-hide_banner", "-encoders"], capture_output=True, timeout=5, check=True
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return any(line.split()[1:2] == [b"libx264"] for line in result.stdout.splitlines())


def video_available() -> bool:
    ffmpeg = find_tool("ffmpeg")
    return bool(ffmpeg and find_tool("ffprobe") and _has_h264(ffmpeg))


def video(items: list[tuple[Frame, Recipe]], output: Path, progress: Progress,
          film: Film | None = None) -> list[str]:
    """Export a film from chronologically ordered selections. Returns warnings."""
    if not items:
        raise ValueError("Video export requires at least one selected photo")
    progress("export", 0.0)
    if not video_available():
        raise RuntimeError("Video export needs FFmpeg with libx264 and FFprobe")
    film = film or Film()
    warnings = []
    cards = bool(film.title) + bool(film.closing)
    most, max_side = input_limits(film.duration, film.resolution, film.video_style, cards)
    if len(items) > most:
        warnings.append(f"The film shows {most} of {len(items)} selected photographs, evenly sampled.")
        items = [items[round(shot * (len(items) - 1) / (most - 1))] for shot in range(most)]

    output = output.resolve()
    with tempfile.TemporaryDirectory(prefix=".afterflash-video-", dir=output.parent) as temp:
        paths = []
        for index, (frame, recipe) in enumerate(items, 1):
            path = Path(temp) / f"{index:03d}.jpg"
            path.write_bytes(render(frame.original, recipe, max_side))
            paths.append(str(path))
            progress("export", _VIDEO_PREPARE * index / len(items))
        # Recipes already set the colours, so the film must not grade them again.
        result = generate_aftermovie(
            paths, str(output), film.duration, film.resolution, _VIDEO_FPS, style=film.video_style,
            progress_callback=lambda fraction, _: progress(
                "export", _VIDEO_PREPARE + (1 - _VIDEO_PREPARE) * fraction),
            title=film.title, subtitle=film.subtitle, closing=film.closing, colour_grade=False,
        )
    if not result["success"]:
        raise RuntimeError(f"Video export failed: {result['error']}")
    return warnings + result["warnings"]
