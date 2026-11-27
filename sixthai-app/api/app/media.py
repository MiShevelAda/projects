"""ffprobe content checks and ffmpeg clip cutting."""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import get_settings

# Container names ffprobe reports for each allowed extension. The name the client gave is
# only a hint; the bytes must match it.
FORMATS: dict[str, set[str]] = {
    "mp4": {"mov", "mp4", "m4a", "3gp", "3g2", "mj2"},
    "mov": {"mov", "mp4", "m4a", "3gp", "3g2", "mj2"},
    "m4a": {"mov", "mp4", "m4a", "3gp", "3g2", "mj2"},
    "webm": {"matroska", "webm"},
    "mkv": {"matroska", "webm"},
    "mp3": {"mp3"},
    "wav": {"wav"},
}
# The demuxer ffprobe and ffmpeg are forced to use for each allowed extension, so a file can
# never pick its own (for example a playlist demuxer that opens other files or URLs).
DEMUXER: dict[str, str] = {"mp4": "mov", "mov": "mov", "m4a": "mov", "webm": "matroska",
                           "mkv": "matroska", "mp3": "mp3", "wav": "wav"}
# Only local files may be opened, never network or other protocols.
SAFE_INPUT = ["-protocol_whitelist", "file"]
CLIP_S = 6.0
CLIP_LEAD_S = 1.5


class MediaError(ValueError):
    """code is the API error detail; status the HTTP status the upload route answers."""

    def __init__(self, code: str, status: int = 415) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


def _input(path: Path, ext: str) -> list[str]:
    demuxer = DEMUXER.get(ext)
    if demuxer is None:
        raise MediaError("unsupported_media")
    return [*SAFE_INPUT, "-f", demuxer, "-i", f"file:{path}"]


@dataclass
class MediaInfo:
    source_type: str  # "video" or "audio"
    duration_s: float
    fps: float
    width: int
    height: int
    format_name: str

    def as_dict(self) -> dict[str, Any]:
        return {"source_type": self.source_type, "duration_s": self.duration_s,
                "fps": self.fps, "width": self.width, "height": self.height,
                "format_name": self.format_name}


def _rate(text: str | None) -> float:
    if not text or "/" not in text:
        try:
            return float(text or 0)
        except ValueError:
            return 0.0
    a, b = text.split("/", 1)
    try:
        return float(a) / float(b) if float(b) else 0.0
    except ValueError:
        return 0.0


def probe(path: Path, ext: str) -> MediaInfo:
    """Raise MediaError unless the file is a real audio or video file of the claimed type."""
    s = get_settings()
    cmd = ["ffprobe", "-v", "error", *_input(path, ext), "-show_streams", "-show_format",
           "-of", "json"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise MediaError("probe_failed") from e
    if res.returncode != 0:
        raise MediaError("unsupported_media")
    try:
        info = json.loads(res.stdout or "{}")
    except ValueError as e:
        raise MediaError("unsupported_media") from e
    fmt = info.get("format", {})
    names = set(str(fmt.get("format_name", "")).split(","))
    if not names & FORMATS.get(ext, set()):
        raise MediaError("unsupported_media")
    streams = info.get("streams", [])
    if not any(s.get("codec_type") == "audio" for s in streams):
        raise MediaError("no_audio")
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic", 0)), None)
    try:
        duration = float(fmt.get("duration") or 0.0)
    except ValueError:
        duration = 0.0
    if duration <= 0:
        raise MediaError("unsupported_media")
    if duration > s.max_media_duration_s:
        raise MediaError("media_too_long", 413)
    if video is None:
        return MediaInfo("audio", duration, 0.0, 0, 0, str(fmt.get("format_name", "")))
    width, height = int(video.get("width") or 0), int(video.get("height") or 0)
    if width > s.max_video_width or height > s.max_video_height:
        raise MediaError("resolution_too_large", 413)
    fps = _rate(video.get("avg_frame_rate")) or _rate(video.get("r_frame_rate"))
    return MediaInfo("video", duration, fps, width, height, str(fmt.get("format_name", "")))


def cut_clip(src: Path, dst: Path, start_s: float, duration_s: float | None = None) -> bool:
    """A 6 s mp4 starting a little before the moment. Returns False if ffmpeg failed."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    t0 = max(0.0, start_s - CLIP_LEAD_S)
    length = CLIP_S if duration_s is None else max(0.5, min(CLIP_S, duration_s - t0))
    tmp = dst.with_name(dst.stem + ".tmp.mp4")
    ext = src.suffix.lstrip(".").lower()
    if ext not in DEMUXER:
        return False
    cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{t0:.3f}", *_input(src, ext),
           "-t", f"{length:.3f}", "-vf", "scale=-2:'min(480,ih)'", "-c:v", "libx264",
           "-preset", "veryfast", "-crf", "28", "-pix_fmt", "yuv420p", "-c:a", "aac",
           "-b:a", "96k", "-movflags", "+faststart", "-f", "mp4", f"file:{tmp}"]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=300, check=False)
    except (OSError, subprocess.TimeoutExpired):
        tmp.unlink(missing_ok=True)
        return False
    if res.returncode != 0 or not tmp.exists():
        tmp.unlink(missing_ok=True)
        return False
    tmp.replace(dst)
    return True
