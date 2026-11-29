"""The upright disc's glow, rainbow and shake (discfx.py): off unless set, following the part's
sound, and a loop's motion meeting its start."""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from coverlyric import discfx, render, tall
from coverlyric.project import Project

DEMO = Path(render.__file__).parent / "demo"
RATE = 8000


def clicks(seconds: float, every: float, rate: int = RATE) -> np.ndarray:
    """Short bursts of a low tone and noise, `every` seconds."""
    rng = np.random.default_rng(1)
    sound = np.zeros(round(seconds * rate), np.float32)
    burst = round(0.03 * rate)
    t = np.arange(burst) / rate
    hit = (np.sin(2 * np.pi * 60 * t) + 0.5 * rng.standard_normal(burst)) * np.exp(-t / 0.01)
    for at in np.arange(0.25, seconds - 0.1, every):
        k = round(at * rate)
        sound[k : k + burst] += hit.astype(np.float32)
    return sound


def test_louder_frames_read_louder():
    sound = np.concatenate([np.full(RATE, 0.01), np.full(RATE, 0.5)]).astype(np.float32)
    loud = discfx.loudness(sound, RATE, 30, loop=False)
    assert len(loud) == 60
    assert loud[:20].max() < 0.2 and loud[-20:].min() > 0.8


def test_onsets_land_on_the_hits():
    low, full = discfx.onsets(clicks(2.0, 0.5), RATE, loop=False)
    assert len(low) == 200
    peaks = sorted(np.argsort(low)[-4:])
    assert [round(p / 100 * 4) / 4 for p in peaks] == [0.25, 0.75, 1.25, 1.75]
    assert full[peaks].min() > 0.5


def test_a_loops_measures_are_the_parts_own_length():
    low, _ = discfx.onsets(clicks(2.0, 0.5), RATE, loop=True)
    assert len(low) == 200


def test_the_disc_rests_in_silence_and_moves_on_the_beat():
    still = discfx.Motion(np.zeros(300), np.zeros(300), 3.0, 30, 250)
    assert {pose for pose in still.poses} == {(0.0, 0.0, 0.0)}
    low, full = discfx.onsets(clicks(3.0, 0.5), RATE, loop=True)
    moved = discfx.Motion(low, full, 3.0, 30, 250)
    assert max(abs(y) for _, _, y in moved.poses) > 0.5
    assert max(abs(ty) for _, ty, _ in moved.poses) > 0.2


def disc_painter(**fx) -> tall.Painter:
    p = Project.load(DEMO / "demo.json")
    style = replace(
        tall.shorts(p.style), upright_look="disc", clip_from=0.0, clip_to=6.0, loop=True, **fx
    )
    return tall.Painter(p.preview_lines(), p.song(), style)


def test_all_off_makes_nothing():
    painter = disc_painter()
    assert painter.fx is None and not discfx.wanted(painter.style)


@pytest.mark.parametrize("key", ["disc_glow", "disc_rainbow", "disc_shake"])
def test_each_one_changes_the_disc_frame(key):
    at = 2.0
    off = np.asarray(disc_painter().image(at).convert("RGB"), np.int16)
    on = np.asarray(disc_painter(**{key: 1.0}).image(at).convert("RGB"), np.int16)
    assert np.abs(on - off).max() > 10


def test_a_loops_shake_ends_in_its_first_pose():
    painter = disc_painter(disc_shake=1.0)
    fx = painter.fx
    assert fx is not None
    cd = painter.cd.at(0)
    first = fx.on(cd, 0, 0, 0)
    last = fx.on(cd, 0, 0, fx.frames)
    assert first[0].size == last[0].size and first[1:] == last[1:]
