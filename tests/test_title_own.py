"""The 16:9 title in the owner's own colours: title_colours=own draws the song's title_image as it is,
as the whole title card in the panel; title_top puts lettering in its own colours at the top in place
of the typed title, set with `project set title_top=` and taken out again."""

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from coverlyric import __main__ as entry
from coverlyric import cli, render
from coverlyric.project import Project

DEMO = Path(render.__file__).parent / "demo"
RED, CREAM = (200, 30, 40), (246, 236, 214)


def card(path: Path, size=(600, 300)) -> Path:
    """Cream lettering on a red panel, the way a card cut from a thumbnail comes."""
    img = Image.new("RGBA", size, (*RED, 255))
    ImageDraw.Draw(img).rectangle((150, 120, 449, 179), fill=(*CREAM, 255))
    img.save(path)
    return path


@pytest.fixture(scope="module")
def demo() -> render.Song:
    return Project.load(DEMO / "demo.json").song()


def test_own_draws_the_card_as_it_is_centred_and_no_taller_than_half_the_panel(demo, tmp_path):
    song = replace(demo, title_image=str(card(tmp_path / "c.png")))
    layer = np.asarray(render.opening_panel(song, render.Style(title_colours="own")))
    solid = layer[layer[..., 3] == 255][:, :3]
    colours = {tuple(c) for c in solid}
    assert RED in colours and CREAM in colours, "the card keeps its own colours"
    rows = np.flatnonzero((layer[..., 3] > 0).any(axis=1))
    cols = np.flatnonzero((layer[..., 3] > 0).any(axis=0))
    h, w = layer.shape[:2]
    assert rows.size <= render.CARD_HEIGHT * h + 1
    assert abs((rows[0] + rows[-1]) / 2 - h / 2) <= 1 and abs((cols[0] + cols[-1]) / 2 - w / 2) <= 1


def test_ink_keeps_todays_card_and_an_unreadable_file_the_typed_one(demo, tmp_path):
    song = replace(demo, title_image=str(card(tmp_path / "c.png")))
    ink = np.asarray(render.opening_panel(song, render.Style()))
    assert RED not in {tuple(c) for c in ink[ink[..., 3] == 255][:, :3]}
    typed = np.asarray(render.opening_panel(demo, render.Style()))
    gone = replace(demo, title_image=str(tmp_path / "gone.png"))
    assert (
        np.asarray(render.opening_panel(gone, render.Style(title_colours="own"))) == typed
    ).all()


def test_title_top_replaces_the_typed_title_and_keeps_the_artist(demo, tmp_path):
    style = render.Style()
    top = card(tmp_path / "top.png", (500, 100))
    typed = np.asarray(render.background(demo, style).convert("RGB"), dtype=int)
    lettered = np.asarray(
        render.background(replace(demo, title_top=str(top)), style).convert("RGB"), dtype=int
    )
    cx, y0, s = render.geometry(style).title
    bottom = round(y0 + (render.ARTIST_Y - render.TOP_GAP) * s)
    h = round(render.TOP_HEIGHT * s)
    assert tuple(lettered[bottom - h // 2, cx]) == RED, "the picture in its own colour at the top"
    artist = slice(round(y0 + (render.ARTIST_Y - 12) * s), round(y0 + (render.ARTIST_Y + 12) * s))
    assert np.array_equal(lettered[artist], typed[artist]), "the artist line as before"


def run(capsys, *argv) -> tuple[int, dict]:
    with pytest.raises(SystemExit) as done:
        entry.main([*argv, "--json"])
    out = capsys.readouterr().out.strip().splitlines()
    return done.value.code, json.loads(out[-1])


@pytest.fixture()
def folder(tmp_path) -> Path:
    lyrics = tmp_path / "lyrics.txt"
    lyrics.write_text("첫 줄\n둘째 줄", encoding="utf-8")
    folder = tmp_path / "노래"
    cli.new_project(folder, DEMO / "tone.wav", DEMO / "cover.png", lyrics, "노래")
    return folder


def test_set_and_drop_the_top_lettering(capsys, folder, tmp_path):
    code, _ = run(capsys, "project", "set", str(folder), f"title_top={card(tmp_path / 'a.png')}")
    assert code == 0 and [p.name for p in folder.glob("title-top.*")] == ["title-top.png"]
    _, shown = run(capsys, "project", "show", str(folder))
    assert Path(shown["title_top"]).name == "title-top.png"
    assert Project.load(folder / "project.json").song().title_top.endswith("title-top.png")
    code, _ = run(capsys, "project", "set", str(folder), "title_top=")
    assert code == 0 and not list(folder.glob("title-top.*"))


def test_a_file_that_is_not_a_picture_is_refused(capsys, folder, tmp_path):
    text = tmp_path / "x.png"
    text.write_text("no picture", encoding="utf-8")
    code, _ = run(capsys, "project", "set", str(folder), f"title_top={text}")
    assert code == 2 and not list(folder.glob("title-top.*"))


def test_a_card_saved_again_under_the_same_name_is_drawn_anew(demo, tmp_path):
    path = card(tmp_path / "title.png")
    song = replace(demo, title_image=str(path))
    style = render.Style(title_colours="own")
    first = np.asarray(render.opening_panel(song, style)).copy()
    img = Image.new("RGBA", (600, 300), (20, 120, 40, 255))
    img.save(path)
    render.forget_art()  # what the page does after an upload
    again = np.asarray(render.opening_panel(song, style))
    assert not np.array_equal(first, again)


def test_a_very_wide_top_lettering_fits_the_title_area_and_is_cut_to_its_ink(demo, tmp_path):
    wide = Image.new("RGBA", (1600, 120), (0, 0, 0, 0))
    wide.paste(Image.new("RGBA", (1200, 60), (*RED, 255)), (200, 30))
    path = tmp_path / "wide.png"
    wide.save(path)
    style = render.Style()
    img = np.asarray(render.background(replace(demo, title_top=str(path)), style).convert("RGB"))
    typed = np.asarray(render.background(demo, style).convert("RGB"))
    cx, top, s = render.geometry(style).title
    cols = np.flatnonzero(
        (
            img[top : top + round(render.TITLE_BOX * s)]
            != typed[top : top + round(render.TITLE_BOX * s)]
        ).any(axis=(0, 2))
    )
    assert cols.size and cols[-1] - cols[0] <= render.TOP_WIDTH * s + 2
    rows = np.flatnonzero((img[:, cx] == RED).all(axis=1))
    assert rows.size and rows[-1] - rows[0] + 1 >= round(render.TOP_HEIGHT * s * 0.2), (
        "cut to its ink first"
    )
