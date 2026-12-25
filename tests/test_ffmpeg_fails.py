"""A failing ffmpeg is reported as ffmpeg failing, in Korean, not as an unreadable song (#95)."""

import json
import sys
import threading
import time
import urllib.error
import urllib.request
import wave
from http.server import ThreadingHTTPServer

import pytest

from coverlyric import media, server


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
    with pytest.raises(media.FfmpegBroken) as e:
        media.samples(str(song), 8000)
    text = str(e.value)
    assert text == f"ffmpeg 오류: ffmpeg가 제대로 실행되지 않습니다 ({sys.executable})"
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


def test_the_error_comes_back_whole_from_a_worker():
    import pickle

    e = pickle.loads(pickle.dumps(media.FfmpegBroken("ffmpeg 오류: x")))
    assert isinstance(e, OSError) and str(e) == "ffmpeg 오류: x"
    assert e.errno is None and getattr(e, "winerror", None) is None


def test_a_broken_ffmpeg_is_an_oserror_for_the_length_too(tmp_path, monkeypatch):
    song = tone(tmp_path / "song.wav")
    monkeypatch.setenv("COVERLYRIC_FFMPEG", sys.executable)
    with pytest.raises(media.FfmpegBroken):
        media.duration(str(song))


def test_the_page_gets_the_reason_from_the_upload_request(tmp_path, monkeypatch):
    app = server.App(tmp_path)
    app.demo()
    ref: list = []
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.handler(app, ref))
    ref.append(httpd)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv("COVERLYRIC_FFMPEG", sys.executable)
        media.ffmpeg.cache_clear()
        body = tone(tmp_path / "new.wav").read_bytes()
        req = urllib.request.Request(
            f"http://127.0.0.1:{httpd.server_address[1]}/api/upload?kind=audio",
            data=body,
            headers={"X-Name": "new.wav"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        assert e.value.code == 400
        said = json.loads(e.value.read())["error"]
        assert said == f"ffmpeg 오류: ffmpeg가 제대로 실행되지 않습니다 ({sys.executable})"
        assert not list(app.scratch.glob("upload*"))
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_the_render_job_says_it_once_with_one_exit_code(tmp_path, monkeypatch):
    app = server.App(tmp_path)
    app.demo()
    style = app.project.style.to_dict() | {
        "shape": "tall",
        "upright_look": "disc",
        "disc_glow": 1.0,
    }
    app.update({"style": style})
    monkeypatch.setenv("COVERLYRIC_FFMPEG", sys.executable)
    monkeypatch.setenv("COVERLYRIC_WORKERS", "1")
    app.start_render()
    end = time.time() + 120
    while app.job.get("state") == "running" and time.time() < end:
        time.sleep(0.2)
    print("page message:", app.job.get("message"))
    assert app.job["state"] == "error"
    message = app.job["message"]
    assert (
        message
        == f"ffmpeg 오류: ffmpeg가 제대로 실행되지 않습니다 ({sys.executable}) (종료 코드 1)"
    )
    assert message.count("종료 코드") == 1
