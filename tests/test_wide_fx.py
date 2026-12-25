"""The disc effects on the 16:9 case look (discfx: disc_glow, disc_rainbow, disc_shake), the backdrop
brightening with the song (backdrop_lift) and the worn CD (disc_wear); all off, nothing changes."""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from coverlyric import discfx, render
from coverlyric.project import Project

DEMO = Path(render.__file__).parent / "demo" / "demo.json"


@pytest.fixture(scope="module")
def project():
    return Project.load(DEMO)


def painter(project, **keys) -> render.Painter:
    style = replace(project.style, layout="case", drift=False, **keys)
    return render.Painter(project.preview_lines(), project.song(), style, shared=None)


def frame(p: render.Painter, t: float) -> np.ndarray:
    return np.asarray(p.image(t).convert("RGB"), dtype=int)


def loudest(p: render.Painter) -> float:
    """A time after the slide where the song is near its loudest."""
    k = int(np.argmax(p.fx.loud if p.fx is not None else p.loud)) / discfx.LEVELS
    return max(3.0, round(k, 1))


def test_off_draws_no_effects_and_keeps_the_frame(project):
    p = painter(project)
    assert p.fx is None and p.lifted is None
    assert len(p.state(6.0)[0]) == 2, "the CD's state is its place and its turn alone"


def test_the_glow_lights_round_the_cd_and_follows_it_as_it_slides(project):
    off, lit = painter(project), painter(project, disc_glow=1.0, glow_reach=2.0)
    t = loudest(lit)
    diff = np.abs(frame(lit, t) - frame(off, t)).sum(axis=2)
    g = lit.g
    cy = (g.case[1] + g.case[3]) // 2
    assert diff[cy, g.disc_x + g.disc_r + 20] > 0, "light just past the CD's rim"
    blank = Image.new("RGBA", (render.W, render.H), (0, 0, 0, 255))
    near, far = blank.copy(), blank.copy()
    lit.fx.behind(near, 10, (600, cy))
    lit.fx.behind(far, 10, (900, cy))
    a, b = np.asarray(near)[cy, :, 0].astype(int), np.asarray(far)[cy, :, 0].astype(int)
    assert abs(int(np.argmax(b)) - int(np.argmax(a)) - 300) <= 2, "the light moves with the CD"


def test_shake_moves_the_cd_on_the_beat_and_rainbow_colours_it(project):
    off = painter(project)
    shaken = painter(project, disc_shake=1.0)
    assert len(shaken.state(6.0)[0]) == 3, "a frame index: the sound changes every frame"
    poses = [shaken.fx.motion.at(i) for i in range(len(shaken.fx.motion.poses))]
    assert max(abs(y) for _, _, y in poses) > 0.5, "the demo tune's beats bounce the CD"
    rainbow = painter(project, disc_rainbow=1.0)
    t = loudest(rainbow)
    g = rainbow.g
    cy = (g.case[1] + g.case[3]) // 2
    box = (slice(cy - g.disc_r, cy + g.disc_r), slice(g.case[2], g.disc_x + g.disc_r))
    assert (frame(rainbow, t)[box] != frame(off, t)[box]).any()


def test_the_backdrop_brightens_as_the_song_gets_loud(project):
    p = painter(project, backdrop_lift=1.0)
    loud = int(np.argmax(p.loud))
    quiet = int(np.argmin(p.loud[60:])) + 60
    t_loud, t_quiet = max(3.0, loud / discfx.LEVELS), max(3.0, quiet / discfx.LEVELS)
    corner = (slice(1000, 1070), slice(10, 80))
    brighter = frame(p, t_loud)[corner].mean() - frame(painter(project), t_loud)[corner].mean()
    assert brighter > 0
    assert p.loud[int(t_loud * discfx.LEVELS)] > p.loud[int(t_quiet * discfx.LEVELS)]


def test_a_worn_cd_changes_only_the_cd(project):
    clean, worn = painter(project), painter(project, disc_wear="worn")
    a, b = frame(clean, 6.0), frame(worn, 6.0)
    changed = np.argwhere((a != b).any(axis=2))
    g = clean.g
    cy = (g.case[1] + g.case[3]) // 2
    assert len(changed)
    far = np.hypot(changed[:, 1] - g.disc_x, changed[:, 0] - cy).max()
    assert far <= g.disc_r + 2


def test_the_effects_hear_silence_in_the_tail_not_the_songs_start(project):
    style = replace(project.style, layout="case", drift=False, disc_glow=1.0, tail=3.0)
    lines, song = render.padded(project.preview_lines(), project.song(), style)
    p = render.Painter(lines, song, style, shared=None)
    last = round(song.duration * render.rate(style)) - 1
    assert p.fx.level(last) < 0.05, "the tail is silent"


def test_no_shared_turns_are_made_when_the_effects_draw_the_cd(project):
    style = replace(project.style, layout="case", spin=4.0)
    assert render.turn_set(style) is not None
    for keys in ({"disc_glow": 0.5}, {"disc_shake": 0.5}, {"backdrop_lift": 0.5}):
        assert render.turn_set(replace(style, **keys)) is None, keys
