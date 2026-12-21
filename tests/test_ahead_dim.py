"""ahead_dim: the lines still to come drawn dimmer, the line sung and the lines sung as before."""

from dataclasses import replace
from pathlib import Path

import numpy as np

from coverlyric import render, tall
from coverlyric.project import Project

LINES = ((0.0, "지난 줄"), (5.0, "부르는 줄"), (10.0, "다음 줄"), (15.0, "그 다음 줄"))


def rows(style: render.Style) -> tuple[int, int, int]:
    """The brightest alpha in the row above the middle, the middle and the row below."""
    panel = np.asarray(render.panel_at(1.0, LINES, style))[..., 3].astype(int)
    row, mid = round(render.geometry(style).row * render.SS), panel.shape[0] // 2
    band = (slice(mid - row // 3, mid + row // 3),)
    above = panel[mid - row - row // 3 : mid - row + row // 3]
    below = panel[mid + row - row // 3 : mid + row + row // 3]
    return int(above.max()), int(panel[band].max()), int(below.max())


def test_the_default_is_todays_look():
    assert render.Style().ahead_dim == 0.0
    assert rows(render.Style()) == rows(render.Style(ahead_dim=0.0))


def test_only_the_lines_to_come_are_dimmer():
    above, now, below = rows(render.Style())
    above_d, now_d, below_d = rows(render.Style(ahead_dim=0.5))
    assert (above_d, now_d) == (above, now), "the line sung and the one before keep their look"
    assert abs(below_d - below * 0.5) <= 3


def test_a_shorts_next_line_is_dimmer_and_grows_from_that_look():
    p = Project.load(Path(render.__file__).parent / "demo" / "demo.json")
    style = replace(tall.shorts(p.style), clip_from=6.5, clip_to=12.0)
    plain = tall.layout(6.5, p.preview_lines(), p.song(), style)
    dim = tall.layout(6.5, p.preview_lines(), p.song(), replace(style, ahead_dim=0.5))
    assert plain["next"]["alpha"] == tall.NEXT_ALPHA
    assert dim["next"]["alpha"] == tall.NEXT_ALPHA * 0.5
    assert dim["now"]["alpha"] == plain["now"]["alpha"] == 1.0
    a0 = tall.NEXT_ALPHA * 0.5
    moves = [
        f
        for t in np.arange(6.5, 12.0, 0.02)
        if 0
        < (f := tall.layout(t, p.preview_lines(), p.song(), replace(style, ahead_dim=0.5)))[
            "progress"
        ]
        < 1
    ]
    assert moves, "a line moves in inside the clip"
    for f in moves:
        assert abs(f["now"]["alpha"] - (a0 + (1 - a0) * f["progress"])) < 1e-9
