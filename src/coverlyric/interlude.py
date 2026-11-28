"""Bars that move with the music in the lyric panel while nobody sings (Style.interlude = "bars").

A gap is an empty entry of the lyrics followed by another entry. The bars come in once the panel has
settled on the empty entry and are gone by the earlier of GAP_CLEAR seconds before the next line's first
letter and the moment the panel starts moving to it. A gap that leaves less than MIN_SHOW seconds of
full bars gets none, and the empty entry at the end of the song is not a gap.

The bars are NBAR rounded bars in the band colour across the band's place, mirrored up and down about
its middle and left and right: the middle bars follow the low notes, the end bars the high ones. Their
heights come from BANDS log-spaced bands between LOW_HZ and HIGH_HZ of a WINDOW-sample Hann window at
each video frame, each band in dB against its own LEVEL_RANGE percentiles inside the gap, followed with
a quick rise (RISE) and a slow fall (FALL), and shaped by an envelope that tapers the row at both ends.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import pairwise

import numpy as np
from PIL import Image, ImageDraw

EASE_IN, EASE_OUT = 0.5, 0.5  # seconds
GAP_CLEAR = 0.3  # seconds between the bars being gone and the next line's first letter
MIN_SHOW = 1.0  # seconds of full bars a gap must leave
NBAR, BANDS = 28, 7
LOW_HZ, HIGH_HZ = 60.0, 12000.0
WINDOW, RATE = 4096, 22050
LEVEL_RANGE = (20, 98)  # percentiles of a band's dB in the gap that map to 0 and 1
RISE, FALL = 0.045, 0.24  # seconds: time constants of the follower
FLOOR = 0.10  # a silent bar keeps this share of its height
TAPER = 0.30  # the end bars reach this share of the middle ones
BAR_WIDTH = 0.48  # of the pitch: the gaps are about as wide as the bars
HEIGHT = 0.42  # half height of the tallest bar, in rows
ALPHA = 240


@dataclass(frozen=True)
class Gap:
    start: float  # the panel rests on the empty entry
    end: float  # the bars are gone
    letter: float  # the next line's first letter


def smooth(u: float) -> float:
    u = min(1.0, max(0.0, u))
    return u * u * (3 - 2 * u)


def gaps(
    lines: tuple[tuple[float, str], ...],
    moves: tuple[tuple[float, float], ...],
    first_letters: dict[int, float] | None = None,
) -> tuple[Gap, ...]:
    """The gaps of these lines, given the panel's move (start, length) onto each line and, by line
    index, the first letter's time where it is known (otherwise the line's start)."""
    first_letters = first_letters or {}
    out = []
    for k in range(len(lines) - 1):
        if lines[k][1]:
            continue
        nxt = k + 1
        letter = first_letters.get(nxt, lines[nxt][0])
        start = max(lines[k][0], sum(moves[k]))
        end = min(letter - GAP_CLEAR, moves[nxt][0])
        if end - EASE_OUT - (start + EASE_IN) >= MIN_SHOW:
            out.append(Gap(start, end, letter))
    return tuple(out)


def share(t: float, gap: Gap) -> float:
    """How far the bars are in at t: 0 outside the gap, 1 between the eases."""
    if not gap.start <= t < gap.end:
        return 0.0
    return smooth((t - gap.start) / EASE_IN) * (1 - smooth((t - (gap.end - EASE_OUT)) / EASE_OUT))


def band_columns(rate: int = RATE) -> list[np.ndarray]:
    """The FFT bins of each band; a band too narrow for a bin takes the bin nearest its centre."""
    edges = np.geomspace(LOW_HZ, HIGH_HZ, BANDS + 1)
    freq = np.fft.rfftfreq(WINDOW, 1 / rate)
    cols = []
    for lo, hi in pairwise(edges):
        found = np.flatnonzero((freq >= lo) & (freq < hi))
        cols.append(
            found if len(found) else np.array([int(np.argmin(np.abs(freq - math.sqrt(lo * hi))))])
        )
    return cols


def levels(sound: np.ndarray, at: float, gap: Gap, fps: int, rate: int = RATE) -> np.ndarray:
    """Bar levels 0..1, shape (frames, BANDS), for the video frames from one second before the gap to
    its end; `sound` is mono samples whose first one plays at video time `at`. The second before the gap
    lets the follower settle, and the range of each band is taken inside the gap only."""
    first = math.floor((gap.start - 1) * fps)
    times = np.arange(first, math.ceil(gap.end * fps) + 1) / fps
    window, cols = np.hanning(WINDOW), band_columns(rate)
    db = np.empty((len(times), BANDS))
    for n, t in enumerate(times):
        i = round((t - at) * rate) - WINDOW // 2
        piece = np.zeros(WINDOW, np.float32)
        lo, hi = max(0, i), min(len(sound), i + WINDOW)
        if hi > lo:
            piece[lo - i : hi - i] = sound[lo:hi]
        mag = np.abs(np.fft.rfft(piece * window))
        db[n] = [20 * np.log10(mag[c].mean() + 1e-7) for c in cols]
    inside = db[times >= gap.start]
    lo, hi = (
        np.percentile(inside, LEVEL_RANGE[0], axis=0),
        np.percentile(inside, LEVEL_RANGE[1], axis=0),
    )
    raw = np.clip((db - lo) / (hi - lo + 1e-6), 0, 1)
    up, down = 1 - math.exp(-1 / fps / RISE), 1 - math.exp(-1 / fps / FALL)
    out = np.empty_like(raw)
    out[0] = raw[0]
    for n in range(1, len(raw)):
        out[n] = out[n - 1] + (raw[n] - out[n - 1]) * np.where(raw[n] > out[n - 1], up, down)
    return out


def heights(level: np.ndarray) -> np.ndarray:
    """Bar heights 0..1 across the row from the band levels: low bands in the middle, high at the ends,
    times the taper."""
    x = np.linspace(0, 1, NBAR)
    h = np.interp(np.abs(x - 0.5) * 2 * (BANDS - 1), np.arange(BANDS), level)
    return (FLOOR + (1 - FLOOR) * h) * (
        TAPER + (1 - TAPER) * np.sin(np.pi * (0.04 + 0.92 * x)) ** 1.3
    )


class Bars:
    """The bars of one song: the gaps and, read once per gap, its levels."""

    def __init__(self, gaps_: tuple[Gap, ...], audio: str, lead: float, fps: int):
        self.gaps, self.audio, self.lead, self.fps = gaps_, audio, lead, fps
        self._levels: dict[int, tuple[int, np.ndarray]] = {}

    def gap_at(self, t: float) -> int | None:
        for k, gap in enumerate(self.gaps):
            if gap.start <= t < gap.end:
                return k
        return None

    def level(self, k: int, t: float) -> np.ndarray:
        if k not in self._levels:
            from . import media

            gap = self.gaps[k]
            begin = max(0.0, gap.start - 1 - self.lead - WINDOW / RATE)
            sound = media.samples(
                self.audio, RATE, 1, begin, gap.end - gap.start + 1 + 2 * WINDOW / RATE
            )[:, 0]
            self._levels[k] = (
                math.floor((gap.start - 1) * self.fps),
                levels(sound, begin + self.lead, gap, self.fps),
            )
        first, lev = self._levels[k]
        return lev[min(len(lev) - 1, max(0, round(t * self.fps) - first))]

    def state(self, t: float) -> tuple[float, ...] | None:
        """Bar heights in rows at t, or None when there are no bars; equal states draw equal bars."""
        k = self.gap_at(t)
        if k is None:
            return None
        s = share(t, self.gaps[k])
        if s <= 0:
            return None
        return (round(s, 3), *(round(float(h), 3) for h in heights(self.level(k, t)) * s))


def draw(
    size: tuple[int, int],
    state: tuple[float, ...],
    row: float,
    scale: float,
    rgb: tuple[int, int, int],
    ss: int = 2,
) -> Image.Image:
    """The bars over the panel's middle row, as a layer the panel's size."""
    s, *hs = state
    pw, ph = size[0] * ss, size[1] * ss
    big = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    pad = (14 * scale + 26 * scale) * ss  # inside the band's rounded ends
    step = (pw - 2 * pad) / len(hs)
    width, half, mid = step * BAR_WIDTH, row * HEIGHT * ss, ph / 2
    fill = (*rgb, round(ALPHA * s))
    for i, h in enumerate(hs):
        cx, hh = pad + (i + 0.5) * step, max(width / 2, half * h)
        d.rounded_rectangle(
            (cx - width / 2, mid - hh, cx + width / 2, mid + hh), radius=width / 2, fill=fill
        )
    return big.reduce(ss)
