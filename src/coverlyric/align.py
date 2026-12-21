"""Letter times by forced alignment, for highlight=letter: the vocals of the part are separated from the
band (demucs), and each letter of the lines is placed on them by torchaudio's MMS_FA model. A Korean
letter is one sung syllable, so each one goes to the aligner as its own romanised word (uroman) and
gets its own start. A punctuation mark, with nothing to sing, takes the time of the letter before it.

Everything here needs the "align" extra (`missing` says what is not installed). The models are
downloaded once, about 1.2 GB, into torch's cache (`downloads`)."""

from __future__ import annotations

import importlib.util
import math
import re
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path

import numpy as np

from . import media

LEAD = 0.04  # seconds before the aligned start: the letter lights as its syllable sounds
EARLY = 0.5  # seconds a letter may come before its line's start
LATE = 0.6  # seconds after its line's start a first letter is taken as wrongly placed
BUNCHED = 0.05  # seconds a letter, at least, that a line's letters spread over
AROUND = 5.0  # seconds of song kept on each side of the part, so the separation hears the context
SEPARATOR = "htdemucs"
RATE = 16000  # MMS_FA's sample rate, at which a given stem is read
MODULES = ("torch", "torchaudio", "demucs", "uroman", "librosa")
MODEL_FILES = ("model.pt", "955717e8-8726e21a.th")  # MMS_FA, htdemucs; in torch's hub checkpoints
INSTALL = "uv run --isolated --python 3.13 --extra align coverlyric"


def missing(names: tuple[str, ...] = MODULES) -> str | None:
    """Why alignment cannot run here, or None."""
    gone = [name for name in names if importlib.util.find_spec(name) is None]
    if not gone:
        return None
    return (
        f"this needs the 'align' extra ({', '.join(gone)} not installed): "
        f"{INSTALL} <command> ... (torch 2.7 runs on Python 3.12 or 3.13)"
    )


def downloads() -> bool:
    """Whether the models still have to be downloaded."""
    import torch

    hub = Path(torch.hub.get_dir()) / "checkpoints"
    return not all((hub / name).exists() for name in MODEL_FILES)


def chosen(
    lines: list[tuple[float | None, str]], start: float, end: float
) -> list[tuple[int, float, str]]:
    """The sung lines that start from `start` to `end`: (index in lines, start, text)."""
    return [
        (i, t, text)
        for i, (t, text) in enumerate(lines)
        if t is not None and text.strip() and start <= t <= end
    ]


def tokens(
    picked: list[tuple[int, float, str]], romanise: Callable[[str], str]
) -> tuple[list[str], dict[int, list[int | None]]]:
    """What the aligner reads, one romanised word per letter, and for each line, per letter but
    spaces, which of those words it is; None for punctuation."""
    words: list[str] = []
    marks: dict[int, list[int | None]] = {}
    for i, _, text in picked:
        for ch in text:
            if ch.isspace():
                continue
            word = re.sub(r"[^a-z']", "", romanise(ch).lower())
            marks.setdefault(i, []).append(len(words) if word else None)
            if word:
                words.append(word)
    return words, marks


def settled(times: list[float], start: float, end: float) -> list[float] | None:
    """Aligned starts kept inside their line, from EARLY before its `start` to the next line's
    `end`. A letter outside goes between its neighbours inside, spread evenly; before the first one
    inside, from the line's start, and after the last, 0.3 s a letter up to `end`. None when no
    letter is inside."""
    inside = [k for k, x in enumerate(times) if start - EARLY <= x <= end]
    if not inside:
        return None
    first, last, count = inside[0], inside[-1], len(times)
    anchors = [(k, times[k]) for k in inside]
    if first > 0:
        anchors.insert(0, (-1, min(start, times[first])))
    if last < count - 1:
        anchors.append((count, min(end, times[last] + 0.3 * (count - last))))
    out = list(times)
    for (a, xa), (b, xb) in pairwise(anchors):
        for k in range(a + 1, b):
            out[k] = xa + (xb - xa) * (k - a) / (b - a)
    return out


def entries(
    picked: list[tuple[int, float, str]],
    marks: dict[int, list[int | None]],
    starts: list[float],
    ends: dict[int, float] | None = None,
) -> list[dict]:
    """The project's `letters` for the picked lines from each aligned word's start (song seconds),
    LEAD earlier and then kept from EARLY before the line's start to the next one's (`ends`),
    punctuation on the letter before it, a line's opening mark on its first letter."""
    out = []
    for i, start, text in picked:
        refs = [ref for ref in marks.get(i, []) if ref is not None]
        kept = settled([starts[ref] - LEAD for ref in refs], start, (ends or {}).get(i, math.inf))
        if kept is None:
            continue
        at = dict(zip(refs, kept, strict=True))
        row: list[float | None] = []
        last = None
        for ref in marks.get(i, []):
            if ref is not None:
                last = round(at[ref], 3)
            row.append(last)
        first = next(x for x in row if x is not None)
        out.append({"n": i + 1, "text": text, "times": [first if x is None else x for x in row]})
    return out


def trouble(times: list[float], start: float, end: float) -> str | None:
    """Why a line's aligned letter times are wrong, or None: its first letter LATE seconds or more
    after the line starts, its last one at or after the next line (`end`), or two or more bunched
    into less than BUNCHED seconds a letter (or half the line, if that is less)."""
    if times[0] - start > LATE:
        return "late"
    if times[-1] >= end:
        return "past"
    if len(times) > 1 and times[-1] - times[0] < min(BUNCHED * len(times), 0.5 * (end - start)):
        return "bunched"
    return None


def refill(text: str, start: float, end: float, heard: list[tuple[float, str]]) -> list[float]:
    """New letter times for a line from start to end, one per letter but spaces: each word from the
    start of a word heard in the line's window when as many were heard as the line has words, else
    the words spread over the heard stretch by their length, or over 0.22 s a letter from the start
    when nothing was heard there. A word's letters follow each other at most 0.18 s apart."""
    given = text.split()
    count = sum(len(w) for w in given)
    near = [(at, word) for at, word in heard if start - 0.4 <= at < end - 0.05]
    if near:
        first = max(start, near[0][0]) if abs(near[0][0] - start) < 0.8 else start
        last = near[-1][0] + 0.3
    else:
        first, last = start, min(end - 0.1, start + 0.22 * count)
    last = min(max(last, first + 0.13 * count), end - 0.05)
    if len(near) == len(given):
        starts = [max(first, at) for at, _ in near]
    else:
        starts, done = [], 0
        for word in given:
            starts.append(first + (last - first) * done / count)
            done += len(word)
    starts.append(last)
    out = []
    for k, word in enumerate(given):
        a, b = starts[k], max(starts[k + 1], starts[k] + 0.05)
        step = min(0.18, (b - a) / len(word))
        out += [round(a + i * step, 3) for i in range(len(word))]
    return out


def repaired(
    found: list[dict],
    lines: list[tuple[float | None, str]],
    heard: list[tuple[float, str]] | None = None,
) -> tuple[list[dict], list[dict]]:
    """`found` with the lines whose times are wrong (trouble) given new ones (refill), each marked
    with why as "repaired"; and those lines."""
    timed = sorted(t for t, _ in lines if t is not None)
    out, fixed = [], []
    for entry in found:
        start = lines[entry["n"] - 1][0]
        end = next((x for x in timed if x > start), start + 4.0)
        why = trouble(entry["times"], start, end)
        if why:
            entry = {
                **entry,
                "times": refill(entry["text"], start, end, heard or []),
                "repaired": why,
            }
            fixed.append(entry)
        out.append(entry)
    return out, fixed


def merged(old: list[dict], new: list[dict]) -> list[dict]:
    """`old` with the lines in `new` replaced, by line number."""
    done = {entry["n"] for entry in new}
    return sorted([e for e in old if e.get("n") not in done] + new, key=lambda e: e["n"])


def vocals(path: str, start: float, length: float) -> tuple[np.ndarray, int]:
    """The singing alone, mono, from `start` for `length` seconds, and its sample rate."""
    import torch
    from demucs.apply import apply_model
    from demucs.pretrained import get_model

    model = get_model(SEPARATOR)
    model.eval()
    wave = torch.from_numpy(media.samples(path, model.samplerate, 2, start, length).T.copy())
    ref = wave.mean(0)
    mean, std = ref.mean(), ref.std() + 1e-8
    with torch.inference_mode():
        parts = apply_model(model, ((wave - mean) / std)[None], device="cpu", progress=False)[0]
    voice = parts[model.sources.index("vocals")] * std + mean
    return voice.mean(0).numpy(), model.samplerate


def word_starts(voice: np.ndarray, rate: int, words: list[str]) -> list[float]:
    """Where each word starts in `voice`, in seconds."""
    import torch
    import torchaudio

    bundle = torchaudio.pipelines.MMS_FA
    wave = torchaudio.functional.resample(torch.from_numpy(voice)[None], rate, bundle.sample_rate)
    model = bundle.get_model(with_star=False)
    with torch.inference_mode():
        emission, _ = model(wave)
    spans = bundle.get_aligner()(emission[0], bundle.get_tokenizer()(words))
    step = wave.size(1) / emission.size(1) / bundle.sample_rate
    return [span[0].start * step for span in spans]


def align(
    path: str,
    lines: list[tuple[float | None, str]],
    start: float,
    end: float,
    note=print,
    stem: str | None = None,
) -> list[dict]:
    """Letter times of the lines sung from `start` to `end` in the song at `path`. `stem` is a vocal
    track of the whole song, if there is one; else the vocals are separated here."""
    import uroman

    picked = chosen(lines, start, end)
    if not picked:
        raise ValueError("no timed line starts in that part")
    if downloads():
        note("the first alignment downloads its models, about 1.2 GB, once")
    words, marks = tokens(picked, uroman.Uroman().romanize_string)
    begin = max(0.0, picked[0][1] - AROUND)
    nxt = [t for t, text in lines if t is not None and t > picked[-1][1]]
    stop = (min(nxt) if nxt else end) + AROUND
    if stem:
        voice, rate = media.samples(stem, RATE, 1, begin, stop - begin)[:, 0].copy(), RATE
    else:
        note("separating the vocals")
        voice, rate = vocals(path, begin, stop - begin)
    note("placing the letters")
    starts = [begin + s for s in word_starts(voice, rate, words)]
    timed = sorted(t for t, _ in lines if t is not None)
    ends = {i: next((x for x in timed if x > t), math.inf) for i, t, _ in picked}
    return entries(picked, marks, starts, ends)
