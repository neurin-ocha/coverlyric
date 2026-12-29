"""Line starts checked against the singing itself, and set from it. `coverlyric align` places a line's
letters near the start the line already has, so a start that is wrong by a second takes its letters
with it and still looks aligned. This check gives the aligner no start at all: every letter of every
line goes in as one sequence over the whole vocal track (or one stretch of it), and the forced
alignment decides where each line falls. A line whose start is far from that place, where the model
is sure of it, is flagged; `placed` moves the lines there.

The model hears syllables, not held vowels: a scream or a long "아아아" aligns with a low score and is
reported but not flagged. A line whose letters `align` could not hear and spread itself ("repaired")
is not left at that: the stem's own loudness says whether it starts there. Placing an unsure line takes the voice's first rise out of a dip near where
the model put it, and notes the line as unsure either way. Needs the "align" extra, like
`coverlyric align`."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from statistics import median

import numpy as np

from . import align, media

OFF = 0.25  # seconds between the project's start and the aligned one that make a line wrong
SURE = 0.6  # line score (median of its letters') above which the aligned start is trusted
HEARD = 0.1  # a letter starts at its first sound scored at least this; a weaker one before it is a stray
CHUNK = 30.0  # seconds of voice the model hears at a time
PAD = 5.0  # seconds of context on each side of a chunk, dropped from its output
HOP = 320  # samples per frame of the model's output at 16 kHz
RATE = 16000
DIP = 20.0  # dB under the voice's sung level that count as a pause before an onset
RISE = 8.0  # dB under it that count as singing again
REACH = 0.6  # seconds from the aligned start an onset is looked for
QUIET = 0.3  # seconds of silence at a line's start that show nothing is sung there
KEPT = 0.5  # most seconds of lead before the first letter that placing keeps
FEW = 3  # sure lines, at least, that a lead is measured from

Sound = tuple[float, float, float]  # one aligned sound of a letter: start, end (seconds), score


@dataclass(frozen=True)
class Row:
    n: int  # line number, from 1
    text: str
    start: float  # the project's: its first letter's time, else the line's start
    aligned: float  # the first letter's start in the whole-song alignment
    end: float  # the last letter's end there
    score: float  # median of the letters' scores, 0..1
    # Seconds the song's line starts usually come before their singing (lines without letters).
    lead: float = 0.0
    # First or last line of a stretch cut out of the song: its neighbours sing into it.
    edge: bool = False
    wrong: str = ""  # why the stem says a repaired line does not start there
    doubt: str = ""  # why the stem cannot say it of a repaired line

    @property
    def off(self) -> float:
        return self.start - self.aligned + self.lead

    @property
    def sure(self) -> bool:
        return self.score > SURE

    @property
    def flagged(self) -> bool:
        return bool(self.wrong) or abs(self.off) > OFF and self.sure and not self.edge


@dataclass
class Heard:
    """One alignment of a stretch's lines: what `check` judges and `placed` moves lines by."""

    chosen: list[tuple[int, float, str]]  # (index in lines, the project's start, text)
    marks: dict[
        int, list[int | None]
    ]  # per line, per letter but spaces, its word; None: punctuation
    letters: list[Sound]  # one per word
    voice: np.ndarray
    rate: int
    begin: float  # song seconds of the voice's first sample (at RATE)
    edges: set[int]  # line indices at the ends of a stretch cut out of the song
    lettered: set[int]  # line indices whose project start is a letter time
    repaired: set[int] = field(default_factory=set)  # line indices whose letters were not heard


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


def judged(found: list[Row], edges: set[int], lettered: set[int]) -> list[Row]:
    """`found` with the stretch's end lines marked and, for lines that have only a line start, the
    song's lead taken off: such starts are often set a beat before the singing on purpose, and the
    median over the sure lines says by how much."""
    plain = [r.aligned - r.start for r in found if r.sure and r.n - 1 not in edges | lettered]
    lead = round(median(plain), 3) if len(plain) >= FEW else 0.0
    return [
        replace(r, lead=0.0 if r.n - 1 in lettered else lead, edge=r.n - 1 in edges) for r in found
    ]


def windows(off: int, total: int, size: int, pad: int) -> list[tuple[int, int, int, int]]:
    """The model's inputs (lo, hi) and the cores (a, b) each one answers for, in samples of a voice
    of `total` samples whose first is the song's sample `off`. Cores are `size` long, one every half
    of that on the song's clock, so a stretch is heard in the same windows as the whole song is."""
    half = size // 2
    out = []
    k = (off - size) // half + 1
    while (a := k * half - off) < total:
        out.append((max(0, a - pad), min(total, a + size + pad), a, a + size))
        k += 1
    return out


def stitched(sound: np.ndarray, off: int, run: Callable[[np.ndarray], np.ndarray]) -> np.ndarray:
    """Frame-by-frame model output for all of `sound` (RATE samples, the first at song sample
    `off`), from `run` on windows that overlap by half. Each frame comes from the window whose
    middle it is nearest, so it has at least a quarter window of the song on each side, and the
    windows sit on the song's clock, so a line scores the same whichever stretch of the song it is
    checked in. (A mean of the two windows blurs the frames where they differ and lowers the scores
    of sure lines.)"""
    total = len(sound)
    count = max(1, total // HOP)
    middle = (np.arange(count) + 0.5) * HOP
    found = None
    for lo, hi, a, b in windows(off, total, round(CHUNK * RATE), round(PAD * RATE)):
        half = (b - a) // 4
        inside = (middle >= a + half) & (middle < b - half)
        if a <= 0:
            inside |= middle < b - half
        if b >= total:
            inside |= middle >= a + half
        if not inside.any():
            continue
        out = run(sound[lo:hi])
        # Output frame f hears samples f * HOP to f * HOP + 2.5 HOP of the window's input.
        frame = np.clip(np.round((middle[inside] - lo) / HOP - 0.625).astype(int), 0, len(out) - 1)
        if found is None:
            found = np.zeros((count, out.shape[1]), dtype=out.dtype)
        found[inside] = out[frame]
    return found


def emission(voice: np.ndarray, rate: int, begin: float = 0.0):
    """The model's frame-by-frame letter probabilities for the whole voice (which starts at song
    second `begin`), and the seconds per frame."""
    import torch
    import torchaudio

    bundle = torchaudio.pipelines.MMS_FA
    sound = torchaudio.functional.resample(torch.from_numpy(voice)[None], rate, bundle.sample_rate)
    model = bundle.get_model(with_star=False)

    def run(part: np.ndarray) -> np.ndarray:
        with torch.inference_mode():
            out, _ = model(torch.from_numpy(part)[None])
        return out[0].numpy()

    found = stitched(sound[0].numpy(), round(begin * RATE), run)
    return torch.from_numpy(found.astype(np.float32))[None], HOP / RATE


def sounds(probs, step: float, words: list[str], offset: float) -> list[list[Sound]]:
    """Every word's aligned sounds, in song seconds; `offset` is the song time of the first frame."""
    import torchaudio

    bundle = torchaudio.pipelines.MMS_FA
    spans = bundle.get_aligner()(probs[0], bundle.get_tokenizer()(words))
    return [
        [(offset + s.start * step, offset + s.end * step, s.score) for s in span] for span in spans
    ]


def hear(
    path: str,
    lines: list[tuple[float | None, str]],
    letters: list[dict],
    start: float,
    end: float,
    stem: str | None = None,
    note=print,
) -> Heard | None:
    """One alignment of the lines that start from `start` to `end` in the song at `path`. `stem` is
    a vocal track of the whole song, if there is one; else the vocals are separated here."""
    import uroman

    chosen = picked(lines, letters, start, end)
    if not chosen:
        raise ValueError("no timed line starts in that part")
    words, marks = align.tokens(chosen, uroman.Uroman().romanize_string)
    if not words:
        return None
    if align.downloads():
        note("the first check downloads its models, about 1.2 GB, once")
    timed = sorted(t for t, _ in lines if t is not None)
    begin = max(0.0, chosen[0][1] - align.AROUND)
    later = [t for t in timed if t > max(t for _, t, _ in chosen)]
    stop = (min(later) if later else end) + align.AROUND
    if stem:
        rate = RATE
        voice = media.samples(stem, rate, 1, begin, stop - begin)[:, 0]
    else:
        note("separating the vocals")
        voice, rate = align.vocals(path, begin, stop - begin)
    voice = np.array(voice, dtype=np.float32)
    note("aligning every line at once")
    probs, step = emission(voice, rate, begin)
    edges = set()
    if any(t is not None and text.strip() and t < chosen[0][1] for t, text in lines):
        edges.add(chosen[0][0])
    if later:
        edges.add(chosen[-1][0])
    return Heard(
        chosen=chosen,
        marks=marks,
        letters=[letter(s) for s in sounds(probs, step, words, begin)],
        voice=voice,
        rate=rate,
        begin=begin,
        edges=edges,
        lettered={int(e["n"]) - 1 for e in letters if e.get("times")},
        repaired={int(e["n"]) - 1 for e in letters if e.get("times") and e.get("repaired")},
    )


def judge(found: Heard) -> list[Row]:
    """The rows of `found`, with the repaired lines held against the stem too."""
    out = judged(rows(found.chosen, found.marks, found.letters), found.edges, found.lettered)
    return [
        on_stem(r, found) if r.n - 1 in found.repaired and not r.edge and not r.flagged else r
        for r in out
    ]


def on_stem(row: Row, found: Heard) -> Row:
    """A repaired line judged by the stem's loudness, whatever the aligner's score. It is wrong when
    the voice is silent at its start, or comes out of a pause where the aligner puts the line and not
    where the project does. It stands when the two starts agree, or the voice comes out of a pause at
    the project's start alone. Otherwise the stem cannot tell, and the line needs a look."""
    heard = found.voice, found.rate, found.begin
    if silent(*heard, row.start):
        return replace(row, wrong="silent")
    if abs(row.off) <= OFF:
        return row
    here, there = onset(*heard, row.start, OFF), onset(*heard, row.aligned, OFF)
    if there is not None and here is None:
        return replace(row, wrong=f"onset {there:.2f}")
    if here is not None and there is None:
        return row
    return replace(row, doubt="no onset" if here is None else f"onsets {here:.2f}, {there:.2f}")


def check(
    path: str,
    lines: list[tuple[float | None, str]],
    letters: list[dict],
    start: float,
    end: float,
    stem: str | None = None,
    note=print,
) -> list[Row]:
    """The rows of the lines that start from `start` to `end` in the song at `path`."""
    found = hear(path, lines, letters, start, end, stem, note)
    if found is None:
        return []
    return judge(found)


def loudness(voice: np.ndarray, rate: int) -> tuple[np.ndarray, float] | None:
    """The voice's level in dB per 20 ms frame, and the level it is sung at."""
    hop = rate // 50
    count = len(voice) // hop
    if count < 6:
        return None
    level = 20 * np.log10(np.sqrt((voice[: count * hop].reshape(count, hop) ** 2).mean(1)) + 1e-9)
    loud = level[level > np.percentile(level, 40)]
    return (level, float(np.median(loud))) if loud.size else None


def silent(voice: np.ndarray, rate: int, begin: float, at: float) -> bool:
    """Whether the voice stays DIP dB or more under its sung level for the QUIET seconds from `at`."""
    if (known := loudness(voice, rate)) is None:
        return False
    level, sung = known
    k = round((at - begin) * 50)
    part = level[max(k, 0) : k + round(QUIET * 50)] if k >= 0 else level[:0]
    return bool(part.size) and float(part.max()) <= sung - DIP


def onset(
    voice: np.ndarray, rate: int, begin: float, near: float, reach: float = REACH
) -> float | None:
    """The voice's first rise out of a dip within `reach` seconds of `near` (song seconds), nearest to
    it: a 20 ms frame within RISE dB of the voice's sung level after one DIP dB or more under it in
    the 0.1 s before. None when the voice does not pause there."""
    if (known := loudness(voice, rate)) is None:
        return None
    level, sung = known
    lo = max(5, int((near - reach - begin) * 50))
    hi = min(len(level), int((near + reach - begin) * 50) + 1)
    found = [
        k
        for k in range(lo, hi)
        if level[k] >= sung - RISE
        and level[k - 1] < sung - RISE
        and level[k - 5 : k].min() <= sung - DIP
    ]
    if not found:
        return None
    return round(begin + min(found, key=lambda k: abs(begin + k / 50 - near)) / 50, 3)


def vowel(ch: str) -> tuple[int, int, int] | None:
    """A Hangul syllable's initial, vowel and final, or None for anything else."""
    code = ord(ch) - 0xAC00
    if not 0 <= code < 11172:
        return None
    return code // 588, code % 588 // 28, code % 28


def held(text: str, marks: list[int | None], sounds: list[Sound]) -> dict[int, float]:
    """Starts for the letters of a held vowel: a syllable followed by bare vowels that continue it
    (아아아, 까아) is one long sound, which the model hears as its first letter with the rest
    bunched at the far end. They are spread evenly over the hold, from the first letter's start to
    the last one's end. `marks` is the line's, `sounds` every word's; the result is by word."""
    letters = [
        (ch, ref) for ch, ref in zip((c for c in text if not c.isspace()), marks, strict=True)
    ]
    letters = [(ch, ref) for ch, ref in letters if ref is not None]
    out: dict[int, float] = {}
    k = 0
    while k < len(letters):
        j = k + 1
        head = vowel(letters[k][0])
        while head and head[2] == 0 and j < len(letters):
            nxt = vowel(letters[j][0])
            if not (nxt and nxt[0] == 11 and nxt[1] == head[1] and nxt[2] == 0):
                break
            j += 1
        if j - k > 1:
            refs = [ref for _, ref in letters[k:j]]
            a, b = sounds[refs[0]][0], sounds[refs[-1]][1]
            for m, ref in enumerate(refs):
                out[ref] = round(a + (b - a) * m / len(refs), 3)
        k = j
    return out


@dataclass
class Placed:
    lines: list[tuple[float | None, str]]
    letters: list[dict]  # the moved lines' letter entries
    moved: list[int]  # line numbers
    unsure: dict[int, str]  # line number: why
    lead: float  # seconds the line starts keep before their first letter


def placed(found: Heard, judged_rows: list[Row], lines: list[tuple[float | None, str]]) -> Placed:
    """The lines of `found` moved to where the alignment puts them: a sure line to its aligned first
    letter. An unsure one is left where it is and noted with the voice's onset near where the model
    put it ('onset 67.69'), or 'no onset': on songs whose timing was accepted, moving such lines to
    that onset moved more of them wrong than right. Lines at the ends of a cut stretch are left
    alone. Each start keeps the song's lead before its first letter (median over the sure lines,
    0 to KEPT s), letters follow the aligned sounds, held vowels spread over their hold."""
    rows_by = {r.n - 1: r for r in judged_rows}
    gaps = [
        rows_by[i].aligned - lines[i][0]
        for i, _, _ in found.chosen
        if i in rows_by and rows_by[i].sure and i not in found.edges
    ]
    lead = round(min(max(median(gaps), 0.0), KEPT), 3) if len(gaps) >= FEW else 0.0
    starts = [s[0] for s in found.letters]
    new: dict[int, float] = {}
    unsure: dict[int, str] = {}
    for i, _, text in found.chosen:
        r = rows_by.get(i)
        if r is None or i in found.edges:
            continue
        if not r.sure:
            at = onset(found.voice, found.rate, found.begin, r.aligned)
            unsure[r.n] = f"onset {at:.2f}" if at is not None else "no onset"
            continue
        for ref, t in held(text, found.marks[i], found.letters).items():
            starts[ref] = t
        first = r.aligned
        new[i] = round(first - align.LEAD - lead, 3)
    out = list(lines)
    order = sorted((t, i) for i, (t, text) in enumerate(lines) if t is not None and text.strip())
    for i, t in new.items():
        out[i] = (t, lines[i][1])
    # A move that would put a line at or before the line before it, or at or after the next, is undone.
    for k, (_, i) in enumerate(order):
        if i not in new:
            continue
        before = out[order[k - 1][1]][0] if k else -np.inf
        after = out[order[k + 1][1]][0] if k + 1 < len(order) else np.inf
        if not before < out[i][0] < after:
            out[i] = lines[i]
            del new[i]
            unsure[i + 1] = "order"
    timed = sorted(t for t, _ in out if t is not None)
    moved = [(i, t, out[i][1]) for i, t in sorted(new.items())]
    ends = {i: next((x for x in timed if x > t), np.inf) for i, t, _ in moved}
    return Placed(
        lines=out,
        letters=align.entries(moved, found.marks, starts, ends),
        moved=[i + 1 for i, _, _ in moved],
        unsure=unsure,
        lead=lead,
    )
