"""Where a call's files live, and how they are removed.

Every path is built from the call id (a server-made hex string) and fixed names, never from
anything the client sent, so a path outside DATA_DIR cannot be formed.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from .config import get_settings

_ID = re.compile(r"^[0-9a-f]{16,32}$")
ALLOWED_EXT = ("mp4", "mov", "webm", "mkv", "m4a", "mp3", "wav")


def _safe_id(value: str) -> str:
    if not _ID.match(value):
        raise ValueError("bad id")
    return value


def call_dir(call_id: str) -> Path:
    return get_settings().uploads_dir / _safe_id(call_id)


def chunk_dir(call_id: str) -> Path:
    return call_dir(call_id) / "chunks"


def chunk_path(call_id: str, n: int) -> Path:
    return chunk_dir(call_id) / f"{int(n):06d}.part"


def source_path(call_id: str, ext: str) -> Path:
    if ext not in ALLOWED_EXT:
        raise ValueError("bad extension")
    return call_dir(call_id) / f"source.{ext}"


def work_dir(call_id: str) -> Path:
    """Engine caches, including the wav. Under uploads so the api can delete what the worker
    wrote (they share only the uploads and clips volumes)."""
    return call_dir(call_id) / "work"


def clips_dir(call_id: str) -> Path:
    return get_settings().clips_dir / _safe_id(call_id)


def clip_path(call_id: str, moment_id: str) -> Path:
    return clips_dir(call_id) / f"{_safe_id(moment_id)}.mp4"


def delete_raw(call_id: str) -> None:
    """Source file, wav and engine caches. Clips stay."""
    shutil.rmtree(call_dir(call_id), ignore_errors=True)


def delete_all_files(call_id: str) -> None:
    shutil.rmtree(call_dir(call_id), ignore_errors=True)
    shutil.rmtree(clips_dir(call_id), ignore_errors=True)


def _tree_bytes(root: Path, skip: Path | None = None) -> int:
    total = 0
    if not root.is_dir():
        return 0
    for p in root.rglob("*"):
        if skip is not None and p.is_relative_to(skip):
            continue
        try:
            if p.is_file() and not p.is_symlink():
                total += p.stat().st_size
        except OSError:  # removed while counting
            continue
    return total


def bytes_stored(call_id: str) -> int:
    """What a call holds on disk for the user quota: chunks, the assembled source and clips.
    The engine work folder is left out: it is temporary and not the user's upload."""
    return _tree_bytes(call_dir(call_id), skip=work_dir(call_id)) + _tree_bytes(
        clips_dir(call_id))


def is_call_id(name: str) -> bool:
    return bool(_ID.match(name))


def ext_from_filename(name: str | None) -> str | None:
    if not name or "." not in name:
        return None
    ext = name.rsplit(".", 1)[1].strip().lower()
    return ext if ext in ALLOWED_EXT else None
