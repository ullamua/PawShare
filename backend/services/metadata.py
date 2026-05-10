#metadata stripping.

from __future__ import annotations

import io
import logging
import os
import shutil
import subprocess
import tempfile

log = logging.getLogger("pawshare.metadata")

_EXIFTOOL_MAX_BYTES = 200 * 1024 * 1024  # 200 MB
_EXIFTOOL_TIMEOUT_S = 120


def strip_bytes(data: bytes, mimetype: str, filename: str) -> bytes:
    """In-memory variant. used only for tiny files / images / PDFs."""
    m = (mimetype or "").lower()
    name = (filename or "").lower()
    try:
        if m.startswith("image/") or name.endswith((".jpg", ".jpeg", ".png", ".webp", ".tiff", ".bmp", ".gif")):
            return _strip_image(data)
        if m == "application/pdf" or name.endswith(".pdf"):
            return _strip_pdf(data)
    except Exception as e:
        log.warning("metadata strip skipped (%s): %s", mimetype or filename, e)
    return data


def strip_file_inplace(path: str, mimetype: str, filename: str) -> str:
    """disk-spool variant. mutates the file at `path` (or replaces it) and
    returns the (possibly new) path. used by the streaming upload pipeline so
    we never load multi-GB files into RAM"""
    m = (mimetype or "").lower()
    name = (filename or "").lower()
    try:
        if m.startswith("image/") or name.endswith((".jpg", ".jpeg", ".png", ".webp", ".tiff", ".bmp", ".gif")):
            with open(path, "rb") as fh:
                cleaned = _strip_image(fh.read())
            with open(path, "wb") as fh:
                fh.write(cleaned)
            return path
        if m == "application/pdf" or name.endswith(".pdf"):
            with open(path, "rb") as fh:
                cleaned = _strip_pdf(fh.read())
            with open(path, "wb") as fh:
                fh.write(cleaned)
            return path
        if m.startswith("video/") or name.endswith((".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")):
            return _strip_video(path)
        if name.endswith((".apk", ".jar", ".aab")) or m in (
            "application/vnd.android.package-archive",
            "application/java-archive",
        ):
            try:
                if os.path.getsize(path) > _EXIFTOOL_MAX_BYTES:
                    log.info("exiftool skipped: %s exceeds %d bytes",
                             os.path.basename(path), _EXIFTOOL_MAX_BYTES)
                    return path
            except OSError:
                return path
            return _strip_with_exiftool(path)
    except Exception as e:
        log.warning("metadata strip skipped (%s): %s", mimetype or filename, e)
    return path


# ---------------------------------------------------------------------------
# Internal helpers


def _strip_image(data: bytes) -> bytes:
    from PIL import Image

    img = Image.open(io.BytesIO(data))
    fmt = (img.format or "PNG").upper()

    if fmt == "GIF" or getattr(img, "is_animated", False):
        return data

    img.load()
    if img.mode in ("P", "PA"):
        img = img.convert("RGBA" if "A" in img.mode else "RGB")

    clean = Image.new(img.mode, img.size)
    clean.putdata(list(img.getdata()))

    out = io.BytesIO()
    save_kwargs: dict = {}
    if fmt == "JPEG":
        save_kwargs["quality"] = 95
        save_kwargs["exif"] = b""
    clean.save(out, format=fmt, **save_kwargs)
    return out.getvalue()


def _strip_pdf(data: bytes) -> bytes:
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(io.BytesIO(data))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.add_metadata({})
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _strip_video(path: str) -> str:
    """ffmpeg remux that drops every metadata stream. no re-encode → no
    quality loss, runs at I/O speed. container is preserved."""
    if not shutil.which("ffmpeg"):
        log.warning("ffmpeg not in PATH — video metadata strip skipped")
        return path
    ext = os.path.splitext(path)[1] or ".mp4"
    out = tempfile.NamedTemporaryFile(delete=False, suffix=".clean" + ext).name
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-i", path,
        "-map_metadata", "-1",
        "-map_chapters", "-1",
        "-c", "copy",
        out,
    ]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0:
        log.warning("ffmpeg metadata strip failed (%s): %s",
                    proc.returncode, proc.stderr.decode("utf-8", "replace")[:300])
        try: os.unlink(out)
        except OSError: pass
        return path
    os.replace(out, path)
    return path


def _strip_with_exiftool(path: str) -> str:
    if not shutil.which("exiftool"):
        log.warning("exiftool not in PATH — APK/ZIP metadata strip skipped")
        return path
    cmd = ["exiftool", "-overwrite_original", "-all=", "-q", "-q", path]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=_EXIFTOOL_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        log.warning("exiftool timed out on %s — leaving file untouched",
                    os.path.basename(path))
        return path
    except Exception as e:
        log.warning("exiftool failed on %s: %s — leaving file untouched",
                    os.path.basename(path), e)
        return path
    if proc.returncode != 0:
        # exiftool returns non-zero when format isn't writable; not fatal.
        log.info("exiftool returned %s for %s — leaving file untouched",
                 proc.returncode, os.path.basename(path))
    return path


# backwards compatibility shim (older code imported `strip`).
strip = strip_bytes
