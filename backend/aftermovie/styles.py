"""Creative styles: pacing, camera, transitions and colour treatment."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Style:
    name: str
    # Pacing, in seconds.
    min_shot: float
    ideal_shot: float
    max_shot: float
    transition: float
    rhythm: float  # random variation of shot length, 0.1 = +/-10%
    # Camera.
    zoom: float  # extra magnification at the tight end of a move
    pan_speed: float  # fraction of the frame travelled per second, at most
    moves: dict[str, float]
    # Relative weight of each transition.
    transitions: dict[str, float]
    # Colour: 1.0 / 0.0 are neutral.
    contrast: float = 0.0
    saturation: float = 1.0
    warmth: float = 0.0
    vignette: float = 0.0
    # Whole-film fades, in seconds.
    fade_in: float = 0.8
    fade_out: float = 1.2
    uppercase_titles: bool = True


STYLES: dict[str, Style] = {
    "cinematic": Style(
        name="cinematic",
        min_shot=1.9, ideal_shot=3.0, max_shot=5.0, transition=0.9, rhythm=0.12,
        zoom=0.10, pan_speed=0.035,
        moves={"push_in": 3, "pull_out": 2, "pan_left": 2, "pan_right": 2,
               "tilt_up": 1, "tilt_down": 1, "drift": 2},
        transitions={"crossfade": 5, "zoom_dissolve": 2, "soft_wipe": 2,
                     "focus_dissolve": 2, "dip_black": 1},
        contrast=0.22, saturation=1.06, warmth=0.03, vignette=0.28,
        fade_in=1.0, fade_out=1.6,
    ),
    "energetic": Style(
        name="energetic",
        min_shot=0.8, ideal_shot=1.4, max_shot=2.4, transition=0.34, rhythm=0.18,
        zoom=0.14, pan_speed=0.08,
        moves={"push_in": 4, "pull_out": 3, "pan_left": 2, "pan_right": 2,
               "drift": 2},
        transitions={"whip": 3, "zoom_dissolve": 3, "crossfade": 3, "glow": 1},
        contrast=0.30, saturation=1.16, vignette=0.15,
        fade_in=0.3, fade_out=0.8,
    ),
    "minimal": Style(
        name="minimal",
        min_shot=2.4, ideal_shot=4.0, max_shot=6.0, transition=1.1, rhythm=0.0,
        zoom=0.05, pan_speed=0.015,
        moves={"push_in": 3, "pull_out": 3, "drift": 1},
        transitions={"crossfade": 5, "focus_dissolve": 1, "dip_black": 1},
        fade_in=1.0, fade_out=1.5, uppercase_titles=False,
    ),
    "documentary": Style(
        name="documentary",
        min_shot=2.4, ideal_shot=4.2, max_shot=7.0, transition=0.8, rhythm=0.10,
        zoom=0.08, pan_speed=0.03,
        moves={"push_in": 2, "pull_out": 1, "pan_left": 3, "pan_right": 3,
               "tilt_up": 2, "tilt_down": 2},
        transitions={"crossfade": 5, "dip_black": 2, "soft_wipe": 1},
        contrast=0.10, saturation=0.90, vignette=0.12,
        fade_in=0.8, fade_out=1.4, uppercase_titles=False,
    ),
}
