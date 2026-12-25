"""A failing ffmpeg is reported as ffmpeg failing, in Korean, not as an unreadable song (#95)."""

import sys
import wave

import pytest

from coverlyric import media


@pytest.fixture(autouse=True)
def fresh_ffmpeg():
    media.ffmpeg.cache_clear()
    yield
    media.ffmpeg.cache_clear()


def tone(path):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x10" * 8000)
    return path


def test_a_program_that_is_not_ffmpeg_is_named_as_the_fault(tmp_path, monkeypatch):
    song = tone(tmp_path / "song.wav")
    monkeypatch.setenv("COVERLYRIC_FFMPEG", sys.executable)
    with pytest.raises(RuntimeError) as e:
        media.samples(str(song), 8000)
    text = str(e.value)
    assert text.startswith("ffmpeg 오류 (종료 코드 ") and "제대로 실행되지 않습니다" in text
    assert str(song) not in text


def test_a_file_ffmpeg_refuses_is_named_in_korean(tmp_path):
    bad = tmp_path / "song.wav"
    bad.write_bytes(b"not a sound file\n" * 50)
    with pytest.raises(ValueError, match="ffmpeg가 이 소리 파일을 읽지 못했습니다") as e:
        media.samples(str(bad), 8000)
    assert str(bad) in str(e.value)


def test_a_readable_song_still_reads(tmp_path):
    got = media.samples(str(tone(tmp_path / "song.wav")), 8000)
    assert got.shape == (8000, 1)
