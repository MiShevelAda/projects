"""No audio track: a clear error, never a cryptic ffmpeg message or a traceback."""
import shutil
import subprocess

import pytest

from sixthai.audio import NO_AUDIO_MESSAGE, NoAudioTrackError, extract_audio, probe

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")


def _clip(path, audio: bool):
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
           "color=c=gray:s=64x64:d=1:r=25"]
    if audio:
        cmd += ["-f", "lavfi", "-i", "sine=frequency=220:duration=1", "-shortest"]
    else:
        cmd += ["-an"]
    subprocess.run([*cmd, "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def test_probe_reports_audio(tmp_path):
    assert probe(str(_clip(tmp_path / "silent.mp4", False)))["has_audio"] is False
    assert probe(str(_clip(tmp_path / "sound.mp4", True)))["has_audio"] is True


def test_extract_audio_raises_clear_error(tmp_path):
    src = _clip(tmp_path / "silent.mp4", False)
    with pytest.raises(NoAudioTrackError) as e:
        extract_audio(str(src), str(tmp_path / "a.wav"))
    assert isinstance(e.value, ValueError)
    assert str(e.value) == NO_AUDIO_MESSAGE
    assert not (tmp_path / "a.wav").exists() and not (tmp_path / "a.wav.tmp").exists()


def test_extract_audio_still_works_with_sound(tmp_path):
    dur = extract_audio(str(_clip(tmp_path / "sound.mp4", True)), str(tmp_path / "a.wav"))
    assert dur == pytest.approx(1.0, abs=0.1)


def test_run_prints_message_without_traceback(tmp_path, capsys):
    from sixthai.run import main

    src = _clip(tmp_path / "silent.mp4", False)
    code = main([str(src), "--out", str(tmp_path / "out")])
    err = capsys.readouterr().err
    assert code == 2
    assert NO_AUDIO_MESSAGE in err and "Traceback" not in err
