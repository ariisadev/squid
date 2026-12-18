"""Photograph loading, framing and sub-pixel Ken Burns camera moves."""

from __future__ import annotations

import io
import random
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageCms, ImageOps

from .styles import Style
from .transitions import smoothstep

# A photo fills the frame if at least this much of it stays visible; otherwise
# it is shown over a blurred backdrop.
MIN_VISIBLE_COVER = 0.72
MIN_VISIBLE_WIDE = 0.82
INSET = 0.92


def load_photo(path: str, max_side: int) -> np.ndarray:
    """Decode to upright sRGB BGR. Raises if the file is damaged."""
    with Image.open(path) as image:
        image.draft("RGB", (max_side, max_side))  # fast JPEG downscaling
        image.load()
        profile = image.info.get("icc_profile")
        image = ImageOps.exif_transpose(image)
        if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
            rgba = image.convert("RGBA")
            image = Image.new("RGB", rgba.size)
            image.paste(rgba, mask=rgba.getchannel("A"))
        elif profile and image.mode in ("RGB", "CMYK"):
            # Phones commonly embed Display P3; untreated it looks washed out.
            try:
                image = ImageCms.profileToProfile(
                    image, ImageCms.ImageCmsProfile(io.BytesIO(profile)),
                    ImageCms.createProfile("sRGB"), outputMode="RGB")
            except (ImageCms.PyCMSError, OSError, ValueError):
                pass
        image = image.convert("RGB")
        if min(image.size) < 16:
            raise ValueError("image is too small")
        image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        return cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)


def grade(image: np.ndarray, style: Style) -> np.ndarray:
    """Apply the style's contrast curve, warmth and saturation."""
    x = np.linspace(0, 1, 256)
    curve = x + style.contrast * (x * x * (3 - 2 * x) - x)
    luts = [np.clip(curve * gain * 255 + 0.5, 0, 255).astype(np.uint8)
            for gain in (1 - style.warmth, 1.0, 1 + style.warmth)]
    image = cv2.LUT(image, np.dstack(luts))
    if style.saturation != 1.0:
        grey = cv2.cvtColor(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
        image = cv2.addWeighted(image, style.saturation, grey, 1 - style.saturation, 0)
    return image


@dataclass(frozen=True)
class Layout:
    width: float  # size of the photo in the frame at zoom 1
    height: float
    covers: bool


def fit_photo(photo_w: int, photo_h: int, frame_w: int, frame_h: int) -> Layout:
    """Choose a uniform scale: fill when little is lost, otherwise inset."""
    ratio = (photo_w / photo_h) / (frame_w / frame_h)
    if min(ratio, 1 / ratio) >= MIN_VISIBLE_COVER:
        scale, covers = max(frame_w / photo_w, frame_h / photo_h), True
    elif ratio < 1:  # taller than the frame: never cut off heads or feet
        scale, covers = INSET * frame_h / photo_h, False
    else:  # wider than the frame: overfill a little and pan across it
        scale = min(frame_w / photo_w / MIN_VISIBLE_WIDE, INSET * frame_h / photo_h)
        covers = False
    return Layout(photo_w * scale, photo_h * scale, covers)


@dataclass(frozen=True)
class Pose:
    zoom: float
    x: float  # -1..1 of the travel available at this zoom
    y: float


@dataclass(frozen=True)
class Move:
    name: str
    start: Pose
    end: Pose

    def at(self, p: float) -> Pose:
        # Mostly constant speed (so it never looks stalled), softened at the ends.
        t = 0.65 * p + 0.35 * smoothstep(p)
        zoom = self.start.zoom * (self.end.zoom / self.start.zoom) ** t
        return Pose(zoom, self.start.x + (self.end.x - self.start.x) * t,
                    self.start.y + (self.end.y - self.start.y) * t)


def travel(size: float, frame: int) -> float:
    """Largest offset that neither exposes an edge nor pushes an inset out."""
    if size >= frame:
        return (size - frame) / 2
    return min((frame - size) / 2, 0.02 * frame)


def plan_move(name: str, layout: Layout, frame_w: int, frame_h: int,
              seconds: float, style: Style, rng: random.Random) -> Move:
    wide, tight = 1.0, 1.0 + style.zoom
    # Photos cropped at top/bottom sit slightly high: faces are rarely low.
    rest_y = 0.35 if layout.covers and layout.height > frame_h * 1.02 else 0.0

    if name in ("push_in", "pull_out"):
        focus = (rng.uniform(-0.4, 0.4), rest_y + rng.uniform(-0.1, 0.25))
        a, b = Pose(wide, 0.0, rest_y), Pose(tight, *focus)
        return Move(name, a, b) if name == "push_in" else Move(name, b, a)

    zoom = 1.0 + style.zoom * 0.7
    room_x = travel(layout.width * zoom, frame_w)
    room_y = travel(layout.height * zoom, frame_h)

    def amplitude(room: float, frame: int) -> float:
        return min(1.0, style.pan_speed * seconds * frame / 2 / room) if room > 0 else 0.0

    ax, ay = amplitude(room_x, frame_w), amplitude(room_y, frame_h)
    # Offsets move the photo, so a camera pan to the right goes + to -.
    if name in ("pan_left", "pan_right"):
        s = 1 if name == "pan_right" else -1
        return Move(name, Pose(zoom, s * ax, rest_y), Pose(zoom, -s * ax, rest_y))
    if name in ("tilt_up", "tilt_down"):
        s = 1 if name == "tilt_down" else -1
        return Move(name, Pose(zoom, 0, s * ay), Pose(zoom, 0, -s * ay))
    sx, sy = rng.choice((-1, 1)), rng.choice((-1, 1))
    return Move("drift", Pose(1 + style.zoom * 0.4, sx * ax * 0.7, sy * ay * 0.5),
                Pose(tight, -sx * ax * 0.7, -sy * ay * 0.5))


def move_weights(layout: Layout, frame_w: int, frame_h: int, style: Style) -> dict[str, float]:
    """Favour camera moves along the axis where the photo has hidden content."""
    weights = dict(style.moves)
    if layout.width > frame_w * 1.08:
        boosted = ("pan_left", "pan_right")
    elif layout.height > frame_h * 1.08:
        boosted = ("tilt_up", "tilt_down")
    else:
        boosted = ()
    for name in boosted:
        if name in weights:
            weights[name] *= 2.5
    return weights


def _warp(image: np.ndarray, scale: float, dx: float, dy: float,
          size: tuple[int, int], border: int) -> np.ndarray:
    """Centre ``image`` in the frame at ``scale``, offset by (dx, dy) pixels."""
    h, w = image.shape[:2]
    matrix = np.float64([
        [scale, 0, size[0] / 2 + dx - scale * w / 2 + 0.5 * scale - 0.5],
        [0, scale, size[1] / 2 + dy - scale * h / 2 + 0.5 * scale - 0.5],
    ])
    return cv2.warpAffine(image, matrix, size, flags=cv2.INTER_LINEAR, borderMode=border)


def _resize(image: np.ndarray, width: float, height: float) -> np.ndarray:
    size = (max(1, round(width)), max(1, round(height)))
    shrinking = size[0] < image.shape[1]
    return cv2.resize(image, size, interpolation=cv2.INTER_AREA if shrinking else cv2.INTER_CUBIC)


def make_backdrop(photo: np.ndarray, frame_w: int, frame_h: int, level: float,
                  margin: float = 1.12) -> np.ndarray:
    """Blurred, darkened, frame-filling version of the photo."""
    h, w = photo.shape[:2]
    scale = max(frame_w / w, frame_h / h) * margin
    small = _resize(photo, w * scale / 8, h * scale / 8)
    cw, ch = round(frame_w * margin / 8), round(frame_h * margin / 8)
    y, x = max(0, (small.shape[0] - ch) // 2), max(0, (small.shape[1] - cw) // 2)
    small = cv2.GaussianBlur(small[y:y + ch, x:x + cw], (0, 0), min(cw, ch) / 18)
    full = cv2.resize(small, (cw * 8, ch * 8), interpolation=cv2.INTER_CUBIC)
    return cv2.convertScaleAbs(full, alpha=level)


class PhotoShot:
    """One photo with one camera move. ``render(p)`` gives the frame at p in 0..1."""

    def __init__(self, photo: np.ndarray, layout: Layout, move: Move, size: tuple[int, int]):
        self.size, self.layout, self.move = size, layout, move
        frame_w, frame_h = size
        # Resample once, at the tightest zoom, so no frame is ever upscaled.
        self.tight = max(move.start.zoom, move.end.zoom)
        self.image = _resize(photo, layout.width * self.tight, layout.height * self.tight)
        self.backdrop = None
        if not layout.covers:
            self.backdrop = make_backdrop(photo, frame_w, frame_h, 0.5)
            self._add_shadow(round(min(frame_w, frame_h) * 0.04))

    def _add_shadow(self, pad: int) -> None:
        """Turn the photo into a premultiplied BGRA layer with a soft shadow."""
        h, w = self.image.shape[:2]
        alpha = np.zeros((h + 2 * pad, w + 2 * pad), np.uint8)
        alpha[pad:-pad, pad:-pad] = 150
        alpha = cv2.GaussianBlur(alpha, (0, 0), pad / 3)
        alpha[pad:-pad, pad:-pad] = 255
        colour = cv2.copyMakeBorder(self.image, pad, pad, pad, pad, cv2.BORDER_CONSTANT)
        self.image = cv2.merge((*cv2.split(colour), alpha))

    def render(self, p: float) -> np.ndarray:
        pose, (frame_w, frame_h) = self.move.at(p), self.size
        dx = pose.x * travel(self.layout.width * pose.zoom, frame_w)
        dy = pose.y * travel(self.layout.height * pose.zoom, frame_h)
        scale = pose.zoom / self.tight
        if self.backdrop is None:
            return _warp(self.image, scale, dx, dy, self.size, cv2.BORDER_REPLICATE)
        layer = _warp(self.image, scale, dx, dy, self.size, cv2.BORDER_CONSTANT)
        # The backdrop drifts the opposite way, which reads as depth.
        back = _warp(self.backdrop, 0.95 + 0.05 * p, -dx * 0.1, -dy * 0.1,
                     self.size, cv2.BORDER_REPLICATE)
        alpha = cv2.extractChannel(layer, 3)
        inverse = cv2.cvtColor(cv2.bitwise_not(alpha), cv2.COLOR_GRAY2BGR)
        return cv2.add(cv2.cvtColor(layer, cv2.COLOR_BGRA2BGR),
                       cv2.multiply(back, inverse, scale=1 / 255))
