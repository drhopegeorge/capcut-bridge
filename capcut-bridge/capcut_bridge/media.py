"""Reads media file details with ffprobe."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".heic", ".tif", ".tiff"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".aiff", ".aif"}


class MediaError(Exception):
    pass


def ffprobe_path() -> str | None:
    found = shutil.which("ffprobe")
    if found:
        return found
    for candidate in ("/opt/homebrew/bin/ffprobe", "/usr/local/bin/ffprobe"):
        if Path(candidate).exists():
            return candidate
    return None


def probe(path: str | Path) -> dict:
    """Return kind, duration (seconds), width, height, fps and has_audio for a file."""
    p = Path(path).expanduser()
    if not p.is_file():
        raise MediaError(f"File not found: {p}")
    exe = ffprobe_path()
    if not exe:
        raise MediaError("ffprobe is not installed. On a Mac run: brew install ffmpeg")
    out = subprocess.run(
        [exe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(p)],
        capture_output=True, text=True,
    )
    if out.returncode != 0:
        raise MediaError(f"ffprobe could not read {p.name}: {out.stderr.strip()}")
    info = json.loads(out.stdout or "{}")
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    ext = p.suffix.lower()

    if ext in IMAGE_EXTS:
        kind = "image"
    elif video is not None and ext not in AUDIO_EXTS:
        # Cover art in an mp3 shows up as a video stream; the extension check above skips it.
        kind = "video"
    elif audio is not None:
        kind = "audio"
    else:
        raise MediaError(f"{p.name} has no video or audio CapCut can use")

    duration = None
    for src in (info.get("format", {}), video or {}, audio or {}):
        try:
            duration = float(src["duration"])
            break
        except (KeyError, TypeError, ValueError):
            continue

    width = height = None
    fps = None
    if video is not None:
        width, height = int(video.get("width") or 0), int(video.get("height") or 0)
        rotation = _rotation(video)
        if rotation in (90, 270):
            width, height = height, width
        rate = video.get("avg_frame_rate") or video.get("r_frame_rate") or "0/1"
        try:
            num, den = rate.split("/")
            fps = round(float(num) / float(den), 3) if float(den) else None
        except ValueError:
            fps = None

    if kind in ("video", "audio") and not duration:
        raise MediaError(f"Could not read the length of {p.name}")

    return {
        "path": str(p.resolve()),
        "kind": kind,
        "duration": round(duration, 3) if duration else None,
        "width": width,
        "height": height,
        "fps": fps if kind == "video" else None,
        "has_audio": audio is not None,
    }


def _rotation(stream: dict) -> int:
    rot = stream.get("tags", {}).get("rotate")
    if rot is None:
        for side in stream.get("side_data_list", []) or []:
            if "rotation" in side:
                rot = side["rotation"]
                break
    try:
        return abs(int(float(rot))) % 360
    except (TypeError, ValueError):
        return 0
