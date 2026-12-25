"""Letter times follow their line when the page deletes, restores or inserts a line (#92)."""

from coverlyric import server


def app_with(tmp_path, lines, letters):
    app = server.App(tmp_path)
    app.demo()
    app.project.lines = lines
    app.project.letters = letters
    app.save()
    return app


LINES = [(3.0, "첫 줄"), (6.0, "후렴"), (9.0, "후렴")]
LETTERS = [
    {"n": 2, "text": "후렴", "times": [6.1, 6.4]},
    {"n": 3, "text": "후렴", "times": [9.1, 9.4]},
]


def test_a_deleted_line_does_not_hand_its_letters_to_the_next_line_of_the_same_text(tmp_path):
    app = app_with(tmp_path, LINES, LETTERS)
    app.update({"lines": [[3.0, "첫 줄"], [9.0, "후렴"]]})
    assert app.project.letter_times() == ((9.0, "후렴", (9.1, 9.4)),)
    assert app.project.letters == [
        {"n": 0, "text": "후렴", "times": [6.1, 6.4], "start": 6.0},
        {"n": 2, "text": "후렴", "times": [9.1, 9.4]},
    ]


def test_a_deleted_line_put_back_gets_its_letters_again(tmp_path):
    app = app_with(tmp_path, LINES, LETTERS)
    app.update({"lines": [[3.0, "첫 줄"], [9.0, "후렴"]]})
    app.update({"lines": [[3.0, "첫 줄"], [6.0, "후렴"], [9.0, "후렴"]]})
    assert app.project.letter_times() == (
        (6.0, "후렴", (6.1, 6.4)),
        (9.0, "후렴", (9.1, 9.4)),
    )
    assert app.project.letters == LETTERS


def test_an_edit_undone_gets_its_letters_again(tmp_path):
    app = app_with(tmp_path, LINES, LETTERS)
    app.update({"lines": [[3.0, "첫 줄"], [6.0, "후렴!"], [9.0, "후렴"]]})
    assert app.project.letter_times() == ((9.0, "후렴", (9.1, 9.4)),)
    app.update({"lines": [list(x) for x in LINES]})
    assert app.project.letters == LETTERS


def test_a_parked_entry_is_not_taken_by_a_line_of_the_same_text_elsewhere(tmp_path):
    app = app_with(tmp_path, LINES, LETTERS[:1])
    app.update({"lines": [[3.0, "첫 줄"], [9.0, "후렴"]]})
    assert app.project.letter_times() == ()
    # kept, parked: number 0 with the start of the line it belongs to
    assert app.project.letters == [{"n": 0, "text": "후렴", "times": [6.1, 6.4], "start": 6.0}]


def test_an_inserted_line_moves_the_letters_after_it(tmp_path):
    app = app_with(tmp_path, LINES, LETTERS)
    app.update({"lines": [[1.0, "새 줄"], [3.0, "첫 줄"], [6.0, "후렴"], [9.0, "후렴"]]})
    assert app.project.letter_times() == (
        (6.0, "후렴", (6.1, 6.4)),
        (9.0, "후렴", (9.1, 9.4)),
    )
    assert [e["n"] for e in app.project.letters] == [3, 4]


def test_a_retimed_line_keeps_its_letters(tmp_path):
    app = app_with(tmp_path, LINES, LETTERS)
    app.update({"lines": [[3.0, "첫 줄"], [6.05, "후렴"], [9.0, "후렴"]]})
    assert [e["n"] for e in app.project.letters] == [2, 3]


def test_unchanged_lines_leave_the_letters_as_they_are(tmp_path):
    app = app_with(tmp_path, LINES, LETTERS)
    app.update({"lines": [list(x) for x in LINES]})
    assert app.project.letters == LETTERS
