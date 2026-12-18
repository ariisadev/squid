"""Music analysis (tempo and beats) and the FFmpeg audio chain."""

from __future__ import annotations

import json
import math
import os
import subprocess
from dataclasses import dataclass, field

import numpy as np

SAMPLE_RATE = 22050
HOP = 256
WINDOW = 1024
BASS_BINS = 8  # up to about 150 Hz
TARGET_LUFS = -14.0  # what the major social platforms normalise to
TRUE_PEAK = -1.5
# Upmix before measuring: converting mono afterwards would lower the level.
STEREO = "aformat=channel_layouts=stereo"

# Only real audio containers: stops playlist formats from opening other files.
FORMATS = "mp3,wav,w64,flac,ogg,aac,aiff,mov,mp4,m4a,matroska,webm,asf"


class AudioError(RuntimeError):
    """The music file cannot be used."""


def input_args(path: str, seconds: float) -> list[str]:
    """Input options that loop short music and trim long music."""
    return ["-protocol_whitelist", "file", "-format_whitelist", FORMATS,
            "-stream_loop", "-1", "-t", f"{seconds:.6f}", "-i", os.path.abspath(path)]


def decode(ffmpeg: str, path: str, seconds: float) -> np.ndarray:
    """Decode exactly what will be heard in the film, as mono float samples."""
    command = [ffmpeg, "-v", "error", "-nostdin", *input_args(path, seconds),
               "-map", "0:a:0", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", "pipe:1"]
    try:
        result = subprocess.run(command, capture_output=True, timeout=180)
    except subprocess.TimeoutExpired as exc:
        raise AudioError("decoding the music timed out") from exc
    samples = np.frombuffer(result.stdout[:len(result.stdout) // 4 * 4], "<f4")
    if result.returncode or len(samples) < SAMPLE_RATE // 2:
        detail = result.stderr.decode("utf-8", "replace").strip().splitlines()
        raise AudioError("music file could not be decoded"
                         + (f": {detail[-1]}" if detail else ""))
    return np.nan_to_num(samples)


@dataclass
class BeatTrack:
    bpm: float | None = None
    times: list[float] = field(default_factory=list)
    strengths: list[float] = field(default_factory=list)  # 0..1

    @property
    def reliable(self) -> bool:
        return self.bpm is not None and len(self.times) >= 4


def onset_envelope(samples: np.ndarray) -> np.ndarray:
    """Spectral flux: how much new energy appears at each hop."""
    padded = np.pad(samples, WINDOW // 2)
    if len(padded) < WINDOW + HOP:
        return np.zeros(0)
    frames = np.lib.stride_tricks.sliding_window_view(padded, WINDOW)[::HOP]
    window = np.hanning(WINDOW).astype(np.float32)
    flux, previous = [np.zeros(1)], None
    for start in range(0, len(frames), 1024):  # chunked to bound memory
        mags = np.log1p(20 * np.abs(np.fft.rfft(frames[start:start + 1024] * window, axis=1)))
        if previous is not None:
            mags = np.vstack((previous, mags))
        rise = np.maximum(np.diff(mags, axis=0), 0)
        # A hi-hat excites every band, a kick only the lowest few. Without the
        # bass term, off-beat hats would be mistaken for the beat.
        flux.append(rise.mean(axis=1) + rise[:, 1:BASS_BINS].mean(axis=1))
        previous = mags[-1:]
    envelope = np.concatenate(flux)
    # Remove slow loudness changes; keep the spikes.
    span = int(SAMPLE_RATE / HOP)
    local = np.convolve(envelope, np.ones(span) / span, mode="same")
    return np.maximum(envelope - local, 0)


def detect_beats(samples: np.ndarray) -> BeatTrack:
    """Autocorrelation tempo estimate + dynamic-programming beat tracking."""
    envelope = onset_envelope(samples)
    rate = SAMPLE_RATE / HOP
    if len(envelope) < rate * 4 or envelope.std() < 1e-6:
        return BeatTrack()
    envelope = envelope / envelope.std()

    centred = envelope - envelope.mean()
    size = 2 ** math.ceil(math.log2(2 * len(centred)))
    spectrum = np.fft.rfft(centred, size)
    auto = np.fft.irfft(np.abs(spectrum) ** 2)[:len(centred)]
    auto /= auto[0]
    auto = np.convolve(auto, (0.25, 0.5, 0.25), mode="same")
    lags = np.arange(int(rate * 60 / 190), int(rate * 60 / 55) + 1)
    prior = np.exp(-0.5 * (np.log2(60 * rate / lags / 115) / 0.9) ** 2)
    score = auto[lags] * prior
    best = int(np.argmax(score))
    lag = int(lags[best])
    if auto[lag] < 0.1:  # no steady pulse
        return BeatTrack()
    left, mid, right = auto[lag - 1], auto[lag], auto[lag + 1]
    curvature = left - 2 * mid + right
    period = lag + (0.5 * (left - right) / curvature if curvature < 0 else 0.0)

    smooth = np.convolve(envelope, (0.25, 0.5, 0.25), mode="same")
    total, back = smooth.copy(), np.full(len(smooth), -1)
    offsets = np.arange(round(period * 0.5), round(period * 2) + 1)
    penalty = 100 * np.log(offsets / period) ** 2
    for t in range(int(offsets[0]), len(smooth)):
        usable = offsets[offsets <= t]
        candidates = total[t - usable] - penalty[:len(usable)]
        k = int(np.argmax(candidates))
        if candidates[k] > 0:
            total[t] += candidates[k]
            back[t] = t - usable[k]
    tail = max(0, len(total) - int(period) - 1)
    t, path = tail + int(np.argmax(total[tail:])), []
    while t >= 0:
        path.append(t)
        t = int(back[t])
    path.reverse()

    peak = np.array([smooth[max(0, i - 2):i + 3].max() for i in path])
    strengths = peak / max(np.percentile(peak, 95), 1e-9)
    return BeatTrack(bpm=60 * rate / period,
                     times=[i / rate for i in path],
                     strengths=[float(min(1.0, s)) for s in strengths])


def snap_to_beats(boundaries: list[float], beats: BeatTrack, min_gap: float,
                  window: float) -> tuple[list[float], int]:
    """Move interior cuts onto nearby beats, preferring accented ones.

    Returns the new boundaries and how many landed on a beat. The first and
    last boundary never move, and no shot gets shorter than ``min_gap``.
    """
    result, hits, end = [boundaries[0]], 0, boundaries[-1]
    interior = boundaries[1:-1]
    for i, cut in enumerate(interior):
        latest = end - min_gap * (len(interior) - i)
        earliest = result[-1] + min_gap
        options = [(abs(t - cut) / window - 0.6 * s, t)
                   for t, s in zip(beats.times, beats.strengths)
                   if abs(t - cut) <= window and earliest <= t <= latest]
        if options:
            result.append(min(options)[1])
            hits += 1
        else:
            result.append(min(max(cut, earliest), max(latest, earliest)))
    return [*result, end], hits


def measure_loudness(ffmpeg: str, path: str, seconds: float) -> dict | None:
    """First loudnorm pass. None means silent or unmeasurable: do not normalise."""
    command = [ffmpeg, "-hide_banner", "-nostdin", "-nostats", *input_args(path, seconds),
               "-map", "0:a:0", "-af",
               f"{STEREO},loudnorm=I={TARGET_LUFS}:TP={TRUE_PEAK}:LRA=11:print_format=json",
               "-f", "null", "-"]
    try:
        result = subprocess.run(command, capture_output=True, timeout=180)
    except subprocess.TimeoutExpired:
        return None
    text = result.stderr.decode("utf-8", "replace")
    try:
        data = json.loads(text[text.rindex("{"):text.rindex("}") + 1])
        values = {k: float(data[k]) for k in
                  ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")}
    except (ValueError, KeyError):
        return None
    if not all(map(math.isfinite, values.values())) or values["input_i"] < -70:
        return None
    return values


def filter_chain(loudness: dict | None, seconds: float, fade_in: float, fade_out: float) -> str:
    filters = [STEREO]
    if loudness:
        filters.append(
            f"loudnorm=I={TARGET_LUFS}:TP={TRUE_PEAK}:LRA=11:linear=true"
            f":measured_I={loudness['input_i']}:measured_TP={loudness['input_tp']}"
            f":measured_LRA={loudness['input_lra']}:measured_thresh={loudness['input_thresh']}"
            f":offset={loudness['target_offset']}")
    filters += [
        "aresample=48000",
        f"afade=t=in:d={fade_in:.3f}",
        f"afade=t=out:st={seconds - fade_out:.3f}:d={fade_out:.3f}",
        f"apad=whole_dur={seconds:.6f}",
        f"atrim=duration={seconds:.6f}",
    ]
    return ",".join(filters)
