"""A quick render draws a Short's disc look the cheap way: the disc turned by the nearest pixel and
only the drawn part of each layer laid on the frame. A video to keep is drawn as before."""

from dataclasses import replace
from pathlib import Path

import numpy as np
from PIL import Image

from coverlyric import render, tall
from coverlyric.project import Project

DEMO = Path(render.__file__).parent / "demo" / "demo.json"


def disc_short():
    p = Project.load(DEMO)
    style = replace(
        tall.shorts(p.style),
        upright_look="disc",
        disc_wear="worn",
        bars=True,
        bars_top="TOP",
        bars_bottom="BOTTOM",
        spin=7.0,
    )
    return p.preview_lines(), p.song(), style


def test_a_kept_frame_takes_the_full_drawing():
    lines, song, style = disc_short()
    p = tall.Painter(lines, song, style)
    assert not p.draft and p.cd.resample == Image.BICUBIC
    assert render.painter(lines, song, style) is tall.painter(lines, song, style)
    assert not render.painter(lines, song, style).draft


def test_laying_only_the_drawn_part_of_each_layer_changes_no_byte():
    lines, song, style = disc_short()
    kept = tall.Painter(lines, song, style)
    clipped = tall.Painter(lines, song, style, draft=True)
    clipped.cd.resample = Image.BICUBIC  # leaves the bands and the lines laid by their boxes
    for t in (5.5, 8.0, 8.3):
        assert clipped.raw(t) == kept.raw(t), t


def test_a_draft_frame_differs_only_on_the_disc_and_only_a_little():
    lines, song, style = disc_short()
    kept = tall.Painter(lines, song, style)
    draft = render.painter(lines, song, style, draft=True)
    assert draft.draft and draft.cd.resample == Image.NEAREST
    x0, y0 = kept.disc_at
    _, _, side = tall.disc_place(kept.frame)
    for t in (5.5, 8.0):
        a = np.asarray(kept.image(t), dtype=np.int16)
        b = np.asarray(draft.image(t), dtype=np.int16)
        ys, xs = np.nonzero(np.abs(a - b).max(axis=2))
        assert len(xs), "the disc is turned another way"
        assert x0 <= xs.min() and xs.max() < x0 + side and y0 <= ys.min() and ys.max() < y0 + side
        assert np.abs(a - b).mean() < 0.25
        # At the size a quick render is watched at, still less.
        w, h = (
            kept.frame.w * render.QUICK_SIZE[0] // render.W,
            kept.frame.h * render.QUICK_SIZE[0] // render.W,
        )
        small = [
            np.asarray(Image.fromarray(x.astype(np.uint8)).resize((w, h), Image.BOX), np.int16)
            for x in (a, b)
        ]
        assert np.abs(small[0] - small[1]).mean() < 0.15
