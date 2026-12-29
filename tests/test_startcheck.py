"""Line starts against one alignment of all lines at once, with the models mocked: no download, no torch."""

import argparse
import json
import sys
import time
import types
from pathlib import Path

import numpy as np
import pytest

from coverlyric import align, cli, media, startcheck

ROMAN = {"가": "ga", "나": "na", "다": "da", "라": "ra"}


def romanise(ch: str) -> str:
    return ROMAN.get(ch, ch if ch.isalnum() else "")


def test_the_project_start_is_the_first_letter_time_when_there_is_one():
    lines = [(1.0, "가나"), (None, "다"), (5.0, ""), (8.0, "라")]
    letters = [{"n": 1, "text": "가나", "times": [1.3, 1.6]}]
    assert startcheck.picked(lines, letters, 0.0, 10.0) == [(0, 1.3, "가나"), (3, 8.0, "라")]


def test_a_weak_sound_before_a_letter_is_a_stray():
    assert startcheck.letter([(13.2, 13.25, 0.04), (16.15, 16.17, 0.95)])[0] == 16.15
    start, end, score = startcheck.letter([(2.0, 2.1, 0.9), (2.1, 2.3, 0.7)])
    assert (start, end) == (2.0, 2.3) and score == pytest.approx(0.8)
    assert startcheck.letter([(4.0, 4.1, 0.02), (4.2, 4.3, 0.05)])[0] == 4.0, (
        "none heard: the first"
    )


def rows_for(starts, letters):
    chosen = [(i, s, text) for i, (s, text) in enumerate(starts)]
    _, marks = align.tokens(chosen, romanise)
    return startcheck.rows(chosen, marks, letters)


def test_a_line_far_from_where_the_model_is_sure_is_flagged():
    got = rows_for(
        [(10.0, "가나!"), (12.0, "다"), (14.0, "라")],
        [(10.8, 11.0, 0.9), (11.1, 11.4, 0.8), (12.1, 12.3, 0.9), (14.9, 15.0, 0.2)],
    )
    assert [(r.n, r.aligned, r.flagged) for r in got] == [
        (1, 10.8, True),
        (2, 12.1, False),
        (3, 14.9, False),
    ]
    assert got[0].off == pytest.approx(-0.8) and got[0].end == 11.4
    assert not got[2].flagged, "a line the model is unsure of is reported, not flagged"


def test_a_few_weak_letters_do_not_hide_a_line_the_rest_of_it_places():
    got = rows_for(
        [(10.0, "가나다라라")],
        [
            (11.1, 11.2, 0.16),
            (11.4, 11.5, 0.17),
            (11.6, 11.7, 0.73),
            (11.9, 12.0, 0.61),
            (12.2, 12.4, 0.64),
        ],
    )
    assert got[0].score == 0.61 and got[0].flagged


def test_the_check_hears_the_stem_and_aligns_once(monkeypatch):
    seen = {}

    def samples(path, rate, channels, start, length):
        seen["stem"] = (path, rate, start, length)
        return np.zeros((10, 1), dtype=np.float32)

    def emission(voice, rate, begin=0.0):
        seen["rate"] = rate
        return "probs", 0.02

    def sounds(probs, step, words, offset):
        seen["words"] = words
        return [[(offset + 1.0 + k, offset + 1.5 + k, 0.9)] for k in range(len(words))]

    monkeypatch.setitem(
        sys.modules,
        "uroman",
        types.SimpleNamespace(Uroman=lambda: types.SimpleNamespace(romanize_string=romanise)),
    )
    monkeypatch.setattr(align, "downloads", lambda: False)
    monkeypatch.setattr(media, "samples", samples)
    monkeypatch.setattr(startcheck, "emission", emission)
    monkeypatch.setattr(startcheck, "sounds", sounds)
    lines = [(8.0, "가"), (9.0, "나"), (30.0, "다")]
    got = startcheck.check("song.wav", lines, [], 0.0, 20.0, stem="voc.wav", note=lambda _: None)
    assert seen["words"] == ["ga", "na"]
    assert seen["stem"] == ("voc.wav", 16000, 3.0, 30.0 + align.AROUND - 3.0)
    letters = [{"n": 1, "times": [8.0], "repaired": "late"}, {"n": 2, "times": [9.0]}]
    found = startcheck.hear("song.wav", lines, letters, 0.0, 20.0, stem="voc.wav", note=lambda _: 0)
    assert found.lettered == {0, 1} and found.repaired == {0}
    assert [(r.n, r.aligned) for r in got] == [(1, 4.0), (2, 5.0)]


def parse(argv):
    parser = argparse.ArgumentParser()
    cli.add_commands(parser.add_subparsers(dest="command"))
    return parser.parse_args(argv)


def project(tmp_path):
    folder = tmp_path / "p"
    folder.mkdir()
    data = {"audio": "song.wav", "duration": 60.0, "lines": [[2.0, "가나"], [12.0, "다"]]}
    (folder / "project.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return folder


def test_the_command_exits_4_when_a_line_is_off(tmp_path, monkeypatch, capsys):
    folder = project(tmp_path)
    monkeypatch.setattr(media, "duration", lambda path: 60.0)
    monkeypatch.setattr(align, "missing", lambda names=(): None)
    asked = {}

    def check(path, lines, letters, start, end, stem=None, note=print):
        asked["span"], asked["stem"] = (start, end), stem
        return [
            startcheck.Row(1, "가나", 2.0, 2.05, 2.6, 0.9),
            startcheck.Row(2, "다", 12.0, 12.8, 13.0, 0.9),
        ]

    monkeypatch.setattr(startcheck, "check", check)
    assert cli.main(parse(["check", str(folder), "--json"])) == 4
    assert asked["span"] == (0, 60.0) and asked["stem"] is None
    got = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert got["checked"] == 2 and got["flagged"] == [2]
    assert got["lines"][1]["off"] == -0.8

    monkeypatch.setattr(
        startcheck, "check", lambda *a, **k: [startcheck.Row(1, "가나", 2.0, 2.05, 2.6, 0.9)]
    )
    assert cli.main(parse(["check", str(folder)])) == 0
    assert capsys.readouterr().out.strip().endswith("checked 1 lines; off: none")


def test_a_missing_stem_is_a_usage_error(tmp_path, monkeypatch):
    folder = project(tmp_path)
    monkeypatch.setattr(media, "duration", lambda path: 60.0)
    monkeypatch.setattr(align, "missing", lambda names=(): None)
    assert cli.main(parse(["check", str(folder), "--stem", str(tmp_path / "none.wav")])) == 2


def context_model(part):
    """Frames laid out as the real model's (400 samples heard, 320 apart, so a window gives a frame
    fewer than it has hops), each its samples' mean and, like the real model, a little of the window."""
    hop = startcheck.HOP
    count = (len(part) - 400) // hop + 1
    frames = np.stack([part[f * hop : f * hop + 400].mean() for f in range(count)])
    return np.stack([frames, np.full(count, part.mean() * 1e-3)], axis=1)


def test_the_stitched_frames_are_the_model_s_own_without_drift():
    rate = startcheck.RATE
    song = np.random.default_rng(2).standard_normal(70 * rate).astype(np.float32)
    got = startcheck.stitched(song, 0, context_model)
    own = context_model(song)[:, 0]
    # Each frame's sound is the model's frame at the same place, to the end of a 40 s window.
    assert np.allclose(got[: len(own), 0], own, atol=2e-3)


def test_a_stretch_is_heard_in_the_same_windows_as_the_whole_song():
    rate, hop = startcheck.RATE, startcheck.HOP
    song = np.random.default_rng(1).standard_normal(90 * rate).astype(np.float32)
    whole = startcheck.stitched(song, 0, context_model)
    at = 9.36  # a stretch starting mid-chunk, on a frame
    part = startcheck.stitched(song[round(at * rate) :], round(at * rate), context_model)
    shift = round(at * rate) // hop
    # Away from the stretch's own ends (PAD and a chunk of context), every frame is the same.
    a, b = round(40 * rate) // hop, round(60 * rate) // hop
    assert np.allclose(part[a - shift : b - shift], whole[a:b])


def test_the_window_cores_overlap_by_half_and_cover_the_voice():
    found = startcheck.windows(off=7_000, total=100_000, size=40_000, pad=5_000)
    assert [a for _, _, a, _ in found] == [-27_000, -7_000, 13_000, 33_000, 53_000, 73_000, 93_000]
    assert found[0][:2] == (0, 18_000) and found[-1][1] == 100_000


def row(n, start, aligned, score=0.9):
    return startcheck.Row(n, "가", start, aligned, aligned + 0.5, score)


def test_lines_without_letters_are_judged_after_the_song_s_lead():
    found = [row(1, 9.8, 10.0), row(2, 11.8, 12.0), row(3, 13.8, 14.0), row(4, 15.2, 16.0)]
    got = startcheck.judged(found, edges=set(), lettered=set())
    assert got[0].lead == 0.2 and [r.flagged for r in got] == [False, False, False, True]
    assert round(got[3].off, 2) == -0.6
    lettered = startcheck.judged(found, edges=set(), lettered={0, 1, 2, 3})
    assert all(r.lead == 0.0 for r in lettered), "a letter time is the singing itself"


def test_the_ends_of_a_cut_stretch_are_listed_not_flagged():
    got = startcheck.judged([row(1, 9.0, 10.0), row(2, 12.0, 12.0)], edges={0}, lettered={0})
    assert got[0].edge and not got[0].flagged and got[0].off == -1.0


def voice_with_onset(at, length=6.0, rate=16000):
    t = np.arange(round(length * rate)) / rate
    out = 0.3 * np.sin(2 * np.pi * 220 * t)
    out[(t >= at - 1.0) & (t < at)] = 0.0005
    return out.astype(np.float32)


def test_an_unsure_line_starts_where_the_voice_rises_out_of_a_dip():
    voice = voice_with_onset(3.0)
    assert startcheck.onset(voice, 16000, begin=100.0, near=103.3) == pytest.approx(103.0, abs=0.02)
    assert startcheck.onset(voice, 16000, begin=100.0, near=105.2) is None, "no dip near there"


def paused(*pauses, length=20.0, rate=16000):
    t = np.arange(round(length * rate)) / rate
    out = 0.3 * np.sin(2 * np.pi * 220 * t)
    for a, b in pauses:
        out[(t >= a) & (t < b)] = 0.0005
    return out.astype(np.float32)


@pytest.mark.parametrize(
    ("start", "aligned", "score", "pauses", "flagged", "stem"),
    [
        (5.0, 6.1, 0.4, [(3.0, 6.0)], True, "silent"),
        (5.0, 6.1, 0.01, [(5.8, 6.0)], True, "onset 6.00"),
        (5.0, 6.1, 0.01, [], False, "no onset"),
        (5.0, 6.1, 0.4, [(4.8, 5.0), (5.9, 6.1)], False, "onsets 5.00, 6.10"),
        (5.0, 6.1, 0.4, [(4.8, 5.0)], False, ""),
        (5.0, 5.1, 0.1, [], False, ""),
        (5.0, 5.1, 0.9, [(3.0, 6.0)], True, "silent"),
    ],
)
def test_a_repaired_line_is_judged_on_the_stem_whatever_its_score(
    start, aligned, score, pauses, flagged, stem
):
    found = heard_of([(start, "가")], [(aligned, aligned + 0.3, score)], paused(*pauses))
    found.lettered = {0}
    (heard,) = startcheck.judge(found)
    assert (heard.wrong, heard.doubt) == ("", ""), "a line that was heard is left to the aligner"
    found.repaired = {0}
    (got,) = startcheck.judge(found)
    assert (got.flagged, got.wrong or got.doubt) == (flagged, stem)
    assert bool(got.wrong) == flagged


def test_the_command_says_why_a_repaired_line_is_off_and_which_to_look_at(
    tmp_path, monkeypatch, capsys
):
    folder = project(tmp_path)
    monkeypatch.setattr(media, "duration", lambda path: 60.0)
    monkeypatch.setattr(align, "missing", lambda names=(): None)
    rows = [
        startcheck.Row(1, "가나", 2.0, 3.0, 3.6, 0.2, doubt="no onset"),
        startcheck.Row(2, "다", 12.0, 12.8, 13.0, 0.2, wrong="silent"),
    ]
    monkeypatch.setattr(startcheck, "check", lambda *a, **k: rows)
    assert cli.main(parse(["check", str(folder)])) == 4
    out = capsys.readouterr().out
    assert "LOOK (no onset)" in out and "OFF (silent)" in out and "look at: 1\n" in out
    assert cli.main(parse(["check", str(folder), "--json"])) == 4
    got = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert got["flagged"] == [2] and got["unsure"] == {"1": "no onset"}
    assert [r["stem"] for r in got["lines"]] == ["no onset", "silent"]


def test_a_held_vowel_spreads_over_its_hold():
    text = "까아아 다"
    _, marks = align.tokens([(0, 0.0, text)], lambda ch: {"까": "kka", "아": "a", "다": "da"}[ch])
    sounds = [(10.0, 10.2, 0.4), (11.6, 11.7, 0.2), (11.8, 12.0, 0.2), (12.3, 12.5, 0.9)]
    assert startcheck.held(text, marks[0], sounds) == {0: 10.0, 1: 10.667, 2: 11.333}
    assert startcheck.held("가나", [0, 1], sounds) == {}, "different syllables are not a hold"


def heard_of(lines, sounds, voice=None, edges=()):
    chosen = [(i, t, text) for i, (t, text) in enumerate(lines)]
    _, marks = align.tokens(chosen, romanise)
    return startcheck.Heard(
        chosen=chosen,
        marks=marks,
        letters=sounds,
        voice=np.zeros(16000 * 30, dtype=np.float32) if voice is None else voice,
        rate=16000,
        begin=0.0,
        edges=set(edges),
        lettered=set(),
    )


def test_placing_moves_sure_lines_keeps_the_lead_and_notes_the_rest():
    lines = [(1.8, "가"), (4.0, "나"), (5.8, "다"), (7.8, "라")]
    sounds = [(2.0, 2.3, 0.9), (3.0, 3.3, 0.9), (6.0, 6.3, 0.9), (8.5, 8.8, 0.2)]
    found = heard_of(lines, sounds)
    judged = startcheck.judged(startcheck.rows(found.chosen, found.marks, sounds), set(), set())
    done = startcheck.placed(found, judged, lines)
    assert done.lead == 0.2, "the starts sat 0.2 s before the singing; that stays"
    assert [t for t, _ in done.lines] == [1.76, 2.76, 5.76, 7.8]
    assert done.moved == [1, 2, 3] and done.unsure == {4: "no onset"}
    assert done.letters[1] == {"n": 2, "text": "나", "times": [2.96]}


def test_a_move_past_the_next_line_is_undone():
    lines = [(1.0, "가"), (3.0, "나"), (5.0, "다"), (7.0, "라")]
    sounds = [(1.0, 1.2, 0.9), (3.0, 3.2, 0.9), (7.5, 7.7, 0.9), (7.0, 7.2, 0.9)]
    done = startcheck.placed(
        heard_of(lines, sounds),
        startcheck.rows(
            [(i, t, x) for i, (t, x) in enumerate(lines)], {0: [0], 1: [1], 2: [2], 3: [3]}, sounds
        ),
        lines,
    )
    assert done.lines[2] == (5.0, "다") and done.unsure == {3: "order"}


def test_write_saves_the_moved_lines_and_their_notes(tmp_path, monkeypatch, capsys):
    folder = project(tmp_path)
    monkeypatch.setattr(media, "duration", lambda path: 60.0)
    monkeypatch.setattr(align, "missing", lambda names=(): None)
    lines = [(2.0, "가나"), (12.0, "다")]
    found = heard_of(lines, [(2.5, 2.7, 0.9), (2.8, 3.0, 0.9), (12.4, 12.6, 0.3)])
    monkeypatch.setattr(startcheck, "hear", lambda *a, **k: found)
    before = (folder / "project.json").read_bytes()
    assert cli.main(parse(["check", str(folder), "--write", "--json"])) == 0
    got = json.loads(capsys.readouterr().out.splitlines()[-1])
    kept = Path(got["previous"])
    assert kept.parent == folder and kept.name.startswith("project.before-check-")
    assert kept.read_bytes() == before, "the hand timing is kept as it was"
    assert got["moved"] == [1] and got["unsure"] == {"2": "no onset"} and got["sure"] == 0.5
    saved = json.loads((folder / "project.json").read_text(encoding="utf-8"))
    assert saved["lines"][0] == [2.46, "가나"] and saved["lines"][1] == [12.0, "다"]
    assert saved["notes"] == [{"n": 2, "kind": "unsure", "heard": "no onset"}]
    assert saved["letters"] == [{"n": 1, "text": "가나", "times": [2.46, 2.76]}]


def test_each_write_keeps_its_own_copy_and_says_where(tmp_path, monkeypatch, capsys):
    folder = project(tmp_path)
    monkeypatch.setattr(media, "duration", lambda path: 60.0)
    monkeypatch.setattr(align, "missing", lambda names=(): None)
    monkeypatch.setattr(time, "strftime", lambda fmt: "20261218-120000")
    lines = [(2.0, "가나"), (12.0, "다")]
    found = heard_of(lines, [(2.5, 2.7, 0.9), (2.8, 3.0, 0.9), (12.4, 12.6, 0.9)])
    monkeypatch.setattr(startcheck, "hear", lambda *a, **k: found)
    first = (folder / "project.json").read_bytes()
    assert cli.main(parse(["check", str(folder), "--write"])) == 0
    out = capsys.readouterr().out
    one = folder / "project.before-check-20261218-120000.json"
    assert f"the project before this run: {one}" in out
    second = (folder / "project.json").read_bytes()
    assert cli.main(parse(["check", str(folder), "--write"])) == 0
    two = folder / "project.before-check-20261218-120000-2.json"
    assert one.read_bytes() == first and two.read_bytes() == second, (
        "a second run in the same second"
    )
