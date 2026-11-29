"""The upright disc's glow, rainbow and shake (discfx.py): off unless set, following the part's
sound, and a loop's motion meeting its start."""

import wave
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
    loud = discfx.loudness(sound, RATE, loop=False)
    assert len(loud) == 41  # 20 a second
    assert loud[:15].max() < 0.2 and loud[25:36].min() > 0.8


def test_onsets_land_on_the_hits():
    sound = clicks(2.0, 0.5)
    low, full = discfx.onsets(sound, RATE, False, discfx.scale(sound, RATE))
    assert len(low) == 200
    peaks = sorted(np.argsort(low)[-4:])
    assert [round(p / 100 * 4) / 4 for p in peaks] == [0.25, 0.75, 1.25, 1.75]
    assert full[peaks].min() > 0.5


def test_a_loops_measures_are_the_parts_own_length():
    sound = clicks(2.0, 0.5)
    low, _ = discfx.onsets(sound, RATE, True, discfx.scale(sound, RATE))
    assert len(low) == 200


def test_the_disc_rests_in_silence_and_moves_on_the_beat():
    still = discfx.Motion(np.zeros(300), np.zeros(300), 3.0, 30, 250)
    assert {pose for pose in still.poses} == {(0.0, 0.0, 0.0)}
    sound = clicks(3.0, 0.5)
    low, full = discfx.onsets(sound, RATE, True, discfx.scale(sound, RATE))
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


def noisy_then_quiet(path: Path, loud_until: float, seconds: float = 10.0) -> Path:
    """A mono WAV: noise up to `loud_until`, then near silence."""
    rate = 48000
    rng = np.random.default_rng(2)
    sound = rng.standard_normal(round(seconds * rate)) * 0.3
    sound[round(loud_until * rate) :] *= 0.001
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((sound * 32767).astype(np.int16).tobytes())
    return path


def loop_painter(tmp_path, **loop) -> tall.Painter:
    song = noisy_then_quiet(tmp_path / "song.wav", 4.0)
    p = Project.load(DEMO / "demo.json")
    style = replace(
        tall.shorts(p.style),
        upright_look="disc",
        clip_from=4.0,
        clip_to=10.0,
        loop=True,
        disc_glow=1.0,
        **loop,
    )
    track = replace(p.song(), audio=str(song), duration=10.0)
    return tall.Painter(((5.0, "가나"), (8.0, "다라")), track, style)


def test_the_lead_glows_with_its_own_sound(tmp_path):
    """A quiet part after a loud lead: the glow follows the video, quiet while the part plays and
    loud once the lead comes in, 0.5 s before the part's end, to the video's last frame."""
    painter = loop_painter(tmp_path, loop_lead=3.0, loop_blend=0.5)
    fx = painter.fx
    assert painter.length() == pytest.approx(8.5)
    assert len(fx.loud) == 1 + 8.5 * discfx.LEVELS
    assert fx.level(round(3.0 * fx.fps)) < 0.1
    assert min(fx.level(round(s * fx.fps)) for s in (6.0, 7.0, 8.0)) > 0.9


def test_a_loops_blend_glows_with_the_song_before_the_part(tmp_path):
    painter = loop_painter(tmp_path, loop_blend=0.5)
    fx = painter.fx
    assert painter.length() == pytest.approx(6.0)
    assert fx.level(round(3.0 * fx.fps)) < 0.1
    assert fx.level(round(5.9 * fx.fps)) > 0.5
