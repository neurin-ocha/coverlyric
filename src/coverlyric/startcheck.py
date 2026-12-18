"""Line starts checked against the singing itself. `coverlyric align` places a line's letters near the
start the line already has, so a start that is wrong by a second takes its letters with it and still
looks aligned. This check gives the aligner no start at all: every letter of every line goes in as one
sequence over the whole vocal track (or one stretch of it), and the forced alignment decides where each
line falls. A line whose start is far from that place, where the model is sure of it, is flagged.

The model hears syllables, not held vowels: a scream or a long "아아아" aligns with a low score and is
reported but never flagged. Needs the "align" extra, like `coverlyric align`."""

from __future__ import annotations

from dataclasses import dataclass
from statistics import median

import numpy as np

from . import align, media

OFF = 0.25  # seconds between the project's start and the aligned one that make a line wrong
SURE = 0.6  # line score (median of its letters') above which the aligned start is trusted
HEARD = 0.1  # a letter starts at its first sound scored at least this; a weaker one before it is a stray
CHUNK = 30.0  # seconds of voice the model hears at a time
PAD = 5.0  # seconds of context on each side of a chunk, dropped from its output

Sound = tuple[float, float, float]  # one aligned sound of a letter: start, end (seconds), score


@dataclass(frozen=True)
class Row:
    n: int  # line number, from 1
    text: str
    start: float  # the project's: its first letter's time, else the line's start
    aligned: float  # the first letter's start in the whole-song alignment
    end: float  # the last letter's end there
    score: float  # median of the letters' scores, 0..1

    @property
    def off(self) -> float:
        return self.start - self.aligned

    @property
    def flagged(self) -> bool:
        return abs(self.off) > OFF and self.score > SURE


def picked(
    lines: list[tuple[float | None, str]], letters: list[dict], start: float, end: float
) -> list[tuple[int, float, str]]:
    """The sung lines from `start` to `end`, each with the time the project gives it: its first
    letter's when it has letter times, else its line start."""
    first = {int(e["n"]): e["times"][0] for e in letters if e.get("times")}
    return [(i, first.get(i + 1, t), text) for i, t, text in align.chosen(lines, start, end)]


def letter(sounds: list[Sound]) -> Sound:
    """A letter's start, end and score from its sounds. Over a long instrumental gap the aligner may
    put a letter's first consonant seconds early with almost no score; the letter starts at its first
    sound the model actually hears."""
    heard = next((s for s in sounds if s[2] >= HEARD), sounds[0])
    return heard[0], sounds[-1][1], float(np.mean([s[2] for s in sounds]))


def rows(
    lines: list[tuple[int, float, str]], marks: dict[int, list[int | None]], letters: list[Sound]
) -> list[Row]:
    """A row per line from its letters' aligned sounds (`letters`, indexed as `marks` says)."""
    out = []
    for i, start, text in lines:
        refs = [ref for ref in marks.get(i, []) if ref is not None]
        if not refs:
            continue
        out.append(
            Row(
                n=i + 1,
                text=text,
                start=round(start, 3),
                aligned=round(letters[refs[0]][0], 3),
                end=round(letters[refs[-1]][1], 3),
                score=round(median(letters[r][2] for r in refs), 3),
            )
        )
    return out


def emission(voice: np.ndarray, rate: int):
    """The model's frame-by-frame letter probabilities for the whole voice, heard CHUNK seconds at a
    time with PAD seconds of context, and the seconds per frame."""
    import torch
    import torchaudio

    bundle = torchaudio.pipelines.MMS_FA
    sound = torchaudio.functional.resample(torch.from_numpy(voice)[None], rate, bundle.sample_rate)
    model = bundle.get_model(with_star=False)
    size, pad = round(CHUNK * bundle.sample_rate), round(PAD * bundle.sample_rate)
    total = sound.size(1)
    parts = []
    with torch.inference_mode():
        for a in range(0, total, size):
            lo, hi = max(0, a - pad), min(total, a + size + pad)
            out, _ = model(sound[:, lo:hi])
            per = (hi - lo) / out.size(1)
            parts.append(out[:, round((a - lo) / per) : round((min(a + size, total) - lo) / per)])
    found = torch.cat(parts, dim=1)
    return found, total / found.size(1) / bundle.sample_rate


def sounds(probs, step: float, words: list[str], offset: float) -> list[list[Sound]]:
    """Every word's aligned sounds, in song seconds; `offset` is the song time of the first frame."""
    import torchaudio

    bundle = torchaudio.pipelines.MMS_FA
    spans = bundle.get_aligner()(probs[0], bundle.get_tokenizer()(words))
    return [
        [(offset + s.start * step, offset + s.end * step, s.score) for s in span] for span in spans
    ]


def check(
    path: str,
    lines: list[tuple[float | None, str]],
    letters: list[dict],
    start: float,
    end: float,
    stem: str | None = None,
    note=print,
) -> list[Row]:
    """The rows of the lines that start from `start` to `end` in the song at `path`. `stem` is a
    vocal track of the whole song, if there is one; else the vocals are separated here."""
    import uroman

    chosen = picked(lines, letters, start, end)
    if not chosen:
        raise ValueError("no timed line starts in that part")
    words, marks = align.tokens(chosen, uroman.Uroman().romanize_string)
    if not words:
        return []
    if align.downloads():
        note("the first check downloads its models, about 1.2 GB, once")
    timed = sorted(t for t, _ in lines if t is not None)
    begin = max(0.0, chosen[0][1] - align.AROUND)
    later = [t for t in timed if t > max(t for _, t, _ in chosen)]
    stop = (min(later) if later else end) + align.AROUND
    if stem:
        rate = 16000
        voice = media.samples(stem, rate, 1, begin, stop - begin)[:, 0]
    else:
        note("separating the vocals")
        voice, rate = align.vocals(path, begin, stop - begin)
    note("aligning every line at once")
    probs, step = emission(np.array(voice, dtype=np.float32), rate)
    return rows(chosen, marks, [letter(s) for s in sounds(probs, step, words, begin)])
