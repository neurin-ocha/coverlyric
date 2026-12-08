"""Where a Short's lines stand: in place at their first sound with letter highlight, a loop that
reads as one list going round, and the clean line change."""

from dataclasses import replace
from pathlib import Path

import pytest

from coverlyric import render, tall
from coverlyric.project import Project

DEMO = Path(render.__file__).parent / "demo"
CHANGE = tall.CHANGE


def test_a_line_with_letters_starts_change_before_its_first_letter():
    lines = ((1.0, "가나"), (3.0, "다라"))
    out = tall.at_first_sound(lines, [(1.5, 1.7), (3.6, 3.8)])
    assert out == ((1.5 - CHANGE, "가나"), (3.6 - CHANGE, "다라"))


def test_a_line_that_would_start_before_the_one_before_keeps_its_own_start():
    lines = ((1.3, ""), (1.4, "다라"))
    out = tall.at_first_sound(lines, [None, (1.45, 1.6)])
    assert out == ((1.3, ""), (1.4, "다라"))


def test_a_line_does_not_leave_before_its_last_letter_is_lit():
    # The next line is picked up 0.1 s after the last letter: it waits for that letter, then
    # LAST_LIT, rather than coming in CHANGE before its own first letter.
    lines = ((1.0, "가나"), (2.0, "다라"))
    out = tall.at_first_sound(lines, [(1.2, 1.8), (1.9, 2.2)])
    assert out[1] == (pytest.approx(1.8 + tall.LAST_LIT), "다라")
    p = Project.load(DEMO / "demo.json")
    style = replace(tall.shorts(p.style), highlight="letter", clip_from=0.0, clip_to=6.0)
    song = replace(p.song(), letters=((1.0, "가나", (1.2, 1.8)), (2.0, "다라", (1.9, 2.2))))
    painter = tall.Painter(lines, song, style)
    k, _, lit = painter.lyric_state(1.82)
    assert k == 0 and lit[-1][1]


def test_without_letters_nothing_moves():
    lines = ((1.0, "가나"), (3.0, ""))
    assert tall.at_first_sound(lines, [None, None]) == lines


LINES = (
    (8.0, "앞 줄"),
    (9.6, ""),
    (10.2, "여는 줄"),
    (12.0, "가운데"),
    (14.0, "닫는 줄"),
    (15.8, ""),
    (16.5, "다음 노래"),
)
TIMES = [
    (8.2, 8.4),
    None,
    (10.5, 10.7, 10.9),
    (12.3, 12.5, 12.7),
    (14.3, 14.5, 14.7),
    None,
    (16.6,),
]
CLIP, BLEND = (10.0, 16.0), 0.4


def test_a_loop_opens_in_place_on_its_first_line():
    lines, _ = tall.looped(LINES, list(TIMES), CLIP, BLEND)
    assert lines[2] == (CLIP[0] - CHANGE, "여는 줄")


def test_a_loop_ends_with_its_first_line_coming_in():
    lines, times = tall.looped(LINES, list(TIMES), CLIP, BLEND)
    assert lines[-1] == (CLIP[1] - CHANGE, "여는 줄") and times[-1] is None
    assert lines[-2] == (14.0, "닫는 줄")
    assert "다음 노래" not in [x for _, x in lines]


def test_the_moment_the_end_blends_into_shows_the_last_line_all_sung():
    lines, times = tall.looped(LINES, list(TIMES), CLIP, BLEND)
    before = tall.current(CLIP[0] - BLEND, lines)
    assert lines[before] == (9.6, "닫는 줄")
    assert all_sung(times[before], CLIP[0] - BLEND)


def all_sung(times, at) -> bool:
    """Every letter sung by `at`, the last one lit and grown to its full size."""
    return list(times) == sorted(times) and times[-1] <= at - tall.POP_IN


def test_a_long_closing_line_is_all_sung_at_the_moment_the_end_blends_into():
    lines = ((10.2, "여는 줄"), (14.0, "아주 아주 긴 닫는 줄입니다"))
    times = [(10.3, 10.5, 10.7), tuple(14.1 + 0.1 * i for i in range(12))]
    out, got = tall.looped(lines, times, CLIP, 0.5)
    assert out[0] == (pytest.approx(CLIP[0] - 0.5 - CHANGE), "아주 아주 긴 닫는 줄입니다")
    assert len(got[0]) == 12 and all_sung(got[0], CLIP[0] - 0.5)


def test_with_nothing_before_the_clip_a_line_is_put_there():
    lines, times = tall.looped(LINES[2:], list(TIMES[2:]), CLIP, BLEND)
    assert lines[0] == (CLIP[0] - BLEND - CHANGE, "닫는 줄") and len(times[0]) == 3
    assert all_sung(times[0], CLIP[0] - BLEND)
    assert lines[1] == (CLIP[0] - CHANGE, "여는 줄")


def test_a_clip_that_opens_on_music_is_left_as_it_is():
    late = list(TIMES)
    late[2] = (11.5, 11.7, 11.9)
    assert tall.looped(LINES, late, CLIP, BLEND) == (LINES, late)


def painter(**keys) -> tall.Painter:
    p = Project.load(DEMO / "demo.json")
    style = replace(tall.shorts(p.style), clip_from=2.9, clip_to=12.0, **keys)
    letters = tuple(
        (start, text, tuple(start + 0.2 + 0.15 * i for i in range(len(text.replace(" ", "")))))
        for start, text in p.preview_lines()
    )
    return tall.Painter(p.preview_lines(), replace(p.song(), letters=letters), style)


def test_a_letter_loop_painter_goes_round():
    p = painter(highlight="letter", loop=True)
    blend = tall.blend(p.style)
    closing, opening = p.lines[-2][1], p.lines[1][1]
    assert p.lines[0] == (pytest.approx(2.9 - blend - CHANGE), closing)
    assert p.lines[1][0] == pytest.approx(2.9 - CHANGE)
    assert p.lines[-1] == (12.0 - CHANGE, opening)
    assert painter(highlight="letter").lines[-1][0] > 12.0


def test_a_loop_with_a_lead_keeps_its_lines():
    p = painter(highlight="letter", loop=True, loop_lead=1.0)
    assert all(text != p.lines[0][1] or start < 12.0 for start, text in p.lines)
    given = Project.load(DEMO / "demo.json").preview_lines()
    after = [text for (start, _), (_, text) in zip(given, p.lines, strict=True) if start >= 12.0]
    assert after and not any(after), "the song after the clip is not shown"


def test_a_lead_blanks_a_line_first_sung_after_the_clip_whatever_its_moved_start():
    p = Project.load(DEMO / "demo.json")
    style = replace(
        tall.shorts(p.style),
        highlight="letter",
        clip_from=2.0,
        clip_to=12.0,
        loop=True,
        loop_lead=1.0,
    )
    lines = ((3.0, "가나"), (11.95, "다라"))
    letters = ((3.0, "가나", (3.1, 3.3)), (11.95, "다라", (12.2, 12.4)))
    painter = tall.Painter(lines, replace(p.song(), letters=letters), style)
    assert painter.lead and painter.lines[1] == (pytest.approx(12.2 - CHANGE), "")


def test_starts_stay_in_order_so_every_line_is_current_once():
    lines = ((0.9, "가나다"), (1.9, "라마"), (2.5, "바사"))
    out = tall.at_first_sound(lines, [(1.0, 2.0, 3.0), (2.0, 2.5), (2.6, 2.8)])
    starts = [start for start, _ in out]
    assert starts == sorted(starts) and len(set(starts)) == 3
    shown = {tall.current(t / 100, out) for t in range(0, 500)}
    assert shown >= {0, 1, 2}


def test_the_clean_change_clears_the_old_line_first():
    p = Project.load(DEMO / "demo.json")
    style = tall.shorts(p.style)
    lines, song = p.preview_lines(), p.song()
    at = lines[1][0] + 0.3 * CHANGE
    moving = tall.layout(at, lines, song, style)
    clean = tall.layout(at, lines, song, replace(style, line_change="clean"))
    assert clean["gone"]["centre"] < moving["gone"]["centre"]
    assert clean["gone"]["alpha"] < moving["gone"]["alpha"]
    later = tall.layout(
        lines[1][0] + 0.5 * CHANGE, lines, song, replace(style, line_change="clean")
    )
    assert later["gone"]["alpha"] == 0.0
