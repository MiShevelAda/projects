"""Audio and video helpers built on ffmpeg and ffprobe."""
from __future__ import annotations

import json
import os
import subprocess
from fractions import Fraction


def _run(cmd: list[str]) -> str:
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed: {res.stderr.strip()[-500:]}")
    return res.stdout


NO_AUDIO_MESSAGE = "This file has no sound track. SixthAI needs the audio of the call."


class NoAudioTrackError(ValueError):
    """The media file has no audio stream, so there is nothing to transcribe."""

    def __init__(self, message: str = NO_AUDIO_MESSAGE):
        super().__init__(message)


def _duration(path: str) -> float:
    out = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "json", path])
    value = json.loads(out).get("format", {}).get("duration")
    return float(value) if value is not None else 0.0


def extract_audio(src: str, dst_wav: str) -> float:
    """Extract 16 kHz mono 16-bit wav from any media file. Returns duration in seconds.

    Raises NoAudioTrackError (a ValueError) when the file has no audio stream; without this
    check ffmpeg fails with "Output file does not contain any stream".

    Written to a temporary file first and renamed, so an interrupted run never leaves a
    half-written wav that a later run would trust.
    """
    if not probe(src)["has_audio"]:
        raise NoAudioTrackError()
    tmp = dst_wav + ".tmp"
    try:
        _run(["ffmpeg", "-y", "-v", "error", "-i", src, "-vn", "-ac", "1", "-ar", "16000",
              "-c:a", "pcm_s16le", "-f", "wav", tmp])
        os.replace(tmp, dst_wav)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return _duration(dst_wav)


def _parse_rate(text: str | None) -> float:
    if not text:
        return 0.0
    try:
        return float(Fraction(text))
    except (ValueError, ZeroDivisionError):
        return 0.0


def probe(src: str) -> dict:
    """Return fps, width, height, duration (s), has_video and has_audio for a media file."""
    out = _run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", src])
    info = json.loads(out)
    video = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"
                  and s.get("disposition", {}).get("attached_pic", 0) == 0), None)
    duration = info.get("format", {}).get("duration")
    if duration is None and video is not None:
        duration = video.get("duration")
    result: dict = {
        "fps": 0.0, "width": 0, "height": 0,
        "duration": float(duration) if duration is not None else 0.0,
        "has_video": video is not None,
        "has_audio": any(s.get("codec_type") == "audio" for s in info.get("streams", [])),
    }
    if video is not None:
        fps = _parse_rate(video.get("avg_frame_rate")) or _parse_rate(video.get("r_frame_rate"))
        result.update(fps=fps, width=int(video.get("width", 0)), height=int(video.get("height", 0)))
    return result
