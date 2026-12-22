"""highlight=letter, word or band on the 16:9 case look: the line being sung fills grey to the lyric
colour letter by letter, a word at a time or all at once; highlight=line is unchanged."""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from coverlyric import render
from coverlyric.project import Project

DEMO = Path(render.__file__).parent / "demo" / "demo.json"
LINES = (
    (3.0, "첫 번째 줄이에요"),
    (6.5, "두 번째 줄은 조금 길어요"),
    (8.0, ""),
    (13.5, "마지막 줄입니다"),
)
LINE = render.Style(drift=False)


@pytest.fixture(scope="module")
def song() -> render.Song:
    return Project.load(DEMO).song()


def frame(song, style, t):
    return np.asarray(render.Painter(LINES, song, style).image(t).convert("RGB"), dtype=int)


def test_units_give_letters_their_word_or_line_time():
    times = (1.0, 2.0, 3.0, 4.0, 5.0)
    assert render.sung_times("가나 다라마", times, 0.5, "letter") == times
    assert render.sung_times("가나 다라마", times, 0.5, "word") == (1.0, 1.0, 3.0, 3.0, 3.0)
    assert render.sung_times("가나 다라마", times, 0.5, "band") == (0.5,) * 5


def test_a_letter_fills_by_the_next_later_letter_and_the_last_by_the_end():
    times = (1.0, 1.1, 1.1, 2.0)
    assert render.letter_fills(0.9, times, 3.0) == (render.UNSUNG,) * 4
    mid = render.letter_fills(1.05, times, 3.0)
    assert render.UNSUNG < mid[0] < 255 and mid[1:] == (render.UNSUNG,) * 3
    shared = render.letter_fills(1.2, times, 3.0)
    assert shared[0] == 255 and shared[1] == shared[2] < 255, "a shared time fills as one"
    assert render.letter_fills(1.1 + render.FILL, times, 3.0)[:3] == (255, 255, 255)
    assert render.letter_fills(2.0 + render.FILL / 2, times, 3.0)[3] < 255
    assert render.letter_fills(2.0 + render.FILL, times, 3.0) == (255,) * 4
    assert render.letter_fills(2.1, times, 2.1)[3] == 255, "full by the next line's start"


def test_a_line_without_letter_times_is_spread_from_its_start():
    assert render.spread_times(3.0, 6.5, "가나 다") == (3.0, 3.3, 3.6)
    assert render.spread_times(3.0, 3.2, "가나 다라") == pytest.approx((3.0, 3.05, 3.1, 3.15))


def test_given_letter_times_are_moved_to_the_videos_clock(song):
    text = LINES[0][1]
    times = tuple(3.1 + 0.2 * k for k in range(7))
    moved = tuple((s + 1.0, x) for s, x in LINES)
    padded = replace(song, letters=((3.0, text, times),), lead=1.0)
    sung = render.sung_lines(moved, padded, replace(LINE, highlight="letter"))
    assert sung[0] == (pytest.approx(tuple(x + 1.0 for x in times)), 7.5)
    assert sung[2] is None
    assert render.sung_lines(moved, padded, LINE) is None


def test_highlight_line_lights_no_letter(song):
    assert render.Painter(LINES, song, LINE).state(3.5)[-1] is None


def test_a_line_being_sung_fills_and_ends_as_highlight_line_draws_it(song):
    letter = replace(LINE, highlight="letter")
    # Line 1: 7 letters spread 0.3 s apart from 3.0, the last full by 5.1 + FILL.
    assert np.array_equal(frame(song, letter, 5.8), frame(song, LINE, 5.8))
    assert not np.array_equal(frame(song, letter, 3.5), frame(song, LINE, 3.5))
    # Before its line starts the list is drawn as with highlight=line.
    assert np.array_equal(frame(song, letter, 2.0), frame(song, LINE, 2.0))


def test_word_lights_a_word_at_its_first_letter_and_band_the_whole_line(song):
    letter = frame(song, replace(LINE, highlight="letter"), 3.5)
    word = frame(song, replace(LINE, highlight="word"), 3.5)
    band = frame(song, replace(LINE, highlight="band"), 3.5)
    assert not np.array_equal(word, letter), "째 waits for its time with letter, not with word"
    assert np.array_equal(band, frame(song, LINE, 3.5)), "band is full FILL after the line's start"
    assert not np.array_equal(frame(song, replace(LINE, highlight="band"), 3.1), band)


def test_a_gap_ends_the_line_before_and_draws_as_highlight_line(song):
    letter = replace(LINE, highlight="letter")
    for t in (9.5, 11.0, 12.5):
        assert np.array_equal(frame(song, letter, t), frame(song, LINE, t)), t


def test_no_jump_as_the_band_moves_onto_the_next_line(song):
    letter = replace(LINE, highlight="letter")
    p = render.Painter(LINES, song, letter)
    start = p.move_starts[1]
    before, after = start - 1 / 30, start + 1 / 30
    assert p.state(before)[-1][0] == 0 and p.state(after)[-1][0] == 1
    assert np.array_equal(frame(song, letter, before), frame(song, LINE, before))
    near = np.abs(frame(song, letter, after) - frame(song, LINE, after)).max()
    assert near <= 16, "the new line greys only as it moves into the band"
    mid = np.abs(frame(song, letter, 6.5) - frame(song, LINE, 6.5)).max()
    assert 16 < mid, "half way in it is greyer"


def test_a_word_in_latin_letters_lights_whole_as_on_the_upright_video():
    times = (3.0, 3.1, 3.4, 3.5, 3.6, 3.7, 3.8, 4.5, 4.6)
    lit = render.sung_times("We agree 우리", times, 3.0, "letter")
    assert lit == (3.0, 3.0, 3.4, 3.4, 3.4, 3.4, 3.4, 4.5, 4.6)


def test_lines_moved_after_their_letter_times_were_set_keep_them(song):
    text = LINES[0][1]
    times = tuple(3.1 + 0.2 * k for k in range(7))
    given = render.given_times(LINES, replace(song, letters=((3.0, text, times),)))
    moved = ((2.8, text), *LINES[1:])
    sung = render.sung_lines(moved, song, replace(LINE, highlight="letter"), given)
    assert sung[0][0] == pytest.approx(times)


@pytest.mark.parametrize("edge", ["shadow", "outline", "none"])
def test_each_letter_at_one_alpha_draws_as_the_whole_text(edge):
    from PIL import Image, ImageDraw

    style = replace(LINE, lyric_edge=edge)
    f = render.font(render.fonts.resolve(style.font), 48, 700)
    text = "가나 다 Ab"
    whole, each = (Image.new("RGBA", (500, 100), (0, 0, 0, 0)) for _ in range(2))
    render.lettered(ImageDraw.Draw(whole), (250, 50), text, f, 200, style)
    n = sum(not ch.isspace() for ch in text)
    render.lettered_each(ImageDraw.Draw(each), (250, 50), text, f, (200,) * n, style)
    assert np.array_equal(np.asarray(whole), np.asarray(each))
