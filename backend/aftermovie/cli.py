"""Command line: ``python -m backend.aftermovie.cli photos/ -o recap.mp4``."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

from .renderer import RESOLUTION_PRESETS, generate_aftermovie
from .styles import STYLES

EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff")


def collect(inputs: list[str]) -> list[str]:
    """Expand folders in natural order (2.jpg before 10.jpg); keep file order."""
    paths = []
    for item in inputs:
        if os.path.isdir(item):
            names = [n for n in os.listdir(item)
                     if n.lower().endswith(EXTENSIONS) and not n.startswith(".")]
            names.sort(key=lambda n: [(0, int(part), "") if part.isdecimal() else (1, 0, part)
                                      for part in re.split(r"(\d+)", n.lower()) if part])
            paths += [os.path.join(item, n) for n in names]
        else:
            paths.append(item)
    return paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="aftermovie", description="Create an event recap video.")
    parser.add_argument("images", nargs="+", help="photographs and/or folders, in order")
    parser.add_argument("-o", "--output", required=True, help="output .mp4")
    parser.add_argument("-d", "--duration", type=int, default=30, help="seconds (15, 30, 60, ...)")
    parser.add_argument("-r", "--resolution", default="landscape",
                        help=f"{', '.join(RESOLUTION_PRESETS)} or WIDTHxHEIGHT")
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("-m", "--music", help="audio file")
    parser.add_argument("-s", "--style", choices=list(STYLES), default="cinematic")
    parser.add_argument("--title")
    parser.add_argument("--subtitle")
    parser.add_argument("--closing", help="text of the closing card")
    parser.add_argument("--font", help="TTF/OTF file for titles")
    parser.add_argument("--seed", type=int, default=0, help="change for a different edit")
    args = parser.parse_args(argv)

    def show(fraction: float, stage: str) -> None:
        print(f"\r{fraction:4.0%}  {stage:<24}", end="", file=sys.stderr, flush=True)

    result = generate_aftermovie(
        collect(args.images), args.output, args.duration, args.resolution, args.fps, args.music,
        args.style, show, title=args.title, subtitle=args.subtitle, closing=args.closing,
        font_path=args.font, seed=args.seed)
    print(file=sys.stderr)
    print(json.dumps(result, indent=2))
    return 0 if result["success"] else 1


if __name__ == "__main__":
    sys.exit(main())
