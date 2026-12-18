"""Decode the actual bytes, keep originals private and generate clean thumbnails."""
from datetime import datetime
import hashlib
from pathlib import Path
import re
import warnings

import rawpy

from fastapi import HTTPException, UploadFile
from PIL import Image

from .contracts import Record
from .database import Store, uid
from .processing.media import render

RAW_TYPES = {".dng", ".cr2", ".cr3", ".nef", ".nrw", ".arw", ".raf", ".orf", ".rw2",
             ".pef", ".srw", ".raw", ".3fr", ".rwl", ".iiq"}
MAX_RAW = 128 * 1024**2
MAX_FILE = 25 * 1024**2
MAX_PIXELS = 40_000_000


def capture_time(image: Image.Image) -> str | None:
    try:
        exif = image.getexif()
        raw = exif.get_ifd(0x8769).get(36867) or exif.get(36867) or exif.get(306)
        return datetime.strptime(raw, "%Y:%m:%d %H:%M:%S").isoformat()
    except (ValueError, KeyError, TypeError, OSError, AttributeError):
        return None


def inspect_image(path: Path, thumb: Path):
    with Image.open(path, formats=("JPEG", "PNG", "WEBP")) as image:
        if image.width * image.height > MAX_PIXELS or max(image.size) > 32768:
            raise HTTPException(413, "Decoded image dimensions exceed the limit")
        if getattr(image, "is_animated", False):
            raise HTTPException(400, "Only still photographs are supported")
        image.load()
        captured = capture_time(image)
        width, height = image.size
        if image.getexif().get(274) in (5, 6, 7, 8):
            width, height = height, width
    # Match the visible, color-managed preview even for transparent images.
    thumb.write_bytes(render(path, None, 512))
    return width, height, captured


def develop_raw(source: Path, working: Path, thumb: Path):
    # The source stays byte-identical. Cache one lossless sRGB development so
    # every preview, instruction, ZIP and video uses the same camera rendering.
    try:
        with rawpy.imread(str(source)) as raw:
            sizes = raw.sizes
            if (max(sizes.raw_width, sizes.raw_height) > 32768
                    or sizes.width * sizes.height > 64_000_000
                    or sizes.raw_width * sizes.raw_height > 72_000_000):
                raise HTTPException(413, "RAW exceeds the 64 MP development limit")
            try:
                stamp = raw.other.timestamp
                captured = stamp.isoformat() if stamp.year > 1970 else None
            except (ValueError, OverflowError, OSError):
                captured = None
            rgb = raw.postprocess(use_camera_wb=True, output_color=rawpy.ColorSpace.sRGB,
                                  output_bps=8)
        with Image.fromarray(rgb) as image:
            width, height = image.size
            if width * height > 64_000_000:
                raise HTTPException(413, "Developed RAW exceeds 64 MP")
            image.save(working, format="PNG", compress_level=1)
        del rgb
        thumb.write_bytes(render(working, None, 512))
        return width, height, captured
    except rawpy.LibRawError:
        raise HTTPException(400, "Invalid RAW or unsupported camera. Try a JPEG export.") from None


def ingest(store: Store, pid: str, files: list[UploadFile]) -> list[Record]:
    project = store.project(pid)
    if len(files) > 50 or project.photo_count + len(files) > 500:
        raise HTTPException(413, "Limit of 50 files per batch and 500 per project")
    records, created = [], []
    try:
        for upload in files:
            fid = uid()
            filename = re.split(r"[/\\]", upload.filename or "")[-1]
            filename = "".join(c for c in filename if c.isprintable())[:200]
            if filename in ("", ".", ".."):
                filename = "photo"
            source = store.root / pid / fid
            thumb = source.with_suffix(".jpg")
            is_raw = Path(filename).suffix.lower() in RAW_TYPES
            limit = MAX_RAW if is_raw else MAX_FILE
            digest = hashlib.sha256()
            with source.open("xb") as out:
                created.append(source)
                while chunk := upload.file.read(1024**2):
                    if out.tell() + len(chunk) > limit:
                        raise HTTPException(413, f"File exceeds {limit // 1024**2} MiB")
                    digest.update(chunk)
                    out.write(chunk)
            created.append(thumb)
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", Image.DecompressionBombWarning)
                    if is_raw:
                        working = source.with_suffix(".raw.png")
                        created.append(working)
                        width, height, captured = develop_raw(source, working, thumb)
                    else:
                        width, height, captured = inspect_image(source, thumb)
            except (Image.DecompressionBombError, Image.DecompressionBombWarning):
                raise HTTPException(413, "Decoded image dimensions exceed the limit") from None
            except (ValueError, SyntaxError, OSError, OverflowError, TypeError, IndexError):
                raise HTTPException(400, "Invalid or unsupported photograph") from None
            records.append(Record(id=fid, developed_raw=is_raw, project_id=pid, filename=filename, width=width,
                                  height=height, captured_at=captured, digest=digest.hexdigest()))
        with store.connection(True) as db:
            store.save(db, records)
        return records
    except Exception:
        for path in created:
            path.unlink(missing_ok=True)
        raise
