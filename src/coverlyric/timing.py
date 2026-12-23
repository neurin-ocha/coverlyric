"""Lyric lines with start times: read from plain text, LRC, SRT or WebVTT, written as LRC or SRT.

A line is ``(start, text)``. ``start`` is seconds, or None while the line has no time yet. An empty
text is a gap: the band moves on but no words show.
"""

from __future__ import annotations

import re

Line = tuple[float | None, str]

TAG = re.compile(r"<[^>]+>")
STAMP = re.compile(r"\[(\d+):(\d+(?:[.:]\d+)?)\]")
CUE_TIME = re.compile(
    r"(?:(\d+):)?(\d{1,2}):(\d{1,2})[.,](\d{1,3})\s*-->\s*(?:(\d+):)?(\d{1,2}):(\d{1,2})[.,](\d{1,3})"
)
SECTION = re.compile(
    r"^\s*[\[(](?:verse|chorus|bridge|intro|outro|hook|pre-chorus|inst)[^\])]*[\])]\s*$",
    re.IGNORECASE,
)
BRACKETS = re.compile(r"\[[^\]]*\]")


def sung(line: str, clean: bool = True) -> str:
    """The words of a lyric line that are sung. Square-bracket notes such as Suno's
    "[Verse 1 — Conversational, rhythmic]" are removed, a line starting with # is a comment and
    becomes empty, and a whole-line section tag such as (Chorus) is dropped. Round brackets inside a
    line, such as "(echo)", are sung and stay. With `clean` off the line is kept as typed."""
    line = line.strip()
    if not clean:
        return line
    if line.startswith("#") or SECTION.match(line):
        return ""
    return " ".join(BRACKETS.sub(" ", line).split())


def from_text(text: str, clean: bool = True) -> list[Line]:
    """One line per sung line of the pasted lyrics, without times. Blank lines, # comments and lines
    that are only [..] tags are dropped."""
    return [(None, line) for raw in text.splitlines() if (line := sung(raw, clean))]


def parse_lrc(text: str, clean: bool = True) -> list[Line]:
    rows = []
    for raw in text.splitlines():
        stamps = list(STAMP.finditer(raw))
        if not stamps:
            continue
        words = raw[stamps[-1].end() :]
        words = sung(re.sub(r"<\d+:\d+(?:\.\d+)?>", "", words), clean)  # enhanced LRC word stamps
        for m in stamps:
            rows.append((int(m[1]) * 60 + float(m[2].replace(":", ".")), words))
    return sorted(rows, key=lambda r: r[0])


def cue_seconds(h: str | None, m: str, s: str, ms: str) -> float:
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000


def parse_cues(text: str, clean: bool = True) -> list[Line]:
    """SRT and WebVTT: each cue's start and its text joined on one line; a gap between cues longer than
    a second becomes an empty line, so the band leaves the last line when the singing stops."""
    rows: list[Line] = []
    ends: list[float] = []
    block: list[str] = []

    def flush() -> None:
        for i, raw in enumerate(block):
            if m := CUE_TIME.search(raw):
                start = cue_seconds(*m.groups()[:4])
                end = cue_seconds(*m.groups()[4:])
                words = " ".join(w for b in block[i + 1 :] if (w := sung(TAG.sub("", b), clean)))
                if ends and start - ends[-1] > 1.0:
                    rows.append((ends[-1], ""))
                rows.append((start, words))
                ends.append(end)
                break
        block.clear()

    for raw in text.replace("\r\n", "\n").split("\n"):
        if raw.strip():
            block.append(raw)
        else:
            flush()
    flush()
    return rows


def parse(name: str, text: str, clean: bool = True) -> list[Line]:
    """Read a timing file by its extension, or by its look when the extension says nothing."""
    text = text.lstrip("﻿")
    lower = name.lower()
    if lower.endswith(".lrc"):
        return parse_lrc(text, clean)
    if lower.endswith((".srt", ".vtt")) or "-->" in text:
        return parse_cues(text, clean)
    if STAMP.search(text):
        return parse_lrc(text, clean)
    return from_text(text, clean)


def stamp(seconds: float) -> str:
    cs = round(seconds * 100)
    return f"{cs // 6000:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def to_lrc(lines: list[Line], title: str = "", artist: str = "") -> str:
    head = []
    if artist:
        head.append(f"[ar:{artist}]")
    if title:
        head.append(f"[ti:{title}]")
    body = [f"[{stamp(t)}]{text}" for t, text in lines if t is not None]
    return "\n".join(head + body) + "\n"


def srt_time(seconds: float) -> str:
    ms = round(seconds * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


Cue = tuple[float, float, str]  # one subtitle: start, end, text


def cues(lines: list[Line], duration: float | None = None) -> list[Cue]:
    """Each line lasts until the next one starts (at most 8 s); gaps are not written."""
    timed = [(t, text) for t, text in lines if t is not None]
    out = []
    for i, (t, text) in enumerate(timed):
        if not text:
            continue
        nxt = timed[i + 1][0] if i + 1 < len(timed) else (duration or t + 5)
        out.append((t, min(nxt, t + 8), text))
    return out


def srt(rows: list[Cue]) -> str:
    return "\n".join(
        f"{n}\n{srt_time(a)} --> {srt_time(b)}\n{text}\n" for n, (a, b, text) in enumerate(rows, 1)
    )


def to_srt(lines: list[Line], duration: float | None = None) -> str:
    return srt(cues(lines, duration))


def ready(lines: list[Line]) -> list[tuple[float, str]]:
    """The lines a render can use: every line timed, in time order. Raises ValueError naming the first
    line without a time."""
    for i, (t, text) in enumerate(lines):
        if t is None:
            raise ValueError(f"line {i + 1} has no time: {text}")
    return sorted(((float(t), text) for t, text in lines), key=lambda r: r[0])


def letter_times(text: str, times: list[float]) -> tuple[float, ...] | None:
    """One time per letter of `text` but spaces, from `times` given either for those letters or only
    for its letters and digits. In the second case a punctuation mark takes the time of the letter
    before it, or of the first letter when it opens the line. None when the count fits neither."""
    marks = [ch for ch in text if not ch.isspace()]
    if len(times) == len(marks):
        return tuple(float(x) for x in times)
    sung = [float(x) for x in times]
    if not sung or len(sung) != sum(ch.isalnum() for ch in marks):
        return None
    out, k = [], 0
    for ch in marks:
        if ch.isalnum():
            out.append(sung[k])
            k += 1
        else:
            out.append(out[-1] if out else sung[0])
    return tuple(out)


def plain(text: str) -> str:
    """Text reduced for comparison: no spaces, punctuation or case."""
    return re.sub(r"[\W_]+", "", text).lower()


def check(own: list[str], got: list[Line]) -> list[str | None]:
    """For each imported line, None if it matches one of the user's own lines in order, else the own
    line it most likely stands for ("" when there is none). Empty imported lines are gaps and match."""
    from difflib import SequenceMatcher

    texts = [text for _, text in got]
    a = [plain(t) for t in own]
    b = [plain(t) for t in texts]
    out: list[str | None] = [None] * len(b)
    sm = SequenceMatcher(None, a, [t for t in b if t], autojunk=False)
    index = [i for i, t in enumerate(b) if t]
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        for k, j in enumerate(range(j1, j2)):
            out[index[j]] = own[i1 + k] if i1 + k < i2 else ""
    return out


def ai_prompt(lyrics: list[str], title: str = "") -> str:
    """The request the user gives her own chat AI together with the song file."""
    body = "\n".join(lyrics)
    name = f" '{title}'" if title else ""
    return (
        f"첨부한 노래{name}의 가사 자막을 SRT 형식으로 만들어 주세요.\n"
        "\n"
        "규칙:\n"
        "- 아래 가사의 한 줄이 자막 하나입니다. 줄을 합치거나 나누지 마세요.\n"
        f"- 자막은 모두 {len(lyrics)}개, 아래 순서 그대로입니다.\n"
        "- 가사 글자는 한 글자도 바꾸지 마세요. 맞춤법도 고치지 마세요.\n"
        "- 시작 시간은 그 줄을 부르기 시작하는 순간, 끝 시간은 다음 줄이 시작하기 전입니다.\n"
        "- 답은 SRT 내용만 주세요. 설명이나 다른 말은 넣지 마세요.\n"
        "\n"
        "가사:\n"
        f"{body}\n"
    )


def placed_by_letters(
    lines: tuple[tuple[float, str], ...],
    times: list[tuple[float, ...] | None] | tuple[tuple[float, ...] | None, ...],
    lead: float,
    gap: float,
) -> tuple[tuple[float, str], ...]:
    """With letter times, each line starts `lead` seconds before its first letter, so it is in place
    when it is first sung, but not before `gap` after the line before it has lit its last letter, so
    no line leaves while it is still being sung. A line that would then start no later than the one
    before it starts at its own start or its first letter, whichever is sooner; and every line starts
    at least `gap` after the one before it, so each is the line on screen for a while."""
    out: list[tuple[float, str]] = []
    before: tuple[float, ...] | None = None
    for (start, text), sung in zip(lines, times, strict=True):
        if sung:
            begin = sung[0] - lead
            if before:
                begin = max(begin, before[-1] + gap)
            if out and begin <= out[-1][0]:
                begin = min(start, sung[0])
            start = begin
        if out and start <= out[-1][0]:
            start = out[-1][0] + gap
        out.append((start, text))
        before = sung
    return tuple(out)
