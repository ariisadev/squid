"""Opening and closing cards: text over a defocused photograph."""

from __future__ import annotations

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .motion import _warp, make_backdrop
from .transitions import smoothstep


class BuiltinFont:
    """OpenCV's embedded sans: accented Latin and Cyrillic, no font files needed."""

    def __init__(self, size: int):
        self.size, self.face = size, cv2.FontFace("sans")

    def _put(self, canvas: np.ndarray, x: float, baseline: float, text: str, level: int) -> float:
        end, _ = cv2.putText(canvas, text, (round(x), round(baseline)), (level,) * 3,
                             self.face, self.size, 400)
        return end[0] - round(x)

    def getlength(self, text: str) -> float:
        return self._put(np.zeros((1, 1, 3), np.uint8), 0, 0, text, 0)

    def draw(self, canvas: np.ndarray, x: float, middle: float, text: str, level: int) -> None:
        self._put(canvas, x, middle + self.size * 0.36, text, level)

    def picture(self, char: str) -> bytes:
        canvas = np.zeros((self.size * 2, self.size * 2, 3), np.uint8)
        self.draw(canvas, self.size // 2, self.size, char, 255)
        return canvas.tobytes()

    def lacks(self, char: str) -> bool:
        return char != "?" and self.picture(char) == self.picture("?")


class FileFont:
    """A TTF/OTF chosen by the caller."""

    def __init__(self, size: int, path: str):
        self.size, self.font = size, ImageFont.truetype(path, size)
        self.getlength = self.font.getlength

    def draw(self, canvas: np.ndarray, x: float, middle: float, text: str, level: int) -> None:
        image = Image.fromarray(canvas)
        ImageDraw.Draw(image).text((x, middle), text, fill=(level,) * 3, font=self.font, anchor="lm")
        canvas[:] = np.asarray(image)

    def lacks(self, char: str) -> bool:
        return bytes(self.font.getmask(char)) == bytes(self.font.getmask("\U0010ffff"))


def _font(size: int, font_path: str | None):
    return FileFont(size, font_path) if font_path else BuiltinFont(size)


def missing_characters(text: str, font_path: str | None) -> str:
    """Characters of ``text`` that the font cannot draw."""
    font = _font(40, font_path)
    return "".join(c for c in dict.fromkeys(text) if not c.isspace() and font.lacks(c))


def _width(text: str, font, tracking: float) -> float:
    if not tracking:
        return font.getlength(text)
    return sum(font.getlength(c) for c in text) + tracking * max(0, len(text) - 1)


def _split(word: str, font, tracking: float, limit: float) -> list[str]:
    """Cut a word too long for any line into pieces that fit."""
    pieces = [""]
    for char in word:
        if pieces[-1] and _width(pieces[-1] + char, font, tracking) > limit:
            pieces.append("")
        pieces[-1] += char
    return pieces


def _wrap(text: str, font, tracking: float, limit: float, split: bool) -> list[str]:
    lines: list[str] = []
    words = text.split()
    if split:
        words = [piece for word in words for piece in _split(word, font, tracking, limit)]
    for word in words:
        joined = f"{lines[-1]} {word}" if lines else word
        if lines and _width(joined, font, tracking) <= limit:
            lines[-1] = joined
        else:
            lines.append(word)
    return lines


def _set_text(text: str, size: int, spacing: float, limit: float, max_lines: int,
              font_path: str | None):
    """Largest setting of ``text`` that fits; returns (font, tracking, lines)."""
    smallest_unsplit = size * 0.45
    while True:
        font = _font(size, font_path)
        # Letter-spacing would break joined scripts such as Arabic or Devanagari.
        tracking = size * spacing if all(ord(c) < 0x250 for c in text) else 0.0
        lines = _wrap(text, font, tracking, limit, size < smallest_unsplit)
        fits = len(lines) <= max_lines and all(_width(l, font, tracking) <= limit for l in lines)
        if fits or size <= 6:
            return font, tracking, lines
        size = int(size * 0.92)


def text_layer(frame_w: int, frame_h: int, title: str, subtitle: str | None,
               font_path: str | None) -> np.ndarray:
    """Centred white text as a single-channel coverage mask."""
    canvas = np.zeros((frame_h, frame_w, 3), np.uint8)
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
                    font.draw(canvas, x, middle, char, level)
                    x += font.getlength(char) + tracking
            else:
                font.draw(canvas, x, middle, line, level)
        y += height
        if index == 0 and gap:
            rule = base * 0.05
            top, left = round(y + gap / 2), round(frame_w / 2 - rule)
            canvas[top:top + max(2, base // 540), left:round(frame_w / 2 + rule)] = 190
            y += gap
    return cv2.extractChannel(canvas, 0)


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
