"""Afterflash aftermovie engine: photographs in, cinematic recap video out."""

from .renderer import RESOLUTION_PRESETS, generate_aftermovie
from .styles import STYLES

__all__ = ["RESOLUTION_PRESETS", "STYLES", "generate_aftermovie"]
