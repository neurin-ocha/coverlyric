"""Opening and outro options of the 16:9 looks: the list kept through the outro (outro_keep), the
title card's fade (outro_fade), a held title for a short intro (opening_hold_least) and the interlude
look over the intro and after the last line (interlude_edges). Off, nothing changes."""

from dataclasses import replace
from pathlib import Path

import pytest

from coverlyric import interlude, render
from coverlyric.project import Project

DEMO = Path(render.__file__).parent / "demo" / "demo.json"
LINES = ((5.0, "첫 번째 줄이에요"), (8.0, "두 번째 줄"), (10.0, ""))
EARLY = ((1.5, "첫 번째 줄이에요"), (8.0, "두 번째 줄"))


@pytest.fixture(scope="module")
def song():
    return Project.load(DEMO).song()


def test_keep_lets_the_list_go_before_the_title_starts_to_come():
    assert render.outro_at(14.0, 16.0, 0.4, 1.0, keep=True) == (0.0, 0.0)
    assert render.outro_at(14.9, 16.0, 0.4, 1.0, keep=True) == (0.3, 0.0)
    assert render.outro_at(15.6, 16.0, 0.4, 1.0, keep=True) == (1.0, 0.0), "gone outro_gap before"
    assert render.outro_at(16.5, 16.0, 0.4, 1.0, keep=True) == (1.0, 0.5)
    assert render.outro_at(17.0, 16.0, 0.4, 1.0, keep=True) == (1.0, 1.0)


def test_the_fade_sets_how_long_the_title_takes_and_its_default_is_todays():
    assert render.outro_at(14.25, 12.0, 0.5) == render.outro_at(14.25, 12.0, 0.5, render.OUTRO_FADE)
    assert render.outro_at(13.75, 12.0, 0.0, 0.5) == (1.0, 1.0)
    assert render.Style().outro_fade == render.OUTRO_FADE


def test_a_short_intro_keeps_its_held_title_when_asked():
    hold = render.Style(opening_hold=True)
    assert render.opening_steps(EARLY, hold) is None, "today: too soon, no title"
    steps = render.opening_steps(EARLY, render.Style(opening_hold=True, opening_hold_least=0))
    start, length = render.moves((1.5, 8.0))[0]
    rise = start + length - min(render.ENTER, start + length)
    assert steps == ((-1.0, 0.0), (rise, rise + render.HOLD_FADE))


def test_keep_ends_the_last_gap_when_the_list_is_gone(song):
    style = render.Style(interlude="bars", outro_title=14.0, outro_gap=0.4, outro_keep=True)
    *_, last = render.bars_of(LINES, song, style).gaps
    assert last.end == pytest.approx(14.0 - 0.4)
    plain = render.Style(interlude="bars", outro_title=14.0)
    *_, last = render.bars_of(LINES, song, plain).gaps
    assert last.end == pytest.approx(14.0 + interlude.EASE_OUT)


def test_edges_put_the_look_over_the_intro_and_after_the_last_line(song):
    style = render.Style(interlude="bars", interlude_edges=True)
    gaps = render.bars_of(LINES, song, style).gaps
    start, length = render.moves((5.0, 8.0, 10.0))[0]
    assert gaps[0].start == render.EDGE_FROM and gaps[0].end == pytest.approx(
        min(5.0 - interlude.GAP_CLEAR, start + length - render.ENTER)
    )
    assert gaps[-1].end == pytest.approx(song.duration - render.EDGE_TO)
    p = render.Painter(LINES, song, replace(style, drift=False))
    assert p.steps is None, "no title in the panel under the bars"
    assert render.bars_of(LINES, song, render.Style(interlude="bars")) is None


def test_an_intro_too_short_for_bars_keeps_its_held_title(song):
    style = render.Style(
        drift=False, interlude="bars", interlude_edges=True, opening_hold=True, opening_hold_least=0
    )
    p = render.Painter(EARLY, song, style)
    assert not (p.gap_bars and p.gap_bars.gaps and p.gap_bars.gaps[0].start < EARLY[0][0])
    assert p.state(0.5)[5] == 1.0, "no bars in so short an intro: the title shows"
