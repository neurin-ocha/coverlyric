"""A song's line and letter times carried onto another recording of it (a new take, or the same one
cut or cleaned): `coverlyric retake`.

Two readings of each line. The first is its shift: the loudness of the singing around the line in the
old take is looked for in the new one, and one path of shifts is chosen through all lines at once, so
a drift or a bar put in is followed while a chorus that comes back does not pull its line away. The
second is one alignment of every line on the new singing (startcheck), which knows nothing of the
first. Where the two agree the line is settled: on the aligned time when the model is sure of it, else on
the shifted one (a voice the model hears poorly still lands near its place), unless the singing there
is not like the old take's either: two poor readings do not vouch for each other. Any other line
keeps the shifted time and is noted with why, for a look. Needs the "align" extra, like `coverlyric align`."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise

import numpy as np

from . import align, startcheck

HOP = 0.01  # seconds a frame of the loudness curve, and the step of the shifts tried
BEFORE, AFTER = 1.0, 0.5  # seconds of singing around a line that are compared
LONGEST = 4.0  # seconds a line without letter times is taken to last, at most
REACH = 10.0  # seconds a line may move, at least; more when the takes differ more in length
SLOPE = 0.5  # what a second of difference between two lines' shifts costs, against a match of 0..1
JUMP = 1.0  # the most it costs, so that a part put in or cut out is one jump
AGREE = 0.25  # seconds between the shifted and the aligned start within which they agree
ALIKE = 0.7  # the match below which a shift needs a line the model is sure of (a line sung anew)


@dataclass(frozen=True)
class Shift:
    lag: float  # seconds the line moves
    match: float  # how alike the singing is there, -1..1


@dataclass
class Retaken:
    lines: list[tuple[float | None, str]]
    letters: list[dict]
    unsure: dict[int, str]  # line number: why its shifted time was kept
    rows: list[dict]


def curve(voice: np.ndarray, rate: int) -> np.ndarray:
    """The loudness of the singing, log scale, a value every HOP seconds, smoothed over 50 ms."""
    hop = round(rate * HOP)
    count = len(voice) // hop
    level = np.sqrt((voice[: count * hop].reshape(count, hop) ** 2).mean(1))
    return np.convolve(np.log10(level + 1e-4), np.ones(5) / 5, mode="same")


def spans(lines: list[tuple[float | None, str]], letters: list[dict]) -> dict[int, tuple]:
    """Where each timed, sung line is heard: index in lines to (first letter, last letter)."""
    timed = sorted(t for t, _ in lines if t is not None)
    at = {int(e["n"]) - 1: e for e in letters if e.get("times")}
    out = {}
    for i, (t, text) in enumerate(lines):
        if t is None or not text.strip():
            continue
        if i in at and at[i].get("text") == text:
            out[i] = (at[i]["times"][0], at[i]["times"][-1])
        else:
            out[i] = (t, min(next((x for x in timed if x > t), t + LONGEST), t + LONGEST))
    return out


def matches(old: np.ndarray, new: np.ndarray, first: float, last: float, reach: int) -> np.ndarray:
    """How well the stretch of `old` matches `new` moved by -reach..reach frames, -1..1 each."""
    a = max(0, round((first - BEFORE) / HOP))
    piece = old[a : round((last + AFTER) / HOP)]
    if len(piece) < 2:
        return np.zeros(2 * reach + 1)
    floor = float(new.min())
    padded = np.pad(new, (reach, reach + len(piece) + a), constant_values=floor)
    seen = np.lib.stride_tricks.sliding_window_view(
        padded[a : a + 2 * reach + len(piece)], len(piece)
    )
    piece = piece - piece.mean()
    seen = seen - seen.mean(1, keepdims=True)
    size = np.linalg.norm(piece) * np.linalg.norm(seen, axis=1)
    return seen @ piece / np.maximum(size, 1e-9)


def highest(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The highest value of `x` up to each place, and where it is."""
    top = np.maximum.accumulate(x)
    return top, np.maximum.accumulate(np.where(x == top, np.arange(len(x)), 0))


def path(scores: list[np.ndarray]) -> list[int]:
    """The index into each row of scores that makes the best path: the matches summed, less SLOPE for
    each second between neighbours' shifts, JUMP at the most."""
    count = len(scores[0])
    ramp = SLOPE * HOP * np.arange(count)
    best, came = scores[0], []
    for row in scores[1:]:
        below, i = highest(best + ramp)
        above, j = highest((best - ramp)[::-1])
        below, above, j = below - ramp, above[::-1] + ramp, (count - 1 - j)[::-1]
        value, source = np.maximum(below, above), np.where(below >= above, i, j)
        top = int(best.argmax())
        far = best[top] - JUMP > value
        came.append(np.where(far, top, source))
        best = np.where(far, best[top] - JUMP, value) + row
    out = [int(best.argmax())]
    for source in reversed(came):
        out.append(int(source[out[-1]]))
    return out[::-1]


def shifts(
    lines: list[tuple[float | None, str]],
    letters: list[dict],
    old: tuple[np.ndarray, int],
    new: tuple[np.ndarray, int],
) -> dict[int, Shift]:
    """Each sung line's shift from the old take's singing to the new one's (samples and their rate)."""
    heard = sorted(spans(lines, letters).items(), key=lambda item: item[1])
    if not heard:
        raise ValueError("no line has a time to carry over")
    a, b = curve(*old), curve(*new)
    reach = round(max(REACH, abs(len(a) - len(b)) * HOP + REACH / 2) / HOP)
    scores = [matches(a, b, first, last, reach) for _, (first, last) in heard]
    return {
        i: Shift(round((k - reach) * HOP, 3), round(float(row[k]), 2))
        for (i, _), row, k in zip(heard, scores, path(scores), strict=True)
    }


def shifted(
    lines: list[tuple[float | None, str]], letters: list[dict], moves: dict[int, Shift]
) -> tuple[list[tuple[float | None, str]], list[dict]]:
    """The lines and their letter times moved by their shifts. An empty line moves with the sung line
    before it (the first ones with the one after), and stays before the next."""
    out: list[tuple[float | None, str]] = list(lines)
    order = sorted((t, i) for i, (t, _) in enumerate(lines) if t is not None)
    lag = next(moves[i].lag for _, i in order if i in moves)
    for t, i in order:
        lag = moves[i].lag if i in moves else lag
        out[i] = (round(max(0.0, t + lag), 3), lines[i][1])
    for (_, i), (_, after) in pairwise(order):
        if i not in moves:
            out[i] = (min(out[i][0], round(max(0.0, out[after][0] - 0.05), 3)), lines[i][1])
    carried = []
    for e in letters:
        i = int(e.get("n", 0)) - 1
        lag = moves[i].lag if i in moves else 0.0
        times = [round(max(0.0, x + lag), 3) for x in e.get("times", [])]
        carried.append({**e, "times": times})
    return out, carried


def settle(
    lines: list[tuple[float | None, str]],
    letters: list[dict],
    moves: dict[int, Shift],
    heard: startcheck.Heard,
    end: float,
) -> Retaken:
    """The shifted `lines` and `letters` with each line the alignment confirms set to it; `end` is the
    new take's length."""
    rows = {
        r.n - 1: r
        for r in startcheck.judged(
            startcheck.rows(heard.chosen, heard.marks, heard.letters), heard.edges, heard.lettered
        )
    }
    order = sorted((lines[i][0], i) for i in moves)
    ends = {i: order[k + 1][0] if k + 1 < len(order) else end for k, (_, i) in enumerate(order)}
    fresh = {
        e["n"] - 1: e
        for e in align.entries(heard.chosen, heard.marks, [s[0] for s in heard.letters], ends)
    }
    kept = [dict(e) for e in letters]
    out, unsure, report = list(lines), {}, []
    before = -1.0
    for t, i in order:
        row, entry, start, why, away = rows.get(i), None, t, "", None
        if t >= end:
            why = "past the end"
        elif row is None:
            why = "nothing to align"
        else:
            away = -row.off - (align.LEAD if i in heard.lettered else 0.0)
            if abs(away) > AGREE:
                why = f"aligned {away:+.2f} s away" + ("" if row.sure else ", not heard clearly")
            elif not row.sure:
                if moves[i].match < ALIKE:
                    why = "sung differently, not heard clearly"
            elif not before < t + away < ends[i]:
                why = "order"
            else:
                start = round(max(0.0, t + away), 3)
                if i in heard.lettered:
                    entry = fresh[i]
                    if wrong := align.trouble(entry["times"], start, ends[i]):
                        start, entry, why = t, None, f"letters {wrong}"
        if entry:
            kept = align.merged(kept, [entry])
        if start <= before and not why:
            why = "order"
        before = max(before, start)
        out[i] = (start, lines[i][1])
        if why:
            unsure[i + 1] = why
        report.append(
            {
                "n": i + 1,
                "from": round(t - moves[i].lag, 3),
                "start": start,
                "lag": moves[i].lag,
                "match": moves[i].match,
                "aligned": None if away is None else round(away, 3),
                "score": None if row is None else row.score,
                "unsure": why,
                "text": lines[i][1],
            }
        )
    return Retaken(out, kept, unsure, report)


def worst_first(rows: list[dict]) -> list[int]:
    """The unsure lines in the order to look at them: those without a second reading, then the two
    readings furthest apart, then the singing least like the old take's."""

    def signal(r: dict) -> tuple:
        apart = np.inf if r["aligned"] is None else abs(r["aligned"])
        return (-apart if apart > AGREE else 0.0, r["match"])

    return [r["n"] for r in sorted((r for r in rows if r["unsure"]), key=signal)]


def moved_time(t: float, rows: list[dict]) -> float:
    """Where a time of the old take that hangs on no line falls in the new one, between the lines."""
    at = sorted((r["from"], r["start"] - r["from"]) for r in rows)
    return round(max(0.0, t + float(np.interp(t, *zip(*at, strict=True)))), 2)
