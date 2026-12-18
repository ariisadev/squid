"""Non-destructive JPEG rendering and local cinematic video export."""

import io
import math
import subprocess
import tempfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageChops, ImageCms, ImageEnhance, ImageFilter, ImageOps

from backend.aftermovie import find_tool, generate_aftermovie, input_limits
from backend.aftermovie.renderer import pick_encoder
from backend.contracts import Crop, Film, Frame, Progress, Recipe, Style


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
_STRIP_PIXELS = 1_000_000
_CLOCKWISE_TRANSPOSE = {
    90: Image.Transpose.ROTATE_270,
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_90,
}
_VIDEO_PREPARE = 0.12


def _straightened_size(
    size: tuple[int, int], cosine: float, sine: float
) -> tuple[int, int]:
    width, height = size
    sine = abs(sine)
    if not sine:
        return size

    # Find the largest centered rectangle inside the rotation. On wide or
    # tall images, its corners may touch only the two long sides.
    long_side, short_side = max(size), min(size)
    if short_side <= 2 * sine * cosine * long_side:
        half = short_side / 2
        long_edge, short_edge = half / sine, half / cosine
        cropped_width, cropped_height = (
            (long_edge, short_edge) if width >= height else (short_edge, long_edge)
        )
    else:
        cos_double = cosine * cosine - sine * sine
        cropped_width = (width * cosine - height * sine) / cos_double
        cropped_height = (height * cosine - width * sine) / cos_double
    return max(1, math.floor(cropped_width)), max(1, math.floor(cropped_height))


def _crop_bounds(
    size: tuple[int, int], crop: Crop | None
) -> tuple[int, int, int, int]:
    width, height = size
    if crop is None:
        return 0, 0, width, height
    left = min(width - 1, round(width * crop.left))
    top = min(height - 1, round(height * crop.top))
    right = max(left + 1, round(width * crop.right))
    bottom = max(top + 1, round(height * crop.bottom))
    return left, top, right, bottom


def _preview_source_limit(image: Image.Image, recipe: Recipe | None, max_side: int) -> int:
    if recipe is None or not (recipe.straighten or recipe.crop):
        return max_side
    width, height = image.size
    exif_swaps_axes = image.getexif().get(274) in (5, 6, 7, 8)
    if exif_swaps_axes != (recipe.rotation in (90, 270)):
        width, height = height, width
    angle = math.radians(recipe.straighten)
    framed = _straightened_size((width, height), math.cos(angle), math.sin(angle))
    left, top, right, bottom = _crop_bounds(framed, recipe.crop)
    # Keep enough source pixels for the final crop at preview resolution.
    return math.ceil(max_side * max(image.size) / max(right - left, bottom - top))


def _source_rgb(
    original: Path, max_side: int | None = None, *, recipe: Recipe | None = None
) -> Image.Image:
    with Image.open(original) as image:
        if max_side is not None:
            if max_side < 1:
                raise ValueError("Maximum JPEG dimension must be positive")
            source_limit = _preview_source_limit(image, recipe, max_side)
            scale = min(1.0, source_limit / max(image.size))
            if image.format == "JPEG" and scale < 1:
                image.draft(image.mode, tuple(max(1, math.ceil(size * scale)) for size in image.size))
            image.thumbnail((source_limit, source_limit), Image.Resampling.LANCZOS)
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


def _reframe(image: Image.Image, recipe: Recipe) -> Image.Image:
    if not recipe.straighten:
        if recipe.crop is None:
            return image
        return image.crop(_crop_bounds(image.size, recipe.crop))

    angle = math.radians(recipe.straighten)
    cosine, sine = math.cos(angle), math.sin(angle)
    width, height = _straightened_size(image.size, cosine, sine)
    left, top, right, bottom = _crop_bounds((width, height), recipe.crop)
    offset_x, offset_y = left - width / 2, top - height / 2
    # Map the cropped destination directly to the original, in one resample.
    return image.transform(
        (right - left, bottom - top),
        Image.Transform.AFFINE,
        (
            cosine, sine, image.width / 2 + cosine * offset_x + sine * offset_y,
            -sine, cosine, image.height / 2 - sine * offset_x + cosine * offset_y,
        ),
        Image.Resampling.BICUBIC,
    )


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


def _smoothstep(value: float, start: float, end: float) -> float:
    position = min(1.0, max(0.0, (value - start) / (end - start)))
    return position * position * (3 - 2 * position)


def _tone_deltas(recipe: Recipe) -> tuple[list[int], list[int], list[int]]:
    red, green, blue = [], [], []
    for level in range(256):
        luma = level / 255
        shadow = _smoothstep(luma, 0, 0.18) * (1 - _smoothstep(luma, 0.34, 0.62))
        highlight = _smoothstep(luma, 0.38, 0.66) * (1 - _smoothstep(luma, 0.82, 1))
        black = 1 - _smoothstep(luma, 0, 0.30)
        white = _smoothstep(luma, 0.70, 1)
        tone = 32 * (shadow * recipe.shadows + highlight * recipe.highlights)
        tone += 38 * (black * recipe.blacks + white * recipe.whites)
        warmth = 18 * (shadow * recipe.shadow_warmth + highlight * recipe.highlight_warmth)
        tint = 15 * math.sin(math.pi * luma) * recipe.tint
        # Bias the signed deltas so they fit in Pillow's 8-bit lookup tables.
        red.append(round(128 + tone + warmth + tint * 0.6))
        green.append(round(128 + tone + warmth * 0.12 - tint))
        blue.append(round(128 + tone - warmth + tint * 0.7))
    return red, green, blue


def _denoise(image: Image.Image, strength: float) -> Image.Image:
    output = Image.new("RGB", image.size)
    rows = max(1, _STRIP_PIXELS // image.width)
    radius = 3
    for top in range(0, image.height, rows):
        bottom = min(top + rows, image.height)
        start = max(0, top - radius)
        stop = min(image.height, bottom + radius)
        source = np.asarray(image.crop((0, start, image.width, stop)))
        # Use overlapping strips so the filter sees its neighbors across strip boundaries.
        filtered = cv2.bilateralFilter(source, 2 * radius + 1, 9 + 42 * strength, 1.65)
        blended = cv2.addWeighted(source, 1 - strength, filtered, strength, 0)
        output.paste(Image.fromarray(blended[top - start:bottom - start]), (0, top))
    return output


def _grade(image: Image.Image, recipe: Recipe | None, *, in_place: bool = False) -> Image.Image:
    if recipe is None:
        return image
    curve = None
    if recipe.style != "natural" or recipe.exposure or recipe.contrast != 1 or recipe.warmth:
        curve = _tone_curve(recipe.style, recipe.exposure, recipe.contrast, recipe.warmth)
    saturation = _LOOKS[recipe.style].saturation * recipe.saturation
    deltas = None
    if any((
        recipe.tint, recipe.highlights, recipe.shadows, recipe.whites, recipe.blacks,
        recipe.shadow_warmth, recipe.highlight_warmth,
    )):
        deltas = _tone_deltas(recipe)
    if curve is None and saturation == 1 and deltas is None:
        return image

    output = image if in_place else Image.new("RGB", image.size)
    rows = max(1, _STRIP_PIXELS // image.width)
    for top in range(0, image.height, rows):
        strip = image.crop((0, top, image.width, min(top + rows, image.height)))
        if curve is not None:
            strip = strip.point(curve)
        if saturation != 1:
            strip = ImageEnhance.Color(strip).enhance(saturation)
        if deltas is not None:
            luma = strip.convert("L")
            channels = tuple(
                ImageChops.add(channel, luma.point(lut), offset=-128)
                for channel, lut in zip(strip.split(), deltas, strict=True)
            )
            strip = Image.merge("RGB", channels)
        output.paste(strip, (0, top))
    return output


def render(original: Path, recipe: Recipe | None, max_side: int | None = None) -> bytes:
    """Render a recipe from an orientation-corrected original as an sRGB JPEG."""
    image = _source_rgb(original, max_side, recipe=recipe)
    if recipe is not None:
        if recipe.rotation:
            image = image.transpose(_CLOCKWISE_TRANSPOSE[recipe.rotation])
        image = _reframe(image, recipe)
        if max_side is not None:
            image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        if recipe.denoise:
            image = _denoise(image, recipe.denoise)
        _grade(image, recipe, in_place=True)
        if recipe.sharpness:
            image = image.filter(
                ImageFilter.UnsharpMask(radius=1.5, percent=round(150 * recipe.sharpness), threshold=2)
            )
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
def _has_encoder(ffmpeg: str) -> bool:
    try:
        pick_encoder(ffmpeg)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        return False
    return True


def video_available() -> bool:
    ffmpeg = find_tool("ffmpeg")
    return bool(ffmpeg and find_tool("ffprobe") and _has_encoder(ffmpeg))


def video(items: list[tuple[Frame | Path, Recipe]], output: Path, progress: Progress,
          film: Film | None = None, music: str | None = None) -> list[str]:
    """Export a film from chronologically ordered selections. Returns warnings."""
    if not items:
        raise ValueError("Video export requires at least one selected photo")
    progress("export", 0.0)
    if not video_available():
        raise RuntimeError("Video export needs FFmpeg with an MP4 encoder and FFprobe")
    film = film or Film()
    warnings = []
    cards = bool(film.title) + bool(film.closing)
    most, max_side = input_limits(film.duration, film.resolution, film.style, cards)
    if len(items) > most:
        warnings.append(f"The film shows {most} of {len(items)} selected photographs, evenly sampled.")
        items = [items[round(shot * (len(items) - 1) / max(1, most - 1))] for shot in range(most)]

    output = output.resolve()
    with tempfile.TemporaryDirectory(prefix=".squid-video-", dir=output.parent) as temp:
        paths = []
        for index, (frame, recipe) in enumerate(items, 1):
            path = Path(temp) / f"{index:03d}.jpg"
            original = frame.original if isinstance(frame, Frame) else frame
            path.write_bytes(render(original, recipe, max_side))
            paths.append(str(path))
            progress("export", _VIDEO_PREPARE * index / len(items))
        # Recipes already set the colours, so the film must not grade them again.
        result = generate_aftermovie(
            paths, str(output), film.duration, film.resolution, film.fps, style=film.style,
            music_path=music,
            progress_callback=lambda fraction, _: progress(
                "export", _VIDEO_PREPARE + (1 - _VIDEO_PREPARE) * fraction),
            title=film.title, subtitle=film.subtitle, closing=film.closing, colour_grade=False,
        )
    if not result["success"]:
        raise RuntimeError(f"Video export failed: {result['error']}")
    return warnings + result["warnings"]
