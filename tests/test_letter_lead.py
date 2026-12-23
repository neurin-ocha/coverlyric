"""letter_lead on the 16:9 looks: a line with letter times is moved onto a set lead before its first
letter, never before the line before has its last; 0 keeps every line on its own start."""

from dataclasses import replace
from pathlib import Path

import pytest

from coverlyric import interlude, render, timing
from coverlyric.project import Project

DEMO = Path(render.__file__).parent / "demo" / "demo.json"
LINES = (
    (3.0, "첫 번째 줄이에요"),
    (6.5, "두 번째 줄은 조금 길어요"),
    (8.0, ""),
    (13.5, "마지막 줄입니다"),
)
FIRST = (3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 6.4)
SECOND = (6.45, 6.6, 6.7, 6.8, 6.9, 7.0, 7.1, 7.2, 7.3, 7.4, 7.5)
LAST = (13.9, 14.0, 14.1, 14.2, 14.3, 14.4, 14.5)


@pytest.fixture(scope="module")
def song() -> render.Song:
    demo = Project.load(DEMO).song()
    letters = ((3.0, LINES[0][1], FIRST), (6.5, LINES[1][1], SECOND), (13.5, LINES[3][1], LAST))
    return replace(demo, letters=letters)


def test_off_keeps_the_lines_on_their_starts(song):
    assert render.Painter(LINES, song, render.Style(drift=False)).lines == LINES


def test_each_line_moves_on_a_lead_before_its_first_letter_after_the_last_before(song):
    p = render.Painter(LINES, song, render.Style(drift=False, letter_lead=0.2))
    starts = [s for s, _ in p.lines]
    assert starts[0] == pytest.approx(3.4 - 0.2)
    # 6.45 - 0.2 would move it on while the line before is still lit: after its last letter instead.
    assert starts[1] == pytest.approx(6.4 + render.LETTER_GAP)
    assert starts[2] == 8.0, "an empty entry keeps its start"
    assert starts[3] == pytest.approx(13.9 - 0.2)


def test_letter_times_are_found_on_the_videos_clock(song):
    moved = tuple((s + 1.5, x) for s, x in LINES)
    given = render.given_times(moved, replace(song, lead=1.5))
    assert given[0] == pytest.approx(tuple(x + 1.5 for x in FIRST))
    assert given[2] is None


def test_the_short_rule_is_the_same_rule_with_its_own_constants():
    times = [FIRST, SECOND, None, LAST]
    from coverlyric import tall

    assert tall.at_first_sound(LINES, times) == timing.placed_by_letters(
        LINES, times, tall.CHANGE, tall.LAST_LIT
    )


def test_interlude_bars_still_wait_for_the_next_first_letter(song):
    style = render.Style(drift=False, interlude="bars", letter_lead=0.2)
    p = render.Painter(LINES, song, style)
    (gap,) = p.gap_bars.gaps
    assert gap.end <= 13.9 - interlude.GAP_CLEAR + 1e-9


def test_on_16_9_each_move_is_centred_on_the_placed_start(song):
    p = render.Painter(LINES, song, render.Style(drift=False, letter_lead=0.2))
    moved = render.moves(tuple(s for s, _ in p.lines))
    centres = [start + length / 2 for start, length in moved]
    assert centres[0] == pytest.approx(FIRST[0] - 0.2), (
        "centred letter_lead before the first letter"
    )
    assert centres[1] == pytest.approx(FIRST[-1] + render.LETTER_GAP), (
        "never centred sooner than the gap after the line before's last letter"
    )
    assert centres[3] == pytest.approx(LAST[0] - 0.2)


def test_moved_lines_fill_by_their_own_letter_times(song):
    # letter_lead moves the lines' starts, so their letter times are no longer found by start.
    p = render.Painter(LINES, song, render.Style(drift=False, letter_lead=0.2, highlight="letter"))
    assert p.lines[0][0] != LINES[0][0]
    assert p.sung[0][0] == pytest.approx(FIRST)
    assert p.sung[1][0] == pytest.approx(SECOND)
    assert p.sung[3][0] == pytest.approx(LAST)
