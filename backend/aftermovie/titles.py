"""Opening and closing cards: text over a defocused photograph."""

from __future__ import annotations

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .motion import _warp, make_backdrop
from .transitions import smoothstep


def _font(size: int, font_path: str | None):
    return ImageFont.truetype(font_path, size) if font_path else ImageFont.load_default(size)


def _width(text: str, font, tracking: float) -> float:
    if not tracking:
        return font.getlength(text)
    return sum(font.getlength(c) for c in text) + tracking * max(0, len(text) - 1)


def _wrap(text: str, font, tracking: float, limit: float) -> list[str]:
    lines: list[str] = []
    for word in text.split():
        joined = f"{lines[-1]} {word}" if lines else word
        if lines and _width(joined, font, tracking) <= limit:
            lines[-1] = joined
        else:
            lines.append(word)
    return lines


def _set_text(text: str, size: int, spacing: float, limit: float, max_lines: int,
              font_path: str | None):
    """Largest setting of ``text`` that fits; returns (font, tracking, lines)."""
    while True:
        font = _font(size, font_path)
        # Letter-spacing would break joined scripts such as Arabic or Devanagari.
        tracking = size * spacing if all(ord(c) < 0x250 for c in text) else 0.0
        lines = _wrap(text, font, tracking, limit)
        fits = len(lines) <= max_lines and all(_width(l, font, tracking) <= limit for l in lines)
        if fits or size <= 14:
            return font, tracking, lines[:max_lines]
        size = int(size * 0.92)


def text_layer(frame_w: int, frame_h: int, title: str, subtitle: str | None,
               font_path: str | None) -> np.ndarray:
    """Centred white text as a single-channel coverage mask."""
    mask = Image.new("L", (frame_w, frame_h))
    draw = ImageDraw.Draw(mask)
    base, limit = min(frame_w, frame_h), frame_w * 0.8
    blocks = [(*_set_text(title, round(base * 0.085), 0.10, limit, 3, font_path), 255)]
    if subtitle:
        blocks.append((*_set_text(subtitle, round(base * 0.032), 0.18, limit, 2, font_path), 215))

    heights = [len(lines) * font.size * 1.25 for font, _, lines, _ in blocks]
    gap = base * 0.075 if len(blocks) > 1 else 0
    y = (frame_h - sum(heights) - gap) / 2
    for index, ((font, tracking, lines, level), height) in enumerate(zip(blocks, heights)):
        for n, line in enumerate(lines):
            x = (frame_w - _width(line, font, tracking)) / 2
            middle = y + (n + 0.5) * font.size * 1.25
            if tracking:
                for char in line:
                    draw.text((x, middle), char, fill=level, font=font, anchor="lm")
                    x += font.getlength(char) + tracking
            else:
                draw.text((x, middle), line, fill=level, font=font, anchor="lm")
        y += height
        if index == 0 and gap:
            rule = base * 0.05
            draw.rectangle((frame_w / 2 - rule, y + gap / 2, frame_w / 2 + rule,
                            y + gap / 2 + max(1, base // 540)), fill=190)
            y += gap
    return np.asarray(mask)


class CardShot:
    """A title or closing card. Same interface as ``PhotoShot``."""

    def __init__(self, photo: np.ndarray, size: tuple[int, int], title: str,
                 subtitle: str | None, font_path: str | None, seconds: float):
        self.size, self.seconds = size, seconds
        self.backdrop = make_backdrop(photo, *size, level=0.42)
        self.text = text_layer(*size, title, subtitle, font_path)

    def render(self, p: float) -> np.ndarray:
        frame = _warp(self.backdrop, 0.93 + 0.07 * p, 0, 0, self.size, cv2.BORDER_REPLICATE)
        visible = smoothstep((p * self.seconds - 0.35) / 0.9)
        if visible <= 0:
            return frame
        text = _warp(self.text, 0.97 + 0.05 * p, 0, 0, self.size, cv2.BORDER_CONSTANT)
        layer = cv2.cvtColor(cv2.convertScaleAbs(text, alpha=visible), cv2.COLOR_GRAY2BGR)
        return cv2.add(layer, cv2.multiply(frame, cv2.bitwise_not(layer), scale=1 / 255))
