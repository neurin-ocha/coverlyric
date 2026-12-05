"""Looks that move with the music in the lyric panel while nobody sings (Style.interlude): "bars",
"ridges" or "brush".

A gap is an empty entry of the lyrics followed by another entry. The look comes in once the panel has
settled on the empty entry and is gone by the earlier of GAP_CLEAR seconds before the next line's first
letter and the moment the panel starts moving to it. A gap that leaves less than MIN_SHOW seconds of
the full look gets none. The empty entry at the end of the song is a gap only when it is given an end
(Style.outro_title, when the title card comes back).

All looks are driven by BANDS log-spaced bands between LOW_HZ and HIGH_HZ of a WINDOW-sample Hann
window at each video frame, each band in dB against its own LEVEL_RANGE percentiles inside the gap,
followed with a quick rise (RISE) and a slow fall (FALL).

bars: NBAR rounded bars in the band colour across the band's place, mirrored up and down about its
middle and left and right: the middle bars follow the low notes, the end bars the high ones, under an
envelope that tapers the row at both ends.

brush: the same row of heights as tapered brush strokes with dry-brush ends and an ink-wash bleed that
grows with the level.

ridges: three ink-wash ridge layers below the middle of the band's place, back to front. The height at
each point across a layer follows the band level there, as the bars do (low bands at the layer's
centre, high bands at its sides), over a fixed uneven terrain, smoothed along the row and averaged over
the last moments; the back layer sits off centre and moves slowest and smoothest.

brush and ridges are drawn in the band colour or, with ink "black", in sumi ink with a faint light
halo that keeps them apart from a dark panel.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import cache
from itertools import pairwise

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

LOOKS = ("bars", "ridges", "brush")
INKS = ("band", "black")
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
# Back to front: where the low bands stand (share of the row), seconds of level averaged, smoothing
# (share of the width), height, how dense the wash is, and how far the band colour greys.
RIDGES = (
    (0.62, 0.60, 0.022, 1.05, 0.50, 0.55),
    (0.38, 0.35, 0.016, 0.90, 0.72, 0.30),
    (0.50, 0.18, 0.011, 0.85, 0.94, 0.00),
)
RIDGE_INK = ((170, 170, 172), (98, 97, 98), (26, 25, 25))  # back to front, ink "black"
MIST = (215, 212, 205)
WARM = (255, 236, 200)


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
    end: float | None = None,
) -> tuple[Gap, ...]:
    """The gaps of these lines, given the panel's move (start, length) onto each line and, by line
    index, the first letter's time where it is known (otherwise the line's start). With `end`, an
    empty last entry is a gap that ends then."""
    first_letters = first_letters or {}
    found = []
    for k in range(len(lines) - 1):
        if lines[k][1]:
            continue
        nxt = k + 1
        letter = first_letters.get(nxt, lines[nxt][0])
        found.append(
            Gap(max(lines[k][0], sum(moves[k])), min(letter - GAP_CLEAR, moves[nxt][0]), letter)
        )
    if end is not None and lines and not lines[-1][1]:
        found.append(Gap(max(lines[-1][0], sum(moves[-1])), end, end))
    return tuple(gap for gap in found if gap.end - EASE_OUT - (gap.start + EASE_IN) >= MIN_SHOW)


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
    """The interlude look of one song: the gaps and, read once per gap, its levels."""

    def __init__(
        self, gaps_: tuple[Gap, ...], audio: str, lead: float, fps: int, look: str = "bars"
    ):
        self.gaps, self.audio, self.lead, self.fps, self.look = gaps_, audio, lead, fps, look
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

    def recent(self, k: int, t: float, memory: float) -> np.ndarray:
        """The band levels averaged over the last `memory` seconds, the latest weighing most."""
        back = np.linspace(0, memory, 8)
        weight = np.exp(-3 * back / memory)
        start = self.gaps[k].start - 1
        found = sum(w * self.level(k, max(start, t - b)) for w, b in zip(weight, back, strict=True))
        return found / weight.sum()

    def state(self, t: float) -> tuple[float, ...] | None:
        """What the look draws at t (its share, then bar heights in rows or, for ridges, each layer's
        band levels), or None when it shows nothing; equal states draw equal pictures."""
        k = self.gap_at(t)
        if k is None:
            return None
        s = share(t, self.gaps[k])
        if s <= 0:
            return None
        if self.look == "ridges":
            found = np.concatenate([self.recent(k, t, layer[1]) for layer in RIDGES])
        else:
            found = heights(self.level(k, t)) * s
        return (round(s, 3), *(round(float(v), 3) for v in found))


def draw(
    size: tuple[int, int],
    state: tuple[float, ...],
    row: float,
    scale: float,
    rgb: tuple[int, int, int],
    ss: int = 2,
    look: str = "bars",
    ink: str = "band",
) -> Image.Image:
    """The look over the panel's middle row, as a layer the panel's size."""
    if look == "ridges":
        return ridges(size, state, row, scale, rgb, ss, ink)
    if look == "brush":
        return brush(size, state, row, scale, rgb, ss, ink)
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


def mix(rgb, other, amount: float) -> tuple[float, ...]:
    return tuple(c + (o - c) * amount for c, o in zip(rgb, other, strict=True))


def blurred(a: np.ndarray, radius: float) -> np.ndarray:
    grey = Image.fromarray(np.clip(a * 255, 0, 255).astype(np.uint8), "L")
    return np.asarray(grey.filter(ImageFilter.GaussianBlur(radius)), np.float32) / 255


def paint(layers, width: int, height: int, ss: int) -> Image.Image:
    """Layers of (alpha 0..1, colour of one RGB or one per pixel) laid over each other, back first,
    as a picture 1/ss the size."""
    rgb = np.zeros((height, width, 3), np.float32)
    a = np.zeros((height, width), np.float32)
    for alpha, colour in layers:
        col = np.broadcast_to(np.asarray(colour, np.float32), (height, width, 3))
        rgb = rgb * (1 - alpha[..., None]) + col * alpha[..., None]
        a = a + alpha * (1 - a)
    rgb = np.where(a[..., None] > 1e-4, rgb / np.maximum(a[..., None], 1e-4), 0)
    out = np.dstack([np.clip(rgb, 0, 255), np.clip(a * 255, 0, 255)]).astype(np.uint8)
    return Image.fromarray(out, "RGBA").reduce(ss)


def placed(part: Image.Image, size: tuple[int, int], top: int) -> Image.Image:
    out = Image.new("RGBA", size, (0, 0, 0, 0))
    out.paste(part, (0, top))
    return out


def spectrum(u: np.ndarray, level: np.ndarray, j: int) -> np.ndarray:
    """Layer j's height across the row, 0 to about 1, from its band levels."""
    centre, _, smoothing, *_ = RIDGES[j]
    at = np.clip(np.abs(u - centre) / max(centre, 1 - centre), 0, 1) * (len(level) - 1)
    h = np.interp(at, np.arange(len(level)), level)
    terrain = (
        0.70
        + 0.22 * np.sin(2 * np.pi * (u * (1.3 + 0.4 * j) + 0.21 * j))
        + 0.16 * np.sin(2 * np.pi * (u * (6.3 - j) + 0.5 * j))
    )
    h = h**1.4 * terrain
    sigma = smoothing * len(u)
    kern = np.exp(-0.5 * (np.arange(-3 * sigma, 3 * sigma + 1) / sigma) ** 2)
    h = np.convolve(np.pad(h, len(kern) // 2, mode="edge"), kern / kern.sum(), mode="valid")
    # A float32 sine of pi can come out just below zero, and a negative base to a fractional power
    # is NaN.
    ends = np.maximum(np.sin(np.pi * np.clip(0.04 + 0.92 * u, 0, 1)), 0) ** 1.3
    taper = TAPER + (1 - TAPER) * ends
    return np.clip((FLOOR + (1 - FLOOR) * 1.3 * h[: len(u)]) * taper, 0, 1.15)


def ridges(size, state, row, scale, rgb, ss, ink) -> Image.Image:
    s, *values = state
    level = np.reshape(values, (len(RIDGES), BANDS))
    pw, ph = size[0] * ss, size[1] * ss
    pad, half = (14 * scale + 26 * scale) * ss, row * HEIGHT * ss
    base = ph / 2 + 1.05 * half
    u = (np.arange(pw, dtype=np.float32) - pad) / (pw - 2 * pad)
    edge = np.clip(np.minimum(u, 1 - u) / 0.12, 0, 1) ** 1.5
    # Only the rows the ridges, their mist and their glow can reach are drawn, on whole pixels of the
    # reduced picture.
    top = max(0, int((base - 3.3 * half - 12 * ss) // ss * ss))
    bottom = min(ph, int(-(-(base + 1.4 * half + 12 * ss) // ss) * ss))
    rows = np.arange(top, bottom, dtype=np.float32)[:, None]
    black = ink == "black"
    layers = []
    for j, (*_, height, density, haze) in enumerate(RIDGES):
        ridge = base - 2.7 * half * height * s * spectrum(u, level[j], j) * edge
        depth = (base - ridge) + 0.25 * half
        fall = np.clip(1 - (rows - ridge[None, :]) / depth[None, :], 0, 1) ** 1.6
        fill = fall * (rows >= ridge[None, :]) * density * edge[None, :] * s
        if black:
            colour = RIDGE_INK[j]
            fill = fill * (1.0, 1.05, 1.3)[j]
        else:
            colour = mix(mix(rgb, (40, 32, 26), 0.45 - 0.15 * j), (150, 150, 150), haze)
        layers.append((np.clip(fill, 0, 1), colour))
        if j < len(RIDGES) - 1:
            middle = base - 0.15 * half * (2 - j)
            mist = np.exp(-(((rows - middle) / (0.35 * half)) ** 2)) * edge[None, :] * 0.16 * s
            layers.append((np.broadcast_to(mist, (bottom - top, pw)).copy(), MIST))
            continue
        rim = np.clip(1 - np.abs(rows - ridge[None, :]) / (1.4 * scale * ss), 0, 1) * edge[None, :]
        if black:
            layers.append((blurred(rim, 5 * ss) * 0.45 * s, MIST))
            layers.append((rim * s * ALPHA / 255, (14, 13, 13)))
        else:
            layers.append((blurred(rim, 5 * ss) * 0.7 * s, rgb))
            layers.append((rim * s * ALPHA / 255, mix(rgb, WARM, 0.3)))
    return placed(paint(layers, pw, bottom - top, ss), size, top // ss)


@cache
def stroke(seed: int) -> np.ndarray:
    """A vertical brush stroke as alpha, 64 x 512: pressed head, tapering tail, dry-brush streaks."""
    rng = np.random.default_rng(seed)
    y = np.linspace(0, 1, 512)[:, None]
    x = np.linspace(-1, 1, 64)[None, :]
    lean = 0.10 * rng.uniform(-1, 1) * y**2
    head = np.sqrt(np.clip(1 - ((y - 0.16) / 0.16) ** 2, 0, 1))
    tail = 1 - 0.8 * np.clip((y - 0.16) / 0.84, 0, 1) ** 1.7
    half = np.where(y < 0.16, head, tail) * (1 - np.clip((y - 0.9) / 0.1, 0, 1) ** 0.7)
    body = np.clip((half - np.abs(x - lean)) / 0.08, 0, 1)
    streak = np.convolve(rng.uniform(0, 1, 64), np.ones(3) / 3, mode="same")[None, :]
    dry = np.clip((y - 0.55) / 0.45, 0, 1) ** 1.1
    return body * (1 - dry * np.clip((streak - 0.2) * 2.2, 0, 1))


def brush(size, state, row, scale, rgb, ss, ink) -> Image.Image:
    s, *hs = state
    pw, ph = size[0] * ss, size[1] * ss
    pad, half = (14 * scale + 26 * scale) * ss, row * HEIGHT * ss
    step = (pw - 2 * pad) / len(hs)
    # The strokes, their bleed and their glow stay within this many rows of the middle.
    reach = 1.1 * half + 30 * ss
    top = max(0, int((ph / 2 - reach) // ss * ss))
    bottom = min(ph, int(-(-(ph / 2 + reach) // ss) * ss))
    mid = ph / 2 - top
    strokes = np.zeros((bottom - top, pw), np.float32)
    wash = np.zeros_like(strokes)
    for i, h in enumerate(hs):
        cx, hh = pad + (i + 0.5) * step, max(step * 0.32, half * 1.08 * h)
        w = step * (0.62 + 0.16 * h)
        shape = Image.fromarray((stroke(i % 5) * 255).astype(np.uint8), "L")
        size_ = (max(2, round(w)), max(2, round(2 * hh)))
        mask = np.asarray(shape.resize(size_, Image.LANCZOS), np.float32) / 255
        x0, y0 = round(cx - mask.shape[1] / 2), round(mid - mask.shape[0] / 2)
        box = np.s_[y0 : y0 + mask.shape[0], x0 : x0 + mask.shape[1]]
        strokes[box] = np.maximum(strokes[box], mask)
        wash[box] = np.maximum(wash[box], mask * (0.15 + 0.85 * h))
    bleed = blurred(wash, 3.5 * ss) * 0.75
    across = (np.arange(top, bottom, dtype=np.float32) / (ph - 1) * 2 - 1)[:, None]
    lit = np.clip(1 - np.abs(across) * 1.2, 0, 1)[..., None]
    core = strokes * ALPHA / 255 * s
    if ink == "black":
        halo = blurred(strokes, 6 * ss) * 0.30
        sumi = np.asarray((24, 22, 22), np.float32) + np.asarray((22, 20, 20), np.float32) * lit
        layers = [(halo * s, MIST), (bleed * 0.65 * s, (88, 88, 90)), (core, sumi)]
    else:
        glow = blurred(strokes, 9 * ss) * 0.45
        base, warm = np.asarray(rgb, np.float32), np.asarray(mix(rgb, WARM, 0.28), np.float32)
        layers = [
            (glow * s, mix(rgb, (0, 0, 0), 0.1)),
            (bleed * 0.55 * s, mix(rgb, (60, 40, 25), 0.35)),
            (core, base + (warm - base) * lit),
        ]
    return placed(paint(layers, pw, bottom - top, ss), size, top // ss)
