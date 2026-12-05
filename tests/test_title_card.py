"""The title card in the lyric panel held from the start until the list rises (opening_hold) and back
at the end over the list (outro_title), with the interlude look on the empty last line until then."""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from coverlyric import render
from coverlyric.project import Project

DEMO = Path(render.__file__).parent / "demo" / "demo.json"
LINES = ((5.0, "첫 번째 줄이에요"), (8.0, "두 번째 줄"), (10.0, ""))
HOLD = render.Style(drift=False, opening_hold=True)


@pytest.fixture(scope="module")
def song():
    return Project.load(DEMO).song()


def panel(p: render.Painter, t: float) -> np.ndarray:
    g = p.g
    return np.asarray(p.image(t).convert("RGB").crop(g.panel), dtype=int)


def rise(lines) -> float:
    start, length = render.moves(tuple(s for s, _ in lines))[0]
    return start + length - min(render.ENTER, start + length)


def test_the_held_title_shows_from_the_start_and_goes_as_the_list_rises():
    steps = render.opening_steps(LINES, HOLD)
    r = rise(LINES)
    assert steps == ((-1.0, 0.0), (r, r + render.HOLD_FADE))
    assert render.opening_at(0.0, steps) == 1.0
    assert render.opening_at(r - 0.01, steps) == 1.0
    assert 0 < render.opening_at(r + render.HOLD_FADE / 2, steps) < 1
    assert render.opening_at(r + render.HOLD_FADE, steps) == 0.0


def test_a_held_title_needs_time_before_the_rise_and_the_opening_on():
    assert render.opening_steps(((2.5, "a"),), HOLD) is None
    assert render.opening_steps(LINES, replace(HOLD, opening=False)) is None
    assert render.opening_steps(LINES, replace(HOLD, intro=3.0)) is None
    # Without the hold this intro is too short for the title at all.
    assert render.opening_steps(LINES, replace(HOLD, opening_hold=False)) is None


def test_the_held_title_is_drawn_and_then_the_panel_is_as_before(song):
    held = render.Painter(LINES, song, HOLD)
    plain = render.Painter(LINES, song, replace(HOLD, opening=False))
    assert np.abs(panel(held, 0.5) - panel(plain, 0.5)).max() > 100
    for t in (rise(LINES) + render.HOLD_FADE + 0.05, 7.0, 12.0):
        assert np.array_equal(panel(held, t), panel(plain, t))


def test_the_outro_starts_after_the_last_line_on_the_video_clock(song):
    style = render.Style(outro_title=12.0)
    assert render.outro_start(LINES, song, style) == 12.0
    assert render.outro_start(LINES, replace(song, lead=1.5), style) == 13.5
    assert render.outro_start(LINES, song, render.Style()) is None
    assert render.outro_start(LINES, song, replace(style, outro_title=9.0)) is None
    assert render.outro_at(11.9, 12.0, 0.5) == (0.0, 0.0)
    assert render.outro_at(12.5, 12.0, 0.5) == (0.5, 0.0)
    assert render.outro_at(13.25, 12.0, 0.5) == (1.0, 0.0), "an empty panel between"
    assert render.outro_at(14.25, 12.0, 0.5) == (1.0, 0.5)
    assert render.outro_at(20.0, 12.0, 0.5) == (1.0, 1.0)
    assert render.outro_at(13.75, 12.0, 0.0) == (1.0, 0.5)
    assert render.outro_at(20.0, None, 0.5) == (0.0, 0.0)


def test_the_list_goes_then_the_panel_is_empty_then_the_title_comes_and_holds(song):
    style = render.Style(drift=False, outro_title=12.0)
    outro = render.Painter(LINES, song, style)
    plain = render.Painter(LINES, song, replace(style, outro_title=0.0))
    # Other lines give the same panel once the list is gone.
    other = render.Painter(((5.0, "첫 번째 줄이에요"), (8.0, "x"), (10.0, "")), song, style)
    assert np.array_equal(panel(outro, 11.5), panel(plain, 11.5))
    assert outro.state(12.5)[5] == 0.0 and outro.state(12.5)[8] == 0.5
    gap = panel(outro, 13.25)
    assert np.abs(gap - panel(plain, 13.25)).max() > 100
    assert np.array_equal(gap, panel(other, 13.25))
    assert outro.state(14.25)[5] == 0.5
    end = panel(outro, 16.0)
    assert np.abs(end - gap).max() > 100
    assert np.array_equal(end, panel(outro, 17.5)), "held to the end"
    assert np.array_equal(end, panel(other, 16.0))


def test_the_gap_before_the_title_is_a_setting(song):
    style = render.Style(drift=False, outro_title=12.0, outro_gap=0.0)
    assert render.Painter(LINES, song, style).state(13.75)[5] == 0.5
    assert render.Style().outro_gap == 0.5


def test_the_interlude_look_fills_the_last_empty_line_until_the_title(song):
    style = render.Style(drift=False, interlude="bars", outro_title=14.0)
    p = render.Painter(LINES, song, style)
    *_, last = p.gap_bars.gaps
    assert last.end == 14.0 + 0.5
    assert p.state(13.0)[7] is not None
    assert p.state(14.6)[7] is None
    assert render.Painter(LINES, song, replace(style, outro_title=0.0)).gap_bars is None


def test_the_player_look_has_the_title_card_at_the_end_too(song):
    style = render.Style(layout="player", drift=False, outro_title=12.0)
    p = render.painter(LINES, song, style)
    assert p.state(16.0)[5] == 1.0
    plain = render.painter(LINES, song, replace(style, outro_title=0.0))
    g = render.geometry(style)
    a = np.asarray(p.image(16.0).convert("RGB").crop(g.panel), dtype=int)
    b = np.asarray(plain.image(16.0).convert("RGB").crop(g.panel), dtype=int)
    assert np.abs(a - b).max() > 100


def test_the_keys_load_from_a_project():
    style = render.Style.from_dict({"opening_hold": 1, "outro_title": "244.5"})
    assert (style.opening_hold, style.outro_title) == (True, 244.5)
    assert (render.Style().opening_hold, render.Style().outro_title) == (False, 0.0)
