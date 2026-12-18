"""Line starts against one alignment of all lines at once, with the models mocked: no download, no torch."""

import argparse
import json
import sys
import types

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

    def emission(voice, rate):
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
