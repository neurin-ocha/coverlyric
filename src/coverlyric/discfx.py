"""The upright disc look's light and motion with the music, each off at 0 and up to 1:
disc_glow, the cover's warm and cool colours glowing behind the CD, brighter as the part gets louder;
disc_rainbow, a CD's rainbow sheen over its print, brighter as it gets louder; disc_shake, the CD
tipping and bouncing on the beat.

All three follow the video's own sound, frame by frame (tall.Painter.heard: the part, and for a loop
the song before it mixed in at the end as the render mixes it): its loudness per video frame, and its
onsets in a low band (the kick) and a full band (the snap), 100 a second. For a loop both are
measured as if the video played twice and the second time kept, so its first moments have its end
before them; the motion also eases back to its first pose over its last EASE seconds, so the loop
meets."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

from . import render

RATE = 48000
ONSETS = 100  # a second
LEVELS, WINDOW = 20, 2048 / 22050  # loudness values a second, and the seconds each one hears
EASE = 0.4  # seconds
SPREAD = 40  # px the warm glow sits right of the disc and the cool one left
STEP = 0.005  # seconds a step of the motion's springs
WARM_UP = 2.0  # seconds of the part's end the springs run first


def wanted(style) -> bool:
    return max(style.disc_glow, style.disc_rainbow, style.disc_shake) > 0


def amount(value: float) -> float:
    return min(1.0, max(0.0, value))


def loudness(sound: np.ndarray, rate: int, loop: bool) -> np.ndarray:
    """LEVELS a second, 0 to 1: RMS over WINDOW seconds centred on each moment, in dB from its 10th
    percentile to its 95th, smoothed over 9 values."""
    hop, size = rate // LEVELS, round(WINDOW * rate)
    count = 1 + len(sound) // hop
    padded = np.pad(sound, size // 2, mode="wrap" if loop else "constant")
    if len(padded) < size + (count - 1) * hop:
        padded = np.pad(padded, (0, size + (count - 1) * hop - len(padded)))
    windows = np.lib.stride_tricks.sliding_window_view(padded, size)[::hop][:count]
    db = 20 * np.log10(np.sqrt(np.mean(windows**2, axis=1)) + 1e-6)
    lo, hi = np.percentile(db, 10), np.percentile(db, 95)
    level = np.clip((db - lo) / (hi - lo + 1e-6), 0, 1)
    smooth = np.hanning(9)
    smooth /= smooth.sum()
    if loop:
        return np.convolve(np.pad(level, 4, mode="wrap"), smooth, mode="valid").astype(np.float32)
    return np.convolve(level, smooth, mode="same").astype(np.float32)


def flux(sound: np.ndarray, rate: int) -> tuple[np.ndarray, np.ndarray]:
    """Spectral flux, ONSETS a second, from 30 to 180 Hz (low) and from 180 to 6000 Hz (full),
    unscaled."""
    size, hop = 1024, rate // ONSETS
    if len(sound) < size:
        sound = np.pad(sound, (0, size - len(sound)))
    windows = np.lib.stride_tricks.sliding_window_view(sound, size)[::hop] * np.hanning(size)
    mag = np.abs(np.fft.rfft(windows, axis=1))
    freq = np.fft.rfftfreq(size, 1 / rate)

    def band(f0: float, f1: float) -> np.ndarray:
        m = np.log1p(30 * mag[:, (freq >= f0) & (freq < f1)])
        return np.concatenate([[0.0], np.maximum(m[1:] - m[:-1], 0).sum(axis=1)])

    return band(30, 180), band(180, 6000)


def scale(song: np.ndarray, rate: int) -> tuple[float, float]:
    """What the onsets are divided by: the 99th percentile of each band over the whole song, so a
    part moves the disc as strongly as it stands out in its song."""
    low, full = flux(song, rate)
    return float(np.percentile(low[1:], 99)) + 1e-9, float(np.percentile(full[1:], 99)) + 1e-9


def own_scale(sound: np.ndarray, rate: int) -> tuple[float, float]:
    """What the onsets are divided by when they are measured against the part itself: the 99th
    percentile of each band over the part heard twice."""
    low, full = flux(np.concatenate([sound, sound]), rate)
    return float(np.percentile(low, 99)) + 1e-9, float(np.percentile(full, 99)) + 1e-9


def onsets(
    sound: np.ndarray, rate: int, loop: bool, by: tuple[float, float]
) -> tuple[np.ndarray, np.ndarray]:
    """The flux of `sound` divided by `by` (scale), one value per hundredth of it: the last windows
    reach past its end into silence, or for a loop into its start."""
    size = 1024
    count = max(1, round(len(sound) / rate * ONSETS))
    if loop:
        played = np.concatenate([sound, sound, np.resize(sound, size)])
    else:
        played = np.pad(sound, (0, size))
    low, full = flux(played, rate)
    start = count if loop else 0
    return low[start : start + count] / by[0], full[start : start + count] / by[1]


class Motion:
    """Tilt across, tilt up and a bounce on springs: a kick lifts the disc and tips it up, a snap
    tips it to one side and the next strong one to the other. In degrees of tilt and px of bounce,
    one pose per video frame."""

    def __init__(self, low: np.ndarray, full: np.ndarray, length: float, fps: int, radius: int):
        self.low, self.full = low, full
        self.k = radius / 250  # the size the springs were tuned at
        s = {"tx": 0.0, "vx": 0.0, "ty": 0.0, "vy": 0.0, "y": 0.0, "vy2": 0.0, "side": 1.0}
        t = max(0.0, length - WARM_UP)
        while t < length:
            self.step(s, t)
            t += STEP
        poses, t = [], 0.0
        for i in range(round(length * fps) + 1):
            while t < i / fps:
                self.step(s, t)
                t += STEP
            poses.append((s["tx"], s["ty"], s["y"]))
        self.poses = poses

    def step(self, s: dict, t: float) -> None:
        i = int(t * ONSETS) % len(self.low)
        kick, snap = max(0.0, self.low[i] - 0.32), max(0.0, self.full[i] - 0.45)
        if snap > 0.25 and abs(s["vx"]) < 20:
            s["side"] = -s["side"]
        s["vx"] += (-150 * s["tx"] - 20 * s["vx"] + 1500 * snap * s["side"]) * STEP
        s["tx"] += s["vx"] * STEP
        s["vy"] += (-110 * s["ty"] - 18 * s["vy"] + 900 * kick) * STEP
        s["ty"] += s["vy"] * STEP
        s["vy2"] += (-260 * s["y"] - 26 * s["vy2"] - 3600 * kick) * STEP
        s["y"] += s["vy2"] * STEP

    def at(self, frame: int) -> tuple[float, float, float]:
        tx, ty, y = self.poses[min(len(self.poses) - 1, max(0, frame))]
        return max(-32.0, min(32.0, tx)), max(-32.0, min(32.0, ty)), y * self.k


def rainbow(size: int) -> Image.Image:
    """A CD's rainbow: hue round the disc and a little outwards, in two broad bands across it, off
    the hub and the rim."""
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    c = (size - 1) / 2
    ang = np.arctan2(yy - c, xx - c)
    rad = np.hypot(xx - c, yy - c) / c
    hue = (ang / math.pi + rad * 0.35) % 1.0
    k = (hue[..., None] * 6 + np.array([5, 3, 1], np.float32)) % 6
    rgb = 1 - np.clip(np.minimum(k, 4 - k), 0, 1)
    band = np.clip(np.cos(ang * 2) * 0.5 + 0.5, 0, 1) ** 3
    alpha = band * np.clip((rad - 0.24) / 0.2, 0, 1) * np.clip((1.0 - rad) / 0.05, 0, 1)
    return Image.fromarray(np.dstack([rgb * 255, alpha * 255]).astype(np.uint8), "RGBA")


def glows(cover: Image.Image, radius: int) -> list[Image.Image]:
    """The cover's warmest and coolest strong colours, each a soft disc twice the CD's size on a
    square six radii wide."""
    small = np.asarray(cover.convert("RGB").resize((48, 48), Image.BICUBIC), np.float32)
    small = small.reshape(-1, 3)
    sat = small.max(axis=1) - small.min(axis=1)
    pick = small[np.argsort(sat)[-200:]]
    warm = pick[np.argsort(pick[:, 0] - pick[:, 2])[-40:]].mean(axis=0)
    cool = pick[np.argsort(pick[:, 2] - pick[:, 0])[-40:]].mean(axis=0)
    out = []
    for colour in (warm, cool):
        g = Image.new("RGBA", (6 * radius, 6 * radius), (0, 0, 0, 0))
        fill = (*(int(min(255, v * 1.25)) for v in colour), 255)
        ImageDraw.Draw(g).ellipse((radius, radius, 5 * radius, 5 * radius), fill=fill)
        out.append(g.filter(ImageFilter.GaussianBlur(radius * 0.45)))
    return out


WARM_WHITE = np.array((255, 236, 200), np.float32)


def spread(
    glow: Image.Image, at: tuple[float, float], radius: int, frame: tuple[int, int], style
) -> Image.Image:
    """A glow over the whole frame round the disc centred at `at`: its colour is the middle of the
    soft glow (`glows`) brightened to full and lifted towards warm white, or style.glow_colour; it
    fades exponentially past the disc's rim over glow_reach * 0.35 radii."""
    if style.glow_colour:
        colour = np.array(render.hex_rgb(style.glow_colour), np.float32)
    else:
        middle = np.array(glow.getpixel((3 * radius, 3 * radius))[:3], np.float32)
        lift = amount(style.glow_lift)
        colour = middle / max(1.0, middle.max()) * 255 * (1 - lift) + WARM_WHITE * lift
    w, h = frame
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    past = np.maximum(np.hypot(xx - at[0], yy - at[1]) - radius, 0)
    fall = np.exp(-past / (0.35 * radius * style.glow_reach))
    planes = [np.broadcast_to(np.float32(v), fall.shape) for v in colour] + [fall * 255]
    return Image.fromarray(np.dstack(planes).round().astype(np.uint8), "RGBA")


@dataclass
class Glow:
    image: Image.Image
    alpha: Image.Image
    at: tuple[int, int]
    share: float
    # "" stays at `at`; with `moving`, "frame" is a picture twice the frame's size round the disc's
    # centre, cropped where the disc is, and "disc" sits at `at` from the disc's centre.
    follows: str = ""


class Effects:
    """What the three settings add to a frame of the disc look, made once per video."""

    def __init__(
        self,
        style,
        sound: np.ndarray,
        cover: Image.Image,
        disc: tuple[int, int, int],
        frame: tuple[int, int],
        length: float,
        fps: int,
        by: tuple[float, float] = (1.0, 1.0),
        moving: bool = False,
    ):
        """`sound` is the video's own, from its first frame to its last (tall.Painter.heard); `by`
        scales its onsets (scale, over the whole song). With `moving` the glow follows the disc's
        centre given to `behind` (the 16:9 CD slides out of its case)."""
        cx, cy, radius = disc
        self.glow = amount(style.disc_glow)
        self.rainbow = amount(style.disc_rainbow)
        self.shake = amount(style.disc_shake)
        self.fps = fps
        self.loop = style.loop
        self.loud = loudness(sound, RATE, style.loop)
        self.ease = style.disc_ease
        self.glows: list[Glow] = []
        if self.glow:
            w, h = frame
            for k, g in enumerate(glows(cover, radius)):
                off = SPREAD if k == 0 else -SPREAD
                share = 1.0 if k == 0 else 0.7
                if moving and style.glow_reach > 0:
                    big = spread(g, (w + off, h - off * 0.4), radius, (2 * w, 2 * h), style)
                    self.glows.append(Glow(big, big.getchannel("A"), (0, 0), share, "frame"))
                    continue
                if moving:
                    at = (round(-3 * radius + off), round(-3 * radius - off * 0.4))
                    self.glows.append(Glow(g, g.getchannel("A"), at, share, "disc"))
                    continue
                if style.glow_reach > 0:
                    whole = spread(g, (cx + off, cy - off * 0.4), radius, frame, style)
                    self.glows.append(Glow(whole, whole.getchannel("A"), (0, 0), share))
                    continue
                x, y = round(cx - 3 * radius + off), round(cy - 3 * radius - off * 0.4)
                box = (max(0, -x), max(0, -y), min(g.width, w - x), min(g.height, h - y))
                if box[2] > box[0] and box[3] > box[1]:
                    part_g = g.crop(box)
                    at = (x + box[0], y + box[1])
                    self.glows.append(Glow(part_g, part_g.getchannel("A"), at, share))
        self.sheen = rainbow(2 * radius) if self.rainbow else None
        self.motion = None
        if self.shake:
            low, full = onsets(sound, RATE, style.loop, by)
            self.motion = Motion(low, full, length, self.fps, radius)
        self.frames = round(length * self.fps)

    def level(self, frame: int) -> float:
        return float(self.loud[int(frame / self.fps * LEVELS) % len(self.loud)])

    def behind(self, img: Image.Image, frame: int, centre: tuple[int, int] | None = None) -> None:
        """The glow, over the backdrop and under the disc's shadow; round `centre` for a moving glow."""
        loud = self.level(frame)
        for g in self.glows:
            a = self.glow * (0.06 + 0.60 * loud) * g.share
            if g.follows == "frame" and centre is not None:
                w, h = img.size
                box = (w - centre[0], h - centre[1], 2 * w - centre[0], 2 * h - centre[1])
                lit = g.image.crop(box)
                lit.putalpha(g.alpha.crop(box).point(lambda v, a=a: round(v * a)))
                img.alpha_composite(lit)
                continue
            lit = g.image.copy()
            lit.putalpha(g.alpha.point(lambda v, a=a: round(v * a)))
            if g.follows == "disc" and centre is not None:
                render.place(img, lit, centre[0] + g.at[0], centre[1] + g.at[1])
            else:
                img.alpha_composite(lit, g.at)

    def on(self, cd: Image.Image, x: int, y: int, frame: int) -> tuple[Image.Image, int, int]:
        """The disc with its rainbow, tipped and moved by the motion; and where it goes."""
        if self.sheen is not None:
            a = self.rainbow * (0.35 + 0.65 * self.level(frame))
            seconds = frame / self.fps
            sheen = self.sheen.rotate(28 + 6 * math.sin(seconds * 0.9), resample=Image.BICUBIC)
            shown = sheen.getchannel("A").point(lambda v: round(min(255, v * a)))
            sheen.putalpha(ImageChops.multiply(shown, cd.getchannel("A")))
            cd = cd.copy()
            cd.alpha_composite(sheen)
        if self.motion is None:
            return cd, x, y
        tx, ty, bounce = self.motion.at(frame)
        if self.loop and self.ease and frame > self.frames - EASE * self.fps:
            u = (frame - (self.frames - EASE * self.fps)) / (EASE * self.fps)
            tx0, ty0, bounce0 = self.motion.at(0)
            tx, ty, bounce = (
                tx + (tx0 - tx) * u,
                ty + (ty0 - ty) * u,
                bounce + (bounce0 - bounce) * u,
            )
        tx, ty, bounce = tx * self.shake, ty * self.shake, bounce * self.shake
        w = max(2, round(cd.width * math.cos(math.radians(tx))))
        h = max(2, round(cd.height * math.cos(math.radians(ty))))
        dx = tx * 0.9 * self.motion.k + (cd.width - w) / 2
        dy = bounce - ty * 0.6 * self.motion.k + (cd.height - h) / 2
        return cd.resize((w, h), Image.LANCZOS), round(x + dx), round(y + dy)
