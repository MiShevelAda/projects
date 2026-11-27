from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app import media, storage

ENCODE = {
    "wav": ["-c:a", "pcm_s16le"],
    "mp3": ["-c:a", "libmp3lame"],
    "m4a": ["-c:a", "aac"],
    "webm": ["-c:a", "libopus"],
    "mkv": ["-c:a", "libopus"],
}


@pytest.mark.parametrize("ext", sorted(ENCODE))
def test_probe_accepts_real_audio(tmp_path: Path, ext: str):
    out = tmp_path / f"a.{ext}"
    res = subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                          "sine=frequency=200:duration=2", *ENCODE[ext], str(out)],
                         capture_output=True, check=False)
    if res.returncode != 0:
        pytest.skip(f"ffmpeg cannot encode {ext} here")
    info = media.probe(out, ext)
    assert info.source_type == "audio" and info.duration_s > 1.5


def test_probe_mov_video(tmp_path: Path):
    out = tmp_path / "v.mov"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc=size=160x120:rate=10:duration=2", "-f", "lavfi", "-i",
                    "sine=duration=2", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", str(out)], check=True)
    info = media.probe(out, "mov")
    assert info.source_type == "video" and info.fps == 10 and info.height == 120


def test_probe_rejects_video_without_audio(tmp_path: Path):
    out = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc=size=160x120:rate=10:duration=1", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", str(out)], check=True)
    with pytest.raises(media.MediaError, match="no_audio"):
        media.probe(out, "mp4")


def test_rate_parsing():
    assert media._rate("30000/1001") == pytest.approx(29.97, 0.01)
    assert media._rate("25") == 25.0
    assert media._rate("0/0") == 0.0
    assert media._rate(None) == 0.0
    assert media._rate("x/y") == 0.0
    assert media._rate("abc") == 0.0


def test_cut_clip_failure_returns_false(tmp_path: Path):
    bad = tmp_path / "nope.mp4"
    bad.write_bytes(b"not video")
    assert media.cut_clip(bad, tmp_path / "c" / "x.mp4", 3.0) is False
    assert not list((tmp_path / "c").glob("*"))


def test_storage_refuses_bad_ids(env):
    for bad in ("../x", "ABC", "a" * 40, ""):
        with pytest.raises(ValueError):
            storage.call_dir(bad)
    with pytest.raises(ValueError):
        storage.source_path("a" * 32, "exe")
    assert storage.ext_from_filename("Call.MP4") == "mp4"
    assert storage.ext_from_filename(None) is None
