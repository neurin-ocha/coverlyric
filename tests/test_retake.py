"""Lines and letters carried onto another recording: the shifts are found in real (made up) sound, the
aligner is mocked, so no download and no torch."""

import argparse
import json
from itertools import pairwise

import numpy as np
import pytest

from coverlyric import align, cli, media, retake, startcheck

RATE = 16000
LINES = [
    (2.0, "가나다라"),
    (5.0, "나나"),
    (8.0, "다라가"),
    (10.5, ""),
    (14.0, "가나다라"),  # the first line again, 12 s later: the trap
    (17.0, "라다"),
]
LETTERS = [
    {"n": 1, "text": "가나다라", "times": [2.0, 2.3, 2.9, 3.1]},
    {"n": 2, "text": "나나", "times": [5.0, 5.9]},
    {"n": 3, "text": "다라가", "times": [8.0, 8.2, 8.8]},
    {"n": 5, "text": "가나다라", "times": [14.0, 14.3, 14.9, 15.1]},
]
LAST = [17.0, 17.7]  # line 6 has a start alone; its letters are sung here


def sung(times: list[float], length: float) -> np.ndarray:
    """A voice with one decaying syllable at each time, over faint noise."""
    rng = np.random.default_rng(3)
    out = rng.normal(0, 1e-4, round(length * RATE)).astype(np.float32)
    note = np.arange(round(0.18 * RATE)) / RATE
    for k, t in enumerate(times):
        a = round(t * RATE)
        out[a : a + len(note)] += 0.4 * np.exp(-note * 9) * np.sin(2 * np.pi * (200 + 9 * k) * note)
    return out


def moved(t: float) -> float:
    """The new take: 0.4 s later and slowing 1 %, with a 3 s bar put in after line 2."""
    return t * 1.01 + 0.4 + (3.0 if t > 7 else 0.0)


OLD = [x for e in LETTERS for x in e["times"]] + LAST
OLD_VOICE = sung(OLD, 20.0)
NEW_VOICE = sung([moved(x) for x in OLD], 24.0)


def found(voice=NEW_VOICE):
    return retake.shifts(LINES, LETTERS, (OLD_VOICE, RATE), (voice, RATE))


def test_each_line_is_found_through_drift_a_bar_put_in_and_a_chorus_that_comes_back():
    got = found()
    assert sorted(got) == [0, 1, 2, 4, 5], "the empty line has no singing to find"
    for i, shift in got.items():
        assert shift.lag == pytest.approx(moved(LINES[i][0]) - LINES[i][0], abs=0.04), i
        assert shift.match > 0.6


def test_a_line_the_new_take_leaves_out_goes_with_its_neighbours():
    voice = sung([moved(x) for x in OLD if not 7 < x < 10], 24.0)
    got = found(voice)
    assert got[2].match < 0.5
    assert min(got[1].lag, got[4].lag) - 0.05 <= got[2].lag <= max(got[1].lag, got[4].lag) + 0.05


def test_the_path_is_the_best_one():
    rng = np.random.default_rng(1)
    rows = [rng.uniform(-1, 1, 6) for _ in range(4)]
    cost = [
        [min(retake.SLOPE * 0.01 * abs(a - b), retake.JUMP) for a in range(6)] for b in range(6)
    ]

    def worth(p):
        return sum(r[k] for r, k in zip(rows, p, strict=True)) - sum(
            cost[b][a] for a, b in pairwise(p)
        )

    every = np.stack(np.meshgrid(*[range(6)] * 4), -1).reshape(-1, 4)
    assert worth(retake.path(rows)) == pytest.approx(max(worth(list(p)) for p in every))


def test_the_path_jumps_at_a_fixed_cost():
    far, near = np.zeros(2001), np.zeros(2001)
    near[0] = far[2000] = 1.0  # 20 s apart: 10 by the slope, 1 as a jump
    assert retake.path([near, near, far, far]) == [0, 0, 2000, 2000]


def test_an_empty_line_moves_with_the_line_before_and_stays_before_the_next():
    moves = {i: retake.Shift(2.0, 0.9) for i in (0, 1, 2)} | {
        i: retake.Shift(-2.5, 0.9) for i in (4, 5)
    }
    lines, letters = retake.shifted(LINES, LETTERS, moves)
    assert [t for t, _ in lines] == [4.0, 7.0, 10.0, 11.45, 11.5, 14.5]
    assert letters[0]["times"] == [4.0, 4.3, 4.9, 5.1] and letters[0]["n"] == 1


def heard(lines, letters, times, scores):
    """What the aligner says: each line's letters at `times`, with one score a line."""
    chosen = startcheck.picked(lines, letters, 0.0, 100.0)
    marks, sounds = {}, []
    for (i, _, _), at, score in zip(chosen, times, scores, strict=True):
        marks[i] = list(range(len(sounds), len(sounds) + len(at)))
        sounds += [(t, t + 0.1, score) for t in at]
    lettered = {e["n"] - 1 for e in letters}
    return startcheck.Heard(chosen, marks, sounds, np.zeros(1), RATE, 0.0, set(), lettered)


def truth():
    return [[moved(x) for x in e["times"]] for e in LETTERS] + [[moved(x) for x in LAST]]


def settled(change=lambda times, scores: None, end=24.0, match=None):
    moves = found()
    if match is not None:
        moves[1] = retake.Shift(moves[1].lag, match)
    lines, letters = retake.shifted(LINES, LETTERS, moves)
    times, scores = truth(), [0.9] * 5
    change(times, scores)
    return retake.settle(lines, letters, moves, heard(lines, letters, times, scores), end), lines


def test_a_line_both_readings_agree_on_takes_the_aligned_letters():
    done, _ = settled()
    assert done.unsure == {}
    for e, old in zip(done.letters, LETTERS, strict=True):
        assert e["times"] == [round(moved(x) - align.LEAD, 3) for x in old["times"]]
    assert done.lines[0][0] == pytest.approx(moved(2.0) - align.LEAD, abs=0.001)
    assert done.lines[5][0] == pytest.approx(moved(17.0), abs=0.05), "a start alone moves too"


def test_a_line_they_do_not_agree_on_keeps_its_shift_and_says_why():
    def change(times, scores):
        times[0] = [t + 1.5 for t in times[0]]
        times[1], scores[1] = [t - 0.9 for t in times[1]], 0.2
        times[2] = [times[2][0], times[2][0] + 0.02, times[2][0] + 0.04]

    done, lines = settled(change)
    assert done.unsure[1].startswith("aligned +1.") and done.unsure[2].endswith("not heard clearly")
    assert done.unsure[3] == "letters bunched" and set(done.unsure) == {1, 2, 3}
    assert done.lines[:3] == lines[:3]
    assert [r["unsure"] for r in done.rows] == [*(done.unsure[n] for n in (1, 2, 3)), "", ""]


def test_a_line_heard_poorly_where_its_shift_puts_it_is_settled_on_the_shift():
    def change(times, scores):
        times[1], scores[1] = [t + 0.1 for t in times[1]], 0.2

    done, lines = settled(change)
    assert done.unsure == {} and done.lines[1] == lines[1]
    assert done.rows[1]["score"] == 0.2 and 0 < done.rows[1]["aligned"] < retake.AGREE


def test_a_line_sung_differently_needs_the_model_to_be_sure():
    def poorly(times, scores):
        scores[1] = 0.2

    done, lines = settled(poorly, match=0.6)
    assert done.unsure == {2: "sung differently, not heard clearly"} and done.lines[1] == lines[1]
    assert settled(poorly, match=0.8)[0].unsure == {}
    assert settled(match=0.6)[0].unsure == {}, "the model alone is enough when it is sure"


def test_the_unsure_lines_come_worst_first():
    rows = [
        (1, 0.05, 0.6),
        (2, -0.4, 0.9),
        (3, None, 0.8),
        (4, 0.02, 0.4),
        (5, 3.5, 0.5),
        (6, 0.0, 0.1),
    ]
    rows = [
        {"n": n, "aligned": a, "match": m, "unsure": "" if n == 6 else "why"} for n, a, m in rows
    ]
    assert retake.worst_first(rows) == [3, 5, 2, 4, 1]


def test_lines_past_the_end_of_a_shorter_take_are_named():
    done, _ = settled(end=20.0)
    assert done.unsure == {6: "past the end"}


@pytest.fixture
def song(tmp_path, monkeypatch):
    folder = tmp_path / "song"
    folder.mkdir()
    media.save_wav(str(folder / "song.wav"), OLD_VOICE, RATE)
    media.save_wav(str(tmp_path / "take 2.wav"), NEW_VOICE, RATE)
    outputs = [
        {"id": "wide", "style": {"outro_title": 18.0}},
        {
            "id": "tall",
            "style": {"shape": "tall", "clip_from": 5.0, "clip_to": 8.0},
            "parts": [{"name": "A", "from": 2.0, "to": 8.0}],
        },
    ]
    data = {"format": 2, "audio": "song.wav", "duration": 20.0, "outputs": outputs}
    data |= {"lines": LINES, "letters": LETTERS, "notes": [{"n": 1, "kind": "doubtful"}]}
    (folder / "project.json").write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(align, "missing", lambda: None)

    def hear(path, lines, letters, start, end, stem, note):
        assert path == str(tmp_path / "take 2.wav") and (start, end) == (0.0, 24.0)
        assert len(media.samples(stem, RATE)) == len(NEW_VOICE), (
            "the new take's voice, once separated"
        )
        times = truth()
        times[3] = [t + 1.5 for t in times[3]]
        return heard(lines, letters, times, [0.9, 0.9, 0.9, 0.2, 0.9])

    monkeypatch.setattr(startcheck, "hear", hear)
    monkeypatch.setattr(
        align, "vocals", lambda path, start, length: (media.samples(path, RATE)[:, 0], RATE)
    )
    return folder


def run(*args) -> int:
    parser = argparse.ArgumentParser()
    cli.add_commands(parser.add_subparsers(dest="command"))
    return cli.main(parser.parse_args([str(a) for a in args]))


def test_without_write_nothing_changes(song, tmp_path, capsys):
    before = {p.name: p.read_bytes() for p in song.iterdir()}
    assert run("retake", song, tmp_path / "take 2.wav") == 0
    out = capsys.readouterr().out
    assert "s away, not heard clearly" in out and "5 lines; unsure, worst first: 5" in out
    assert {p.name: p.read_bytes() for p in song.iterdir()} == before


def test_write_makes_the_take_the_song_and_keeps_the_old_files(song, tmp_path, capsys):
    old = (song / "project.json").read_bytes()
    assert run("retake", song, tmp_path / "take 2.wav", "--write", "--json") == 0
    got = json.loads(capsys.readouterr().out)
    now = json.loads((song / "project.json").read_text(encoding="utf-8"))
    assert now["audio"] == got["song"] == "song-2.wav" and now["duration"] == 24.0
    assert (song / "song-2.wav").read_bytes() == (tmp_path / "take 2.wav").read_bytes()
    assert (song / "song.wav").is_file()
    kept = [p for p in song.iterdir() if p.name.startswith("project.before-retake-")]
    assert [p.read_bytes() for p in kept] == [old] and got["previous"] == str(kept[0])
    assert [(note["n"], note["kind"]) for note in now["notes"]] == [(5, "unsure")]
    assert [text for _, text in now["lines"]] == [text for _, text in LINES]
    assert now["lines"][2][0] == pytest.approx(moved(8.0) - align.LEAD, abs=0.001)
    assert now["outputs"][1]["style"]["clip_from"] == 5.0, "the outputs' own times are only listed"


def test_the_outputs_song_times_are_listed_with_where_they_fall(song, tmp_path, capsys):
    assert run("retake", song, tmp_path / "take 2.wav", "--json") == 0
    listed = json.loads(capsys.readouterr().out)["to_set"]
    assert [x.split("=")[0].split(" 2-")[0] for x in listed] == [
        "wide: outro_title",
        "tall: clip_from",
        "tall: clip_to",
        "tall: part A",
    ]
    assert float(listed[1].split("about ")[1]) == pytest.approx(moved(5.0), abs=0.1)


def test_a_missing_file_is_a_usage_error(song, tmp_path):
    assert run("retake", song, tmp_path / "none.wav") == 2
    assert run("retake", song, tmp_path / "take 2.wav", "--stem", tmp_path / "none.wav") == 2
