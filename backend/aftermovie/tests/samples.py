"""Procedurally generated event scenes and music, free of any rights issues.

    python -m backend.aftermovie.tests.samples OUTPUT_FOLDER
"""

from __future__ import annotations

import os
import sys
import wave

import cv2
import numpy as np
from PIL import Image

SHAPES = [(2400, 1600), (2400, 1600), (1600, 2400), (2400, 1350), (2000, 1500), (1600, 2400),
          (2400, 1600), (1800, 1800), (2400, 1600), (3000, 1300), (2400, 1600), (2000, 1500)]


def scene(index: int, width: int, height: int) -> np.ndarray:
    """A stage with light beams, bokeh and a silhouetted crowd (RGB)."""
    rng = np.random.default_rng(index)
    hue = int(index * 37 % 180)

    def colour(shift: int, value: int, saturation: int = 190):
        pixel = np.uint8([[[(hue + shift) % 180, saturation, value]]])
        return tuple(int(c) for c in cv2.cvtColor(pixel, cv2.COLOR_HSV2RGB)[0, 0])

    ramp = np.linspace(0, 1, height, dtype=np.float32)[:, None, None]
    image = np.float32(colour(0, 35)) * (1 - ramp) + np.float32(colour(25, 130)) * ramp
    image = np.repeat(image, width, axis=1)

    for _ in range(7):
        beam = np.zeros((height, width, 3), np.float32)
        top, foot = rng.uniform(0.1, 0.9) * width, rng.uniform(-0.1, 1.1) * width
        spread = rng.uniform(0.04, 0.1) * width
        polygon = np.int32([[top - 8, 0], [top + 8, 0], [foot + spread, height * 0.8],
                            [foot - spread, height * 0.8]])
        cv2.fillPoly(beam, [polygon], colour(int(rng.integers(-25, 50)), 120))
        image += cv2.GaussianBlur(beam, (0, 0), width / 130) * 0.8
    for _ in range(45):
        glow = int(rng.uniform(0.004, 0.022) * width)
        centre = (int(rng.uniform(0, width)), int(rng.uniform(0, 0.65) * height))
        overlay = image.copy()
        cv2.circle(overlay, centre, glow, colour(int(rng.integers(-20, 60)), 255, 110), -1, cv2.LINE_AA)
        image = cv2.addWeighted(overlay, 0.45, image, 0.55, 0)

    for row, (level, shade) in enumerate(((0.76, 34), (0.84, 20), (0.93, 8))):
        head = width * (0.016 + row * 0.006)
        for x in np.arange(-head, width + head, head * 2.6):
            x += rng.uniform(-0.5, 0.5) * head
            y = height * level + rng.uniform(-1, 1) * head
            tone = colour(10, shade)
            cv2.circle(image, (int(x), int(y)), int(head), tone, -1, cv2.LINE_AA)
            cv2.ellipse(image, (int(x), int(y + head * 3.4)), (int(head * 1.9), int(head * 2.6)),
                        0, 0, 360, tone, -1, cv2.LINE_AA)
            if rng.random() < 0.3:
                hand = (int(x + rng.uniform(-1.5, 1.5) * head), int(y - head * 3.5))
                cv2.line(image, (int(x + head), int(y + head * 2)), hand, tone,
                         int(head * 0.6), cv2.LINE_AA)
        cv2.rectangle(image, (0, int(height * level + head * 3)), (width, height), colour(10, shade), -1)
    image += rng.normal(0, 2.5, image.shape)
    return np.clip(image, 0, 255).astype(np.uint8)


def write_photos(folder: str, shapes=SHAPES) -> list[str]:
    os.makedirs(folder, exist_ok=True)
    paths = []
    for index, (width, height) in enumerate(shapes):
        path = os.path.join(folder, f"event_{index + 1:02d}.jpg")
        Image.fromarray(scene(index, width, height)).save(path, quality=92)
        paths.append(path)
    return paths


def write_music(path: str, seconds: float, bpm: float = 100, rate: int = 44100) -> list[float]:
    """Simple house groove with pads. Returns the true beat times."""
    t = np.arange(int(seconds * rate)) / rate
    beat = 60 / bpm
    chords = ((220, 277.2, 329.6), (185, 220, 277.2), (146.8, 220, 293.7), (164.8, 246.9, 329.6))
    pad = np.zeros_like(t)
    bar = (t // (beat * 4)).astype(int) % 4
    for n, chord in enumerate(chords):
        for note in chord:
            pad += (bar == n) * np.sin(2 * np.pi * note * t)
    mix = 0.05 * pad
    noise = np.random.default_rng(1).normal(0, 1, len(t))
    phase = t % beat
    mix += 0.6 * np.sin(2 * np.pi * (45 * phase + 6 * (1 - np.exp(-phase * 30)))) * np.exp(-phase * 9)
    offbeat = (t + beat / 2) % beat
    mix += 0.06 * noise * np.exp(-offbeat * 60)
    with wave.open(path, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes((np.clip(mix, -1, 1) * 20000).astype("<i2").tobytes())
    return list(np.arange(0, seconds, beat))


if __name__ == "__main__":
    target = sys.argv[1]
    write_photos(os.path.join(target, "photos"))
    write_music(os.path.join(target, "music.wav"), 40)
    print(f"Sample photos and music written to {target}")
