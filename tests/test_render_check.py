"""Before a render the lines it would show wrong are said, each with why (Project.doubts): a line
automatic timing did not find, two lines on one start, and with highlight=letter letter times that
are missing, stale or wrong."""

import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from coverlyric import __main__ as entry
from coverlyric import cli, render, server, tall
from coverlyric.project import Project

DEMO = Path(render.__file__).parent / "demo"

LINES = [
    (1.0, "가나다"),
    (4.0, "라마바"),
    (7.0, "사아"),
    (10.0, "자차"),
    (13.0, "카타"),
    (16.0, "파하"),
    (19.0, "끝"),
    (22.0, "둘"),
    (25.0, "셋"),
    (25.0, "넷"),
    (28.0, "다섯"),
    (29.0, ""),
]
LETTERS = [
    {"n": 1, "text": "가나다", "times": [1.0, 1.3, 1.6]},
    {"n": 2, "text": "라마바", "times": [4.8, 5.0, 5.2]},
    {"n": 3, "text": "사아", "times": [7.0, 10.0]},
    {"n": 4, "text": "자차", "times": [10.0, 10.01]},
    {"n": 5, "text": "카타", "times": [12.0, 12.3]},
    {"n": 6, "text": "파하하", "times": [16.0, 16.3, 16.6]},
    {"n": 8, "text": "둘", "times": [22.0, 22.3]},
    {"n": 9, "text": "셋", "times": [25.0]},
    {"n": 10, "text": "넷", "times": [25.0]},
    {"n": 11, "text": "다섯", "times": [28.0, 29.2]},
]
WHY = {
    2: "letters late",
    3: "letters past",
    4: "letters bunched",
    5: "letters early",
    6: "letter times are for other text",
    7: "no letter times",
    8: "letter times do not count the letters",
    9: "not found by automatic timing",
    10: "same start as line 9",
    11: "letters past",  # the gap after it ends it
}


def project(folder: Path, letter: bool = True) -> Project:
    p = Project(folder, title="노래")
    if letter:
        p.style = replace(tall.shorts(p.style), highlight="letter")
    p.lines = list(LINES)
    p.letters = [dict(e) for e in LETTERS]
    p.notes = [{"n": 9, "kind": "unplaced", "heard": ""}]
    return p


def test_each_wrong_line_is_named_with_why(tmp_path):
    found = project(tmp_path).doubts()
    assert {row["n"]: row["why"] for row in found} == WHY
    assert found[0] == {"n": 2, "time": 4.0, "text": "라마바", "why": "letters late"}


def test_letter_times_count_only_where_letters_light(tmp_path):
    found = project(tmp_path, letter=False).doubts()
    assert {row["n"]: row["why"] for row in found} == {k: WHY[k] for k in (9, 10)}


def test_only_lines_on_screen_in_the_part(tmp_path):
    assert [row["n"] for row in project(tmp_path).doubts((3.5, 8.0))] == [2, 3]


@pytest.fixture()
def song(tmp_path) -> Path:
    folder = tmp_path / "노래"
    p = cli.new_project(folder, DEMO / "tone.wav", DEMO / "cover.png", title="노래")
    p.style = replace(tall.shorts(p.style), highlight="letter", clip_from=0.0, clip_to=6.0)
    p.lines = [(1.0, "가나다"), (4.0, "라마바")]
    p.letters = [
        {"n": 1, "text": "가나다", "times": [1.0, 1.3, 1.6]},
        {"n": 2, "text": "라마바", "times": [4.8, 5.0, 5.2]},
    ]
    p.save(folder / "project.json")
    return folder


def test_the_command_line_says_them_before_it_renders(capsys, song, monkeypatch):
    before = []

    def rendered(part, *args, **kwargs):
        before.append(capsys.readouterr().err)
        part.write_bytes(b"video")
        return ""

    monkeypatch.setattr(render, "render", rendered)
    with pytest.raises(SystemExit) as done:
        entry.main(["render", str(song), "--clip", "0,6", "--json"])
    assert done.value.code == 0
    assert "check line 2 at 4.00 s (letters late): 라마바" in before[0]
    data = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert [row["n"] for row in data["doubts"]] == [2]


def test_the_page_job_says_them_before_it_renders(capsys, song, monkeypatch, tmp_path):
    before = []

    def rendered(part, *args, **kwargs):
        before.append(capsys.readouterr().out)
        part.write_bytes(b"video")
        return ""

    monkeypatch.setattr(render, "render", rendered)
    job = tmp_path / "job.json"
    data = Project.load(song / "project.json").to_dict()
    data["audio"], data["art"] = str(DEMO / "tone.wav"), str(DEMO / "cover.png")
    data["out"] = str(tmp_path / "out.mp4")
    job.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    entry.main(["render-job", str(job)])
    assert "check line 2 at 4.00 s (letters late): 라마바" in before[0]


def test_the_page_names_the_lines_when_the_video_is_done(tmp_path):
    app = server.App(tmp_path)
    out = app.output / "song.mp4"
    out.write_bytes(b"video")
    said = "check line 2 at 4.00 s (letters late): abc"
    proc = server.subprocess.Popen(
        [sys.executable, "-I", "-c", f"print({said!r})"], stdout=server.subprocess.PIPE, text=True
    )
    app.proc = proc
    app.job = {"state": "running", "started": 0.0}
    app.watch(proc, out)
    assert app.job["state"] == "done" and "2번" in app.job["note"]


def test_a_loops_edges_are_judged_as_the_video_shows_them(tmp_path):
    p = Project(tmp_path, title="노래")
    p.style = replace(tall.shorts(p.style), highlight="letter", loop=True, clip_from=10.0)
    p.lines = [(9.7, "가나"), (12.0, "다라"), (14.0, "마바"), (15.7, "가나")]
    p.letters = [
        {
            "n": 1,
            "text": "가나",
            "times": [10.4, 10.8],
        },  # 0.7 s after the line, 0.4 s into the part
        {"n": 2, "text": "다라", "times": [12.0, 14.1]},
        {"n": 3, "text": "마바", "times": [14.0, 14.5]},
    ]
    found = p.doubts((10.0, 16.0), blend=0.4)
    assert [(row["n"], row["why"]) for row in found] == [(2, "letters past")]
    assert [row["n"] for row in p.doubts()] == [1, 2, 4]
