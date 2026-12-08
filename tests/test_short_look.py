"""The upright disc look's finer keys: the glow's reach, lift and colour, the loop's ease, the
shake measured against the part, the corners, the lettered title, the artist's font and the
scrim. Each is off at its default."""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from coverlyric import discfx, fonts, render, server, tall
from coverlyric.project import Project

DEMO = Path(render.__file__).parent / "demo"


def painter(song_extra: dict | None = None, **keys) -> tall.Painter:
    p = Project.load(DEMO / "demo.json")
    style = replace(
        tall.shorts(p.style), upright_look="disc", clip_from=0.0, clip_to=6.0, loop=True, **keys
    )
    return tall.Painter(p.preview_lines(), replace(p.song(), **(song_extra or {})), style)


def frame(p: tall.Painter, at: float = 2.0) -> np.ndarray:
    return np.asarray(p.image(at).convert("RGB"), np.int16)


def test_a_reaching_glow_lights_the_frame_far_from_the_disc():
    near = frame(painter(disc_glow=1.0))
    far = frame(painter(disc_glow=1.0, glow_reach=2.0))
    corner = (slice(1000, 1100), slice(0, 60))  # left of the disc, between the bands
    assert far[corner].mean() > near[corner].mean() + 3


def test_the_glow_takes_a_colour_given_to_it():
    p = painter(disc_glow=1.0, glow_reach=2.0, glow_colour="#00ff00")
    glow = p.fx.glows[0].image
    assert glow.getpixel((5, 5))[:3] == (0, 255, 0)


def test_lift_whitens_the_glow():
    plain = painter(disc_glow=1.0, glow_reach=2.0).fx.glows[0].image.getpixel((5, 5))
    lifted = (
        painter(disc_glow=1.0, glow_reach=2.0, glow_lift=1.0).fx.glows[0].image.getpixel((5, 5))
    )
    assert lifted[:3] == (255, 236, 200) and plain[:3] != lifted[:3]


def test_without_ease_a_loops_last_pose_is_its_own():
    eased = painter(disc_shake=1.0)
    free = painter(disc_shake=1.0, disc_ease=False)
    cd = eased.cd.at(0)
    end = eased.fx.frames
    assert eased.fx.on(cd, 0, 0, end)[1:] == eased.fx.on(cd, 0, 0, 0)[1:]
    assert free.fx.motion.at(end) == eased.fx.motion.at(end)
    assert free.fx.on(cd, 0, 0, end)[1:] != eased.fx.on(cd, 0, 0, 0)[1:]


def test_the_part_scale_is_the_parts_own_99th_percentile():
    sound = np.random.default_rng(3).standard_normal(48000).astype(np.float32)
    low, full = discfx.flux(np.concatenate([sound, sound]), 48000)
    assert discfx.own_scale(sound, 48000) == pytest.approx(
        (np.percentile(low, 99), np.percentile(full, 99)), rel=1e-6
    )


def test_the_shake_can_be_measured_against_the_part():
    song = painter(disc_shake=1.0).fx.motion.poses
    part = painter(disc_shake=1.0, shake_scale="part").fx.motion.poses
    assert song != part


def test_the_corners_darken_and_the_middle_stays():
    p = Project.load(DEMO / "demo.json")
    style = tall.shorts(p.style)
    plain = np.asarray(tall.backdrop(p.song(), style), np.int16)
    dark = np.asarray(tall.backdrop(p.song(), replace(style, upright_vignette=0.8)), np.int16)
    assert (dark[960, 540] == plain[960, 540]).all()
    assert dark[5, 5, :3].sum() < 0.5 * plain[5, 5, :3].sum()
    assert (dark[..., 3] == plain[..., 3]).all()


def lettering(tmp_path: Path) -> str:
    """Dark strokes on white, as a lettered title is drawn."""
    img = Image.new("RGBA", (600, 200), (255, 255, 255, 255))
    ImageDraw.Draw(img).rectangle((40, 60, 560, 140), fill=(20, 20, 20, 255))
    img.save(tmp_path / "title.png")
    return str(tmp_path / "title.png")


def test_the_lettered_title_is_drawn_light_in_place_of_the_text(tmp_path):
    image = {"title_image": lettering(tmp_path)}
    text = painter(image).base
    drawn = painter(image, title_image_px=150).base
    assert painter(image).base.tobytes() == painter().base.tobytes()
    a, b = np.asarray(text, np.int16), np.asarray(drawn, np.int16)
    changed = np.nonzero(np.abs(a - b).max(axis=-1) > 30)
    assert len(changed[0]) and changed[0].max() < tall.disc_place(painter().frame)[1]
    assert (np.asarray(drawn)[changed][:, :3] > 200).any()


def test_the_artist_line_takes_its_own_font():
    other = next(key for key in fonts.BUNDLED if key != render.Style().font)
    assert painter().base.tobytes() != painter(artist_font=other).base.tobytes()


def test_the_page_refuses_an_artist_font_from_elsewhere(tmp_path):
    app = server.App(tmp_path)
    app.demo()
    with pytest.raises(ValueError):
        app.update({"style": app.state()["style"] | {"artist_font": "//host/share/font.ttf"}})


def test_the_scrim_darkens_round_the_lines_only():
    plain = frame(painter())
    scrim = frame(painter(scrim=0.8))
    darker = (plain - scrim).max(axis=-1) > 0
    rows = np.nonzero(darker.any(axis=1))[0]
    assert len(rows) and darker.sum() > 10000
    assert rows.min() > 400 and rows.max() < 1700
