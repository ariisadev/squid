"""Decode only supported audio containers into a bounded local PCM file."""
import subprocess
import tempfile
import wave
from pathlib import Path

from fastapi import HTTPException, UploadFile

from .aftermovie.renderer import find_tool
from .database import uid

FORMATS = {".mp3": "mp3", ".wav": "wav", ".flac": "flac", ".ogg": "ogg", ".m4a": "mov"}


def import_track(folder: Path, file: UploadFile) -> str:
    kind = FORMATS.get(Path(file.filename or "").suffix.lower())
    if not kind:
        raise HTTPException(400, "Choose MP3, WAV, FLAC, OGG or M4A audio.")
    program = find_tool("ffmpeg")
    if not program:
        raise HTTPException(503, "FFmpeg is required for music.")
    if file.size and file.size > 40 * 1024**2:
        raise HTTPException(413, "Music must be at most 40 MiB.")
    # Force the demuxer and decode a maximum of 60s. Never pass user filenames
    # or untrusted playlist data to the aftermovie engine.
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        target = Path(temp) / "music.wav"
        command = [program, "-nostdin", "-v", "error", "-protocol_whitelist", "file",
                   "-f", kind, "-i", "incoming", "-map", "0:a:0", "-vn", "-map_metadata", "-1",
                   "-t", "60", "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", "music.wav"]
        with (Path(temp) / "incoming").open("xb") as stream:
            while buf := file.file.read(1024**2):
                if stream.tell()+len(buf)>40*1024**2:
                    raise HTTPException(413, "Music must be at most 40 MiB.")
                stream.write(buf)
        try:
            subprocess.run(command, cwd=temp, timeout=30, check=True, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
            with wave.open(str(target), "rb") as decoded:
                if decoded.getnframes() < decoded.getframerate():
                    raise ValueError
        except (OSError, EOFError, ValueError, wave.Error, subprocess.SubprocessError):
            raise HTTPException(400, "Could not decode audio. Choose a valid track of at least one second.") from None
        music_id = uid()
        (folder / f"music-{music_id}.wav").hardlink_to(target)
        return music_id
