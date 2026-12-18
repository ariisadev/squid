"""Frame transitions and the logic that keeps their order from repeating.

A transition is ``f(a, b, p, direction) -> frame`` where ``a`` and ``b`` are
uint8 BGR frames, ``p`` runs 0..1 and ``direction`` is +1 or -1. Every
transition starts on (nearly) ``a`` and ends on (nearly) ``b``, so there is no
visible pop at either end.
"""

from __future__ import annotations

import math
import random

import cv2
import numpy as np


def smoothstep(p: float) -> float:
    p = min(1.0, max(0.0, p))
    return p * p * (3 - 2 * p)


def _mix(a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray:
    return cv2.addWeighted(a, 1.0 - t, b, t, 0)


def _magnify(frame: np.ndarray, zoom: float) -> np.ndarray:
    h, w = frame.shape[:2]
    matrix = np.float64([[zoom, 0, (1 - zoom) * (w - 1) / 2],
                         [0, zoom, (1 - zoom) * (h - 1) / 2]])
    return cv2.warpAffine(frame, matrix, (w, h), flags=cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_REPLICATE)


def crossfade(a, b, p, direction=1):
    return _mix(a, b, smoothstep(p))


def dip_black(a, b, p, direction=1):
    source, level = (a, 1 - 2 * p) if p < 0.5 else (b, 2 * p - 1)
    return cv2.convertScaleAbs(source, alpha=smoothstep(level))


def zoom_dissolve(a, b, p, direction=1):
    """Camera appears to travel through the cut."""
    t = smoothstep(p)
    return _mix(_magnify(a, 1 + 0.14 * p * p), _magnify(b, 1 + 0.14 * (1 - p) ** 2), t)


def focus_dissolve(a, b, p, direction=1):
    """Rack focus: defocus, dissolve, refocus."""
    mixed = _mix(a, b, smoothstep(p))
    sigma = math.sin(math.pi * p) ** 2 * a.shape[0] / 90
    return cv2.GaussianBlur(mixed, (0, 0), sigma) if sigma > 0.3 else mixed


def soft_wipe(a, b, p, direction=1):
    """Dissolve that sweeps across the frame behind a very wide feather."""
    h, w = a.shape[:2]
    feather = 0.7
    x = np.linspace(0, 1, w, dtype=np.float32)
    if direction < 0:
        x = x[::-1]
    t = np.clip((smoothstep(p) * (1 + feather) - x) / feather, 0, 1)
    t = t * t * (3 - 2 * t)
    weight = np.ascontiguousarray(np.broadcast_to(t, (h, w)))
    return cv2.blendLinear(b, a, weight, 1.0 - weight)


def whip(a, b, p, direction=1):
    """Whip pan, motion-blurred in proportion to its speed."""
    h, w = a.shape[:2]
    shift = min(w, max(0, round(smoothstep(smoothstep(p)) * w)))
    if direction > 0:
        out = np.hstack((a[:, shift:], b[:, :shift]))
    else:
        out = np.hstack((b[:, w - shift:], a[:, :w - shift]))
    blur = int(math.sin(math.pi * p) ** 2 * w * 0.09) | 1
    return cv2.blur(out, (blur, 1)) if blur > 1 else out


def glow(a, b, p, direction=1):
    """Dissolve through a warm bloom. Kept well below a full white flash."""
    amount = 70 * math.sin(math.pi * p) ** 2
    return cv2.add(_mix(a, b, smoothstep(p)), (amount * 0.7, amount * 0.9, amount, 0))


TRANSITIONS = {
    f.__name__: f
    for f in (crossfade, dip_black, zoom_dissolve, focus_dissolve, soft_wipe, whip, glow)
}


def weighted_choice_without_pattern(
    weights: dict[str, float], history: list[str], rng: random.Random
) -> str:
    """Pick a key, avoiding direct repeats (A A) and alternation (A B A B)."""
    allowed = dict(weights)
    if len(allowed) > 1 and history:
        allowed.pop(history[-1], None)
    if len(allowed) > 1 and len(history) >= 3 and history[-1] == history[-3]:
        allowed.pop(history[-2], None)
    names = list(allowed)
    return rng.choices(names, [allowed[n] for n in names])[0]
