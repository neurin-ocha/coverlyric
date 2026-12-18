"""The timing files beside a looped Short list the same lines at the same times (issue #97)."""

from pathlib import Path

from PIL import Image

from coverlyric import jobs, render, timing
from coverlyric.project import Project

DEMO = Path(render.__file__).parent / "demo"


def test_a_looped_short_s_lrc_starts_with_its_first_line_at_00_00(tmp_path, monkeypatch):
    # The first line shows in place from frame 0, so its entry starts before the clip; the copy at
    # clip_to - 0.3 is the loop's way back in.
    lines = [
        (7.7, "처음 줄"),
        (10.0, "둘째 줄"),
        (12.0, "셋째 줄"),
        (13.7, "처음 줄"),
        (16.0, "뒤 줄"),
    ]
    project = Project(tmp_path, title="t", artist="a", lines=lines)
    project.style = render.Style(shape="tall", fps=30, clip_from=8.0, clip_to=14.0, loop=True)
    song = render.Song("song.wav", str(DEMO / "cover.png"), "t", duration=20.0)
    monkeypatch.setattr(render, "frame", lambda *a, **k: Image.new("RGB", (60, 90)))
    out = tmp_path / "t_shorts.mp4"

    jobs.shorts_beside(out, project, tuple(lines), song)

    lrc = timing.parse("x.lrc", out.with_suffix(".lrc").read_text(encoding="utf-8"))
    srt = timing.parse("x.srt", out.with_suffix(".srt").read_text(encoding="utf-8"))
    assert lrc[0] == (0.0, "처음 줄")
    assert [text for _, text in lrc] == ["처음 줄", "둘째 줄", "셋째 줄"]
    assert lrc == srt
