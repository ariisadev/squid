"""Deterministic thumbnail analysis and event photo selection."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from math import ceil, log
from pathlib import Path
import re

import cv2
import numpy as np
from PIL import Image, ImageOps

from backend.contracts import Analysis, Decision, Frame, Insight, Progress


_BURST_SECONDS = 4
_AUTO_LIMIT = 36
_PREFERENCE_CUES = (
    ("brightness", "bright frames", r"bright(?:er)?|light and airy"),
    ("darkness", "low-light frames", r"dark(?:er)?|moody|low[- ]light"),
    ("warmth", "warm tones", r"warm(?:er)?|golden tones?"),
    ("coolness", "cool tones", r"cool(?:er)?"),
    ("color", "strong color", r"colou?rful|vibrant|saturated|strong colou?r"),
    ("muted", "muted colors", r"muted|subdued|monochrome|black and white"),
    ("landscape", "horizontal framing", r"horizontal|landscape|wide shots?"),
    ("portrait", "vertical framing", r"vertical|portrait orientation"),
    ("faces", "visible faces", r"people|faces?|candids?|reactions?|portraits?(?! orientation)"),
    ("groups", "multiple visible faces", r"groups?(?: of people| shots?| photos?| portraits?)"),
    ("detail", "sharp detail", r"sharp(?:er)?|crisp|detail(?:ed|s)?"),
    ("contrast", "strong contrast", r"contrasty|high[- ]contrast|strong contrast"),
    ("opening", "opening moments", r"opening|early|beginning|arrival"),
    ("closing", "closing moments", r"closing|late|ending|finale"),
)
_NEGATION = re.compile(r"\b(?:avoid|less|fewer|skip|exclude|no|without)\b")
_PREFERENCE_SEPARATOR = re.compile(r"[,.;!?]|\b(?:but|rather than|instead of)\b")


@dataclass(frozen=True)
class _Photo:
    quality: float
    sharpness: float
    exposure: float
    contrast: float
    brightness: float
    color: float
    warmth: float
    aspect: float
    faces: int
    pixels: np.ndarray
    image_hash: np.ndarray
    colors: np.ndarray


def _bounded(value: float) -> float:
    return min(1.0, max(0.0, float(value)))


def _preferences(text: str) -> list[tuple[str, str, bool]]:
    preferences = []
    text = text.lower()
    for metric, label, pattern in _PREFERENCE_CUES:
        match = re.search(rf"\b(?:{pattern})\b", text)
        if match:
            clause = _PREFERENCE_SEPARATOR.split(text[:match.start()])[-1]
            preferences.append((metric, label, bool(_NEGATION.search(clause))))
    return preferences


def _describe(path: Path, detector: cv2.CascadeClassifier | None) -> _Photo:
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
    aspect = log(image.width / image.height)
    image.thumbnail((320, 320), Image.Resampling.LANCZOS)
    rgb = np.asarray(image)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    sharpness = float(cv2.Laplacian(gray, cv2.CV_32F).var())
    contrast = _bounded(gray.std() / 66)
    brightness = float(gray.mean() / 255)
    center = abs(float(np.median(gray) / 255) - 0.5)
    shadows = float((gray <= 12).mean())
    highlights = float((gray >= 243).mean())
    exposure = _bounded(1 - 1.45 * max(center - 0.19, 0) - 0.65 * (shadows ** 0.75 + highlights ** 0.75))
    quality = 0.56 * sharpness / (sharpness + 85) + 0.33 * exposure + 0.11 * contrast

    rgb_small = cv2.resize(rgb, (12, 12), interpolation=cv2.INTER_AREA)
    hue, saturation, _ = cv2.split(cv2.cvtColor(rgb_small, cv2.COLOR_RGB2HSV))
    saturation = saturation.astype(np.float32).ravel() / 255
    color = _bounded(saturation.mean() * 1.6)
    chromatic = np.bincount(hue.ravel() // 15, weights=saturation, minlength=12)
    colors = np.append(chromatic, (1 - saturation).sum()).astype(np.float32) / saturation.size
    pixels = rgb_small.astype(np.float32).ravel() / 255
    warmth = _bounded(0.5 + 2.4 * (pixels[::3].mean() - pixels[2::3].mean()))

    sample = cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    coefficients = cv2.dct(sample)[:8, :8].ravel()[1:]
    image_hash = coefficients > np.median(coefficients)
    faces = 0
    if detector is not None:
        faces = len(detector.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(28, 28)))
    return _Photo(quality, sharpness, exposure, contrast, brightness, color, warmth, aspect, faces, pixels, image_hash, colors)


def _capture_time(value: str | None) -> float:
    if value:
        try:
            time = datetime.fromisoformat(value)
            return (time if time.tzinfo else time.replace(tzinfo=timezone.utc)).timestamp()
        except ValueError:
            pass
    return np.nan


def _timeline(times: np.ndarray) -> np.ndarray:
    gaps = np.diff(times)
    known = np.isfinite(gaps) & (gaps > 0)
    weights = np.ones(len(gaps), dtype=np.float64)
    if known.any():
        weights[known] += np.minimum(3, gaps[known] / np.median(gaps[known]))
    locations = np.r_[0.0, weights.cumsum()]
    return locations / locations[-1] if locations[-1] else np.full(len(times), 0.5)


def _group(
    frames: list[Frame], photos: list[_Photo], times: np.ndarray, progress: Progress,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    progress("group", 0)
    count = len(frames)
    groups = np.arange(count)
    relationships = np.zeros((count, count), dtype=np.uint8)
    distances = np.zeros((count, count), dtype=np.float32)
    pixels = np.array([photo.pixels for photo in photos])
    hashes = np.array([photo.image_hash for photo in photos])
    colors = np.array([photo.colors for photo in photos])
    aspects = np.array([photo.aspect for photo in photos])
    digests: dict[str, int] = {}
    for index, frame in enumerate(frames):
        pixel_distance = np.abs(pixels[:index] - pixels[index]).mean(axis=1)
        hash_distance = (hashes[:index] != hashes[index]).sum(axis=1)
        color_distance = np.abs(colors[:index] - colors[index]).sum(axis=1) * 0.5
        visual_distance = 0.7 * np.minimum(1, pixel_distance / 0.28) + 0.3 * color_distance
        distances[index, :index] = distances[:index, index] = visual_distance

        comparable = np.abs(aspects[:index] - aspects[index]) <= 0.17
        near = (pixel_distance <= 0.027) | ((hash_distance <= 9) & (pixel_distance <= 0.115))
        similar = (pixel_distance <= 0.098) | ((hash_distance <= 18) & (pixel_distance <= 0.185))
        burst = (np.abs(times[:index] - times[index]) <= _BURST_SECONDS) & similar
        relationship = np.where(comparable, np.where(near, 2, burst), 0)
        relationships[index, :index] = relationships[:index, index] = relationship

        exact = digests.get(frame.digest) if frame.digest else None
        if exact is not None:
            groups[index] = groups[exact]
        else:
            # Compare to group anchors to keep a long burst from drifting into a different scene.
            anchors = np.flatnonzero((groups[:index] == np.arange(index)) & (relationship > 0))
            if anchors.size:
                order = np.lexsort((pixel_distance[anchors], -relationship[anchors]))
                groups[index] = anchors[order[0]]
            if frame.digest:
                digests[frame.digest] = index
        progress("group", (index + 1) / count)
    if not count:
        progress("group", 1)
    return groups, distances, relationships


def _preference_score(
    photo: _Photo, time: float, preferences: list[tuple[str, str, bool]],
) -> tuple[float, str | None]:
    values = {
        "brightness": _bounded((photo.brightness - 0.15) / 0.65),
        "darkness": _bounded((0.8 - photo.brightness) / 0.65),
        "warmth": photo.warmth,
        "coolness": 1 - photo.warmth,
        "color": photo.color,
        "muted": 1 - photo.color,
        "landscape": _bounded(0.5 + photo.aspect / 1.1),
        "portrait": _bounded(0.5 - photo.aspect / 1.1),
        "faces": 0.9 if photo.faces else 0.4,
        "groups": _bounded(0.38 + 0.15 * photo.faces),
        "detail": photo.sharpness / (photo.sharpness + 85),
        "contrast": photo.contrast,
        "opening": 1 - time,
        "closing": time,
    }
    scores = [1 - values[cue] if negative else values[cue] for cue, _, negative in preferences]
    best_label = max(
        ((values[cue], label) for cue, label, negative in preferences if not negative),
        default=(0.0, None),
    )
    return float(np.mean(scores)) if scores else 0.5, best_label[1] if best_label[0] >= 0.65 else None


def _select(
    frames: list[Frame], groups: np.ndarray, distances: np.ndarray,
    timeline: np.ndarray, priority: np.ndarray, options: Analysis, progress: Progress,
) -> tuple[set[int], set[int]]:
    progress("select", 0)
    selected = {index for index, frame in enumerate(frames) if frame.override is True}
    varied = set()
    used = set(groups[list(selected)])
    eligible = np.array([frame.override is None and group not in used for frame, group in zip(frames, groups)])
    available = len(set(groups[eligible]))
    automatic = min(_AUTO_LIMIT, ceil((available + len(used)) * 0.5))
    requested = options.target_count if options.target_count is not None else automatic
    remaining = min(available, max(0, requested - len(selected)))

    novelty = np.min(distances[:, sorted(selected)], axis=1) if selected else np.full(len(frames), 0.5)
    coverage = np.full(len(frames), 1.0)
    for index in selected:
        coverage = np.minimum(coverage, np.abs(timeline - timeline[index]))
    for step in range(remaining):
        # The nearest selected frame measures the coverage already represented in the story.
        time_bonus = np.minimum(1, coverage * 2.8) if selected else np.full(len(frames), 0.5)
        visual_bonus = np.minimum(1, novelty * 1.6)
        score = priority + 0.19 * time_bonus + 0.16 * visual_bonus
        index = int(np.argmax(np.where(eligible, score, -np.inf)))
        if selected and novelty[index] >= 0.30:
            varied.add(index)
        selected.add(index)
        eligible &= groups != groups[index]
        coverage = np.minimum(coverage, np.abs(timeline - timeline[index]))
        novelty = np.minimum(novelty, distances[index]) if len(selected) > 1 else distances[index].copy()
        progress("select", (step + 1) / remaining)
    if not remaining:
        progress("select", 1)
    return selected, varied


def curate(
    frames: list[Frame], options: Analysis,
    insights: dict[str, Insight] | Callable[[list[Frame]], dict[str, Insight]], progress: Progress,
) -> dict[str, Decision]:
    """Score chronological thumbnails and recommend a varied set of event moments."""
    progress("analyze", 0)
    preferences = _preferences(options.preferences)
    detector = None
    if any(cue in {"faces", "groups"} for cue, _, _ in preferences):
        model = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        if model.is_file():
            detector = cv2.CascadeClassifier(str(model))
    photos = []
    for index, frame in enumerate(frames):
        photos.append(_describe(frame.thumb, detector))
        progress("analyze", (index + 1) / len(frames))
    if not frames:
        progress("analyze", 1)
        progress("group", 0)
        progress("group", 1)
        progress("select", 0)
        progress("select", 1)
        return {}

    times = np.array([_capture_time(frame.captured_at) for frame in frames])
    timeline = _timeline(times)
    groups, distances, relationships = _group(frames, photos, times, progress)
    # Spend the semantic budget after grouping. Show Claude the strongest
    # eligible member of each burst, never a manually rejected frame.
    if callable(insights):
        representatives = {}
        for index, group in enumerate(groups):
            if frames[index].override is False:
                continue
            best = representatives.get(group)
            if best is None or photos[index].quality > photos[best].quality:
                representatives[group] = index
        sample = [frames[i] for i in sorted(representatives.values())]
        insights = insights(sample) if options.allow_ai and sample else {}
    scores = []
    labels = []
    moments = []
    for index, (frame, photo) in enumerate(zip(frames, photos)):
        neighborhood = slice(max(0, index - 4), index + 5)
        neighbors = groups[neighborhood] != groups[index]
        local_distances = distances[index, neighborhood][neighbors]
        novelty = min(1, float(np.median(local_distances)) * 1.5) if local_distances.size else 0.5
        significance = 0.47 * novelty + 0.37 * photo.contrast + 0.16 * photo.color
        insight = insights.get(frame.id) if options.allow_ai else None
        if insight:
            significance = 0.36 * significance + 0.64 * insight.significance
        preference, label = _preference_score(photo, timeline[index], preferences)
        scores.append((significance, preference))
        labels.append(label)
        moments.append(insight.moment.strip() if insight else "")
    scores = np.asarray(scores)
    priority = 0.57 * np.array([photo.quality for photo in photos]) + 0.23 * scores[:, 0] + 0.23 * scores[:, 1]
    # Repeated labels from the semantic sample indicate another view of the
    # same action. Keep its actual visual distance for local-only photos.
    for index, moment in enumerate(moments):
        if moment:
            for other in range(index):
                if moments[other].casefold() == moment.casefold():
                    distances[index, other] = distances[other, index] = min(distances[index, other], 0.06)
    selected, varied = _select(frames, groups, distances, timeline, priority, options, progress)

    # A user can clear a manual keep/reject after a new analysis. Retain the
    # unconstrained recommendation without paying to decode or score again.
    unforced = selected
    if any(frame.override is not None for frame in frames):
        automatic = [replace(frame, override=None) for frame in frames]
        unforced, _ = _select(automatic, groups, distances, timeline, priority, options,
                              lambda stage, _: progress(stage, 1))

    selected_by_group: dict[int, list[int]] = {}
    for index in sorted(selected):
        selected_by_group.setdefault(groups[index], []).append(index)
    decisions = {}
    for index, (frame, photo) in enumerate(zip(frames, photos)):
        significance, preference = scores[index]
        metrics = {
            "quality": round(photo.quality, 4),
            "sharpness": round(photo.sharpness, 2),
            "exposure": round(photo.exposure, 4),
            "significance": round(float(significance), 4),
        }
        if preferences:
            metrics["preference"] = round(float(preference), 4)
        reasons = []
        if frame.override is True:
            reasons.append("Kept manually")
        elif frame.override is False:
            reasons.append("Rejected manually")
        elif index in selected:
            if photo.quality >= 0.64:
                reasons.append("Strong technical quality")
            if len(frames) > 1 and timeline[index] <= 0.2:
                reasons.append("Opening coverage")
            elif len(frames) > 1 and timeline[index] >= 0.8:
                reasons.append("Closing coverage")
            elif index in varied:
                reasons.append("Visual variety")
            if labels[index]:
                reasons.append(f"Preference match for {labels[index]}")
            if not reasons:
                reasons.append("Chronological coverage")
        else:
            representatives = selected_by_group.get(groups[index], [])
            if representatives:
                if frame.digest and any(frames[other].digest == frame.digest for other in representatives):
                    reasons.append("Exact duplicate of a selected photo")
                elif any(relationships[index, other] == 2 for other in representatives):
                    reasons.append("Near-duplicate of a selected photo")
                else:
                    reasons.append("Another photo from this group was selected")
            elif photo.exposure < 0.35:
                reasons.append("Heavy shadow or highlight clipping")
            elif photo.sharpness < 12:
                reasons.append("Limited sharp detail")
            else:
                reasons.append("Outside the selection target")
        if moments[index]:
            reasons.append(moments[index])
        decisions[frame.id] = Decision(metrics, frames[groups[index]].id, index in selected, reasons,
                                       index in unforced if frame.override is not None else None)
    return decisions
