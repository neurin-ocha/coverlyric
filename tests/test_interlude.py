from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from coverlyric import interlude, render
from coverlyric.project import Project

DEMO = Path(render.__file__).parent / "demo" / "demo.json"
# The demo's lines with an empty entry after the second: nobody sings from 8.0 to 13.5.
LINES = (
    (3.0, "첫 번째 줄이에요"),
    (6.5, "두 번째 줄은 조금 길어요"),
    (8.0, ""),
    (13.5, "마지막 줄입니다"),
)
ON = render.Style(interlude="bars", drift=False)
OFF = replace(ON, interlude="none")


@pytest.fixture(scope="module")
def song() -> render.Song:
    return Project.load(DEMO).song()


def moves(lines):
    return render.moves(tuple(s for s, _ in lines))


def pixels(t: float, song, style) -> np.ndarray:
    return np.asarray(render.Painter(LINES, song, style).image(t).convert("RGB"), dtype=int)


def test_a_gap_runs_from_the_settled_empty_line_to_before_the_next_letter():
    (gap,) = interlude.gaps(LINES, moves(LINES), {3: 13.7})
    start, length = moves(LINES)[2]
    assert gap.start == pytest.approx(max(8.0, start + length))
    assert gap.end == pytest.approx(min(13.7 - interlude.GAP_CLEAR, moves(LINES)[3][0]))
    assert gap.end <= moves(LINES)[3][0]  # gone before the panel moves on


def test_short_gaps_and_the_end_get_no_bars():
    short = ((3.0, "하나"), (5.0, ""), (6.5, "둘"), (9.0, ""))
    assert interlude.gaps(short, moves(short)) == ()


def test_share_is_zero_outside_the_gap_and_one_inside():
    gap = interlude.Gap(10.0, 14.0, 14.3)
    assert interlude.share(9.99, gap) == 0 and interlude.share(14.0, gap) == 0
    assert interlude.share(12.0, gap) == 1
    assert 0 < interlude.share(10.2, gap) < 1


def test_the_row_is_mirrored_and_tapers_to_the_ends():
    h = interlude.heights(np.full(interlude.BANDS, 0.5))
    assert np.allclose(h, h[::-1], atol=0.03)
    assert h[0] < h[interlude.NBAR // 2] and h[0] > 0


def test_levels_rise_fast_and_fall_slowly():
    rate, fps = interlude.RATE, 30
    gap = interlude.Gap(1.0, 3.0, 3.3)
    t = np.arange(4 * rate) / rate
    sound = np.where((t > 1.5) & (t < 2.0), np.sin(2 * np.pi * 110 * t), 0.001).astype(np.float32)
    lev = interlude.levels(sound, 0.0, gap, fps)[:, 0]
    frame = lambda s: round((s - (gap.start - 1)) * fps)
    assert lev[frame(1.6)] > 0.8  # risen within 0.1 s
    assert lev[frame(2.15)] > 0.2  # still falling 0.15 s after the note ends
    assert lev[frame(2.9)] < 0.1


def test_bars_only_in_the_gap(song):
    p = render.Painter(LINES, song, ON)
    (gap,) = p.gap_bars.gaps
    assert p.state(gap.start - 0.05)[-1] is None
    assert p.state((gap.start + gap.end) / 2)[-1] is not None
    assert p.state(gap.end)[-1] is None
    assert p.state(5.0)[-1] is None


def test_nothing_drawn_when_off(song):
    assert render.Painter(LINES, song, OFF).gap_bars is None
    mid = 11.0
    assert render.Painter(LINES, song, OFF).state(mid)[-1] is None


def test_bars_change_only_the_band_in_the_panel(song):
    (gap,) = render.Painter(LINES, song, ON).gap_bars.gaps
    t = (gap.start + gap.end) / 2
    on, off = pixels(t, song, ON), pixels(t, song, OFF)
    changed = np.argwhere(np.abs(on - off).sum(axis=2) > 0)
    assert len(changed)
    g = render.geometry(ON)
    mid = (g.panel[1] + g.panel[3]) / 2
    assert changed[:, 0].min() >= mid - g.row / 2 and changed[:, 0].max() <= mid + g.row / 2
    assert changed[:, 1].min() >= g.panel[0] and changed[:, 1].max() < g.panel[2]


def test_outside_the_gap_the_frame_is_the_same(song):
    for t in (5.0, 15.0):
        assert np.array_equal(pixels(t, song, ON), pixels(t, song, OFF))


def test_the_style_key_round_trips():
    assert render.Style().interlude == "none"
    assert render.Style.from_dict({"interlude": "bars"}).interlude == "bars"


def test_an_empty_last_line_is_a_gap_only_when_given_an_end():
    lines = ((3.0, "하나"), (6.5, "둘"), (9.0, ""))
    assert interlude.gaps(lines, moves(lines)) == ()
    (gap,) = interlude.gaps(lines, moves(lines), end=15.0)
    assert (gap.start, gap.end, gap.letter) == (max(9.0, sum(moves(lines)[2])), 15.0, 15.0)
    assert interlude.gaps(lines, moves(lines), end=10.5) == (), "too short to show"


@pytest.mark.parametrize("look", ["ridges", "brush"])
@pytest.mark.parametrize("ink", ["band", "black"])
def test_each_look_draws_only_in_the_gap_inside_the_panel(song, look, ink):
    style = replace(ON, interlude=look, interlude_ink=ink)
    p = render.Painter(LINES, song, style)
    (gap,) = p.gap_bars.gaps
    t = (gap.start + gap.end) / 2
    on, off = pixels(t, song, style), pixels(t, song, OFF)
    changed = np.argwhere(np.abs(on - off).sum(axis=2) > 0)
    assert len(changed) > 2000
    g = render.geometry(style)
    mid = (g.panel[1] + g.panel[3]) / 2
    assert changed[:, 1].min() >= g.panel[0] and changed[:, 1].max() < g.panel[2]
    assert changed[:, 0].min() >= mid - 3.3 * g.row and changed[:, 0].max() <= mid + 1.5 * g.row
    for t in (5.0, 15.0):
        assert np.array_equal(pixels(t, song, style), pixels(t, song, OFF))
    # Band ink keeps the band's warmth; black ink is a neutral grey, darker than the band ink.
    drawn = on[changed[:, 0], changed[:, 1]]
    warmth = (drawn[:, 0] - drawn[:, 2]).mean()
    assert warmth > 8 if ink == "band" else abs(warmth) < 8
    if ink == "black":
        gold = pixels(t, song, replace(style, interlude_ink="band"))[changed[:, 0], changed[:, 1]]
        assert drawn.sum(axis=1).mean() < gold.sum(axis=1).mean()


def test_ridges_state_holds_what_they_are_drawn_from(song):
    p = render.Painter(LINES, song, replace(ON, interlude="ridges"))
    (gap,) = p.gap_bars.gaps
    state = p.gap_bars.state((gap.start + gap.end) / 2)
    assert len(state) == 1 + len(interlude.RIDGES) * interlude.BANDS
    assert state[0] == 1.0 and all(0 <= v <= 1 for v in state[1:])


def test_an_unknown_look_draws_nothing(song):
    assert render.Painter(LINES, song, replace(ON, interlude="clouds")).gap_bars is None


def band_alpha(pos: float, style: render.Style) -> int:
    layer = render.panel_at(pos, LINES, style)
    g = render.geometry(style)
    return layer.getpixel((round(30 * style.panel_scale), (g.panel[3] - g.panel[1]) // 2))[3]


def test_a_quick_band_is_gone_by_half_the_move_onto_an_empty_line():
    quick = replace(OFF, band_quick=True)
    assert band_alpha(1.5, OFF) > 0 and band_alpha(1.5, quick) == 0
    assert band_alpha(1.25, quick) < band_alpha(1.25, OFF)
    assert band_alpha(2.4, quick) == 0 and band_alpha(2.9, quick) > 0
    for pos in (0.0, 0.5, 1.0, 3.0):
        assert band_alpha(pos, quick) == band_alpha(pos, OFF)
